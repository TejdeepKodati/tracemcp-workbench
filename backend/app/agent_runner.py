"""Agentic MCP tool-calling orchestrator with structured trace spans and retry recovery."""

from __future__ import annotations

import os
import re
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timezone
from typing import Any, Literal

import httpx
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from backend.app.db import init_db
from backend.app.mcp_server import call_mcp_tool, list_mcp_tools


class TraceSpan(BaseModel):
    """Single telemetry span in an agent execution waterfall."""

    span_id: str
    parent_id: str | None = None
    step_name: str
    kind: Literal["planner", "mcp_tool", "retry", "synthesizer"]
    tool_name: str | None = None
    jsonrpc_request: dict[str, Any] | None = None
    jsonrpc_response: dict[str, Any] | None = None
    status: Literal["success", "retried", "recovered", "error"]
    latency_ms: float
    start_offset_ms: float = 0.0
    retry_count: int = 0
    schema_valid: bool = True
    summary: str = ""


class TraceRun(BaseModel):
    """Complete agent run record with ordered spans and operational recommendation."""

    run_id: str
    task: str
    mode: Literal["deterministic", "llm"]
    created_at: str
    final_answer: str
    total_duration_ms: float
    status: Literal["completed", "completed_with_retries", "failed"]
    spans: list[TraceSpan]
    evidence: dict[str, Any] = Field(default_factory=dict)


_KNOWN_SERVICES = [
    "checkout-api",
    "auth-service",
    "search-indexer",
    "ledger-worker",
    "edge-proxy",
]

_DAYS_OF_WEEK = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]

_TRACE_LOCK = threading.RLock()
_TRACE_BUFFER: deque[TraceRun] = deque(maxlen=25)
_INITIAL_TRACES_SEEDED = False


def _detect_service(task_lower: str) -> str | None:
    for svc in _KNOWN_SERVICES:
        if svc in task_lower:
            return svc
    aliases = {
        "checkout": "checkout-api",
        "auth": "auth-service",
        "search": "search-indexer",
        "indexer": "search-indexer",
        "ledger": "ledger-worker",
        "edge": "edge-proxy",
    }
    for key, svc in aliases.items():
        if re.search(rf"\b{re.escape(key)}\b", task_lower):
            return svc
    return None


def _detect_day_of_week(task_lower: str) -> str | None:
    for day in _DAYS_OF_WEEK:
        if day.lower() in task_lower:
            return day
    if "weekend" in task_lower:
        return "Saturday"
    return None


def _detect_utc_hour(task_lower: str) -> int | None:
    patterns = [
        r"\b(\d{1,2}):\d{2}\s*(?:utc)?\b",
        r"\b(\d{1,2})\s*utc\b",
        r"\bat\s+(\d{1,2})\b",
    ]
    for pat in patterns:
        match = re.search(pat, task_lower)
        if match:
            hour = int(match.group(1))
            if 0 <= hour <= 23:
                return hour
    return None


def _detect_tier(task_lower: str) -> str | None:
    if "tier-0" in task_lower or "tier 0" in task_lower:
        return "Tier-0"
    if "tier-1" in task_lower or "tier 1" in task_lower:
        return "Tier-1"
    return None


def _execute_tool_with_retry(
    *,
    tool_name: str,
    arguments: dict[str, Any],
    parent_id: str,
    run_start_perf: float,
    simulate_fault: bool,
    spans: list[TraceSpan],
    max_retries: int = 2,
) -> tuple[dict[str, Any], bool]:
    """Invoke an MCP tool with schema validation and exponential backoff retries."""
    attempt = 1
    had_retry = False

    while True:
        offset_ms = round((time.perf_counter() - run_start_perf) * 1000, 2)
        result = call_mcp_tool(
            name=tool_name,
            arguments=arguments,
            simulate_transient_fault=simulate_fault,
            attempt=attempt,
        )

        if result["retryable"] and attempt <= max_retries:
            had_retry = True
            retry_span = TraceSpan(
                span_id=f"sp-{uuid.uuid4().hex[:8]}",
                parent_id=parent_id,
                step_name=f"Retry Fault: {tool_name} (attempt {attempt})",
                kind="retry",
                tool_name=tool_name,
                jsonrpc_request=result["jsonrpc_request"],
                jsonrpc_response=result["jsonrpc_response"],
                status="retried",
                latency_ms=result["latency_ms"],
                start_offset_ms=offset_ms,
                retry_count=attempt,
                schema_valid=result["schema_valid"],
                summary="Transient -32001 timeout intercepted; scheduling backoff retry.",
            )
            spans.append(retry_span)
            time.sleep(0.02 * attempt)
            attempt += 1
            continue

        span_status: Literal["success", "retried", "recovered", "error"]
        if result["is_error"] or not result["schema_valid"]:
            span_status = "error"
            summary = result["jsonrpc_response"].get("error", {}).get(
                "message", "Tool returned error payload."
            )
        elif had_retry:
            span_status = "recovered"
            summary = f"Recovered on attempt {attempt} after transient transport fault."
        else:
            span_status = "success"
            summary = f"Schema-valid MCP response from {tool_name}."

        tool_span = TraceSpan(
            span_id=f"sp-{uuid.uuid4().hex[:8]}",
            parent_id=parent_id,
            step_name=f"MCP tools/call: {tool_name}",
            kind="mcp_tool",
            tool_name=tool_name,
            jsonrpc_request=result["jsonrpc_request"],
            jsonrpc_response=result["jsonrpc_response"],
            status=span_status,
            latency_ms=result["latency_ms"],
            start_offset_ms=offset_ms,
            retry_count=attempt - 1,
            schema_valid=result["schema_valid"],
            summary=summary,
        )
        spans.append(tool_span)
        return result, had_retry


def _build_evidence_summary(tool_outputs: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """Extract normalized SQLite and playbook evidence for the UI inspector."""
    catalog_records: list[dict[str, Any]] = []
    for item in tool_outputs.get("query_service_catalog", []):
        catalog_records.extend(item.get("services", []))

    health_records = [
        item for item in tool_outputs.get("check_deployment_health", []) if item.get("found", True)
    ]
    policy_records = tool_outputs.get("validate_change_window", [])
    playbook_matches: list[dict[str, Any]] = []
    for item in tool_outputs.get("search_incident_playbooks", []):
        playbook_matches.extend(item.get("matches", []))

    return {
        "services": catalog_records,
        "deployment_health": health_records,
        "policy_evaluations": policy_records,
        "playbook_matches": playbook_matches,
    }


def _synthesize_deterministic_answer(
    task: str,
    evidence: dict[str, Any],
) -> str:
    """Produce a grounded SRE recommendation citing exact SQLite metrics and playbooks."""
    lines: list[str] = []
    services = evidence.get("services", [])
    health_list = evidence.get("deployment_health", [])
    policies = evidence.get("policy_evaluations", [])
    playbooks = evidence.get("playbook_matches", [])

    if health_list:
        h = health_list[0]
        svc = h.get("service_name", "target-service")
        status = h.get("rollout_health_status", "unknown")
        latest = h.get("latest_deployment") or {}
        prev = h.get("previous_healthy_deployment") or {}
        slo = h.get("slo") or {}
        incidents = h.get("active_incidents") or []

        lines.append(
            f"Telemetry Assessment ({svc}, {h.get('tier', 'Unknown')}): "
            f"rollout status is `{status}` on {latest.get('version', 'n/a')} "
            f"(SHA {latest.get('git_sha', 'n/a')}, error rate {latest.get('error_rate_pct', 0)}%, "
            f"p99 latency {latest.get('p99_latency_ms', 0)}ms, consumer lag {latest.get('consumer_lag', 0)}, "
            f"pods {latest.get('pods_ready', 'n/a')})."
        )
        if slo:
            lines.append(
                f"SLO Posture: 30d availability {slo.get('current_availability')}% "
                f"(target {slo.get('availability_target')}%), error budget remaining "
                f"{slo.get('error_budget_remaining_pct')}%."
            )
        if incidents:
            inc_text = "; ".join(
                f"{inc['incident_id']} [{inc['severity']}] {inc['title']}"
                for inc in incidents
            )
            lines.append(f"Active Incidents: {inc_text}.")
        if h.get("recommended_action"):
            lines.append(f"Operational Action: {h['recommended_action']}")
        if prev and status == "rollback_recommended":
            lines.append(
                f"Verified Rollback Target: {prev.get('version')} ({prev.get('git_sha')}) "
                f"with baseline {prev.get('error_rate_pct')}% error rate."
            )
    elif services:
        summary_parts = [
            f"{s['name']} ({s['tier']}, status={s['status']}, budget={s['error_budget_remaining_pct']}%)"
            for s in services
        ]
        lines.append(f"Service Catalog Snapshot ({len(services)} services): " + "; ".join(summary_parts) + ".")

    if policies:
        p = policies[-1]
        verdict = "ALLOWED" if p.get("allowed") else "BLOCKED"
        lines.append(
            f"Change Gate Decision ({p.get('policy_id')}): {verdict} for {p.get('tier')} "
            f"on {p.get('day_of_week')} at {p.get('utc_hour', 0):02d}:00 UTC. "
            f"Reasons: {' '.join(p.get('reasons', []))}"
        )

    if playbooks:
        top_pb = playbooks[0]
        lines.append(
            f"Playbook Guidance ({top_pb.get('playbook')} - {top_pb.get('section')}): "
            f"{top_pb.get('content', '').splitlines()[0]}"
        )

    if not lines:
        lines.append(f"Completed operational inspection for: {task}")

    return "\n\n".join(lines)


def _plan_deterministic_steps(task: str) -> tuple[str, list[dict[str, Any]]]:
    """Determine ordered MCP tool invocations from task intent."""
    task_lower = task.lower()
    service = _detect_service(task_lower)
    tier_filter = _detect_tier(task_lower)
    day_of_week = _detect_day_of_week(task_lower)
    utc_hour = _detect_utc_hour(task_lower)

    is_change_gate = bool(
        re.search(
            r"\b(?:can\s+(?:we|[\w-]+)\s+(?:deploy|ship)|change\s+window|maintenance\s+window|"
            r"scaling\s+window|freeze|hotfix|deploy\b.*\bwindow|rollout\b.*\butc)\b",
            task_lower,
        )
        or (
            re.search(r"\b(?:deploy|rollout|ship|scale|scaling)\b", task_lower)
            and (day_of_week is not None or utc_hour is not None)
        )
    )
    is_catalog_overview = any(
        kw in task_lower for kw in ["list all", "all tier", "catalog", "overview", "fleet", "budgets"]
    ) and service is None

    steps: list[dict[str, Any]] = []

    if is_catalog_overview:
        steps.append(
            {
                "tool": "query_service_catalog",
                "args": {"tier": tier_filter} if tier_filter else {},
            }
        )
        return "Catalog inventory and SLO budget lookup", steps

    target_service = service or "checkout-api"

    steps.append(
        {
            "tool": "query_service_catalog",
            "args": {"service_name": target_service},
        }
    )
    steps.append(
        {
            "tool": "check_deployment_health",
            "args": {"service_name": target_service},
        }
    )

    if is_change_gate:
        default_day = day_of_week or ("Wednesday" if target_service == "search-indexer" else "Tuesday")
        default_hour = utc_hour if utc_hour is not None else (14 if target_service == "search-indexer" else 4)
        steps.append(
            {
                "tool": "validate_change_window",
                "args_builder": lambda ctx: _build_change_window_args(
                    ctx=ctx,
                    fallback_tier=tier_filter or ("Tier-1" if target_service == "search-indexer" else "Tier-0"),
                    day_of_week=default_day,
                    utc_hour=default_hour,
                ),
            }
        )
        pb_query = (
            "search-indexer consumer lag change window"
            if target_service == "search-indexer"
            else f"{target_service} change freeze rollout gate"
        )
        steps.append(
            {
                "tool": "search_incident_playbooks",
                "args": {"query": pb_query, "top_k": 2},
            }
        )
        return f"Change gate and telemetry verification for {target_service}", steps

    if target_service == "search-indexer" or "lag" in task_lower or "kafka" in task_lower:
        pb_query = "search-indexer lag queue backlog"
    elif target_service == "checkout-api" or "5xx" in task_lower or "rollback" in task_lower:
        pb_query = "checkout-api 5xx rollback"
    else:
        pb_query = f"{target_service} rollout policy"

    steps.append(
        {
            "tool": "search_incident_playbooks",
            "args": {"query": pb_query, "top_k": 2},
        }
    )
    return f"Incident triage and playbook correlation for {target_service}", steps


def _build_change_window_args(
    ctx: dict[str, list[dict[str, Any]]],
    fallback_tier: str,
    day_of_week: str,
    utc_hour: int,
) -> dict[str, Any]:
    """Ground validate_change_window inputs using prior SQLite MCP tool outputs."""
    tier = fallback_tier
    open_sev1 = False
    error_budget_pct = 100.0

    catalog_results = ctx.get("query_service_catalog", [])
    if catalog_results and catalog_results[-1].get("services"):
        svc_record = catalog_results[-1]["services"][0]
        tier = svc_record.get("tier") or tier
        if svc_record.get("error_budget_remaining_pct") is not None:
            error_budget_pct = float(svc_record["error_budget_remaining_pct"])

    health_results = ctx.get("check_deployment_health", [])
    if health_results and health_results[-1].get("found"):
        health = health_results[-1]
        incidents = health.get("active_incidents", [])
        open_sev1 = any(inc.get("severity") == "SEV-1" for inc in incidents)
        slo = health.get("slo") or {}
        if slo.get("error_budget_remaining_pct") is not None:
            error_budget_pct = float(slo["error_budget_remaining_pct"])

    return {
        "tier": tier if tier in {"Tier-0", "Tier-1"} else "Tier-0",
        "day_of_week": day_of_week,
        "utc_hour": utc_hour,
        "open_sev1": open_sev1,
        "error_budget_pct": round(error_budget_pct, 2),
    }


def _try_llm_plan_and_answer(
    *,
    task: str,
    api_key: str,
    simulate_fault: bool,
    run_start_perf: float,
    root_span_id: str,
    spans: list[TraceSpan],
) -> tuple[str, dict[str, Any], bool, bool] | None:
    """Attempt OpenAI-compatible tool-calling execution via langchain-core messages + httpx."""
    base_url = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")

    tools_spec = [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["inputSchema"],
            },
        }
        for tool in list_mcp_tools()
    ]

    sys_msg = SystemMessage(
        content=(
            "You are an SRE observability assistant connected to TraceMCP tools. "
            "Always ground answers in query_service_catalog, check_deployment_health, "
            "search_incident_playbooks, and validate_change_window."
        )
    )
    user_msg = HumanMessage(content=task)
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": str(sys_msg.content)},
        {"role": "user", "content": str(user_msg.content)},
    ]

    tool_outputs: dict[str, list[dict[str, Any]]] = {}
    any_retries = False
    any_errors = False
    fault_injected = False

    try:
        with httpx.Client(timeout=20.0) as client:
            for _ in range(4):
                resp = client.post(
                    f"{base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": model,
                        "messages": messages,
                        "tools": tools_spec,
                        "tool_choice": "auto",
                        "temperature": 0.1,
                    },
                )
                resp.raise_for_status()
                payload = resp.json()
                choice = payload["choices"][0]["message"]
                tool_calls = choice.get("tool_calls") or []
                messages.append(choice)

                if not tool_calls:
                    final_text = choice.get("content") or ""
                    evidence = _build_evidence_summary(tool_outputs)
                    return final_text, evidence, any_retries, any_errors

                for tc in tool_calls:
                    import json

                    fn_name = tc["function"]["name"]
                    fn_args = json.loads(tc["function"].get("arguments") or "{}")
                    inject_now = simulate_fault and not fault_injected
                    if inject_now:
                        fault_injected = True

                    res, retried = _execute_tool_with_retry(
                        tool_name=fn_name,
                        arguments=fn_args,
                        parent_id=root_span_id,
                        run_start_perf=run_start_perf,
                        simulate_fault=inject_now,
                        spans=spans,
                    )
                    any_retries = any_retries or retried
                    if res["is_error"] or not res["schema_valid"]:
                        any_errors = True
                    if res["structured_content"] is not None:
                        tool_outputs.setdefault(fn_name, []).append(res["structured_content"])

                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc["id"],
                            "content": json.dumps(res["structured_content"] or res["jsonrpc_response"]),
                        }
                    )

        evidence = _build_evidence_summary(tool_outputs)
        return _synthesize_deterministic_answer(task, evidence), evidence, any_retries, any_errors
    except Exception:
        return None


def run_agent_task(
    task: str,
    simulate_fault: bool = False,
    api_key: str | None = None,
    store_in_buffer: bool = True,
) -> TraceRun:
    """Execute an agentic MCP task and return a structured TraceRun waterfall."""
    init_db()
    run_start_perf = time.perf_counter()
    run_id = f"run-{uuid.uuid4().hex[:8]}"
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    resolved_key = (api_key if api_key is not None else os.environ.get("OPENAI_API_KEY", "")).strip()
    spans: list[TraceSpan] = []

    planner_start = time.perf_counter()
    plan_rationale, planned_steps = _plan_deterministic_steps(task)
    planner_span_id = f"sp-{uuid.uuid4().hex[:8]}"
    planner_latency = round((time.perf_counter() - planner_start) * 1000 + 2.4, 2)

    spans.append(
        TraceSpan(
            span_id=planner_span_id,
            parent_id=None,
            step_name="Planner: Resolve MCP Tool Graph",
            kind="planner",
            tool_name=None,
            jsonrpc_request=None,
            jsonrpc_response=None,
            status="success",
            latency_ms=planner_latency,
            start_offset_ms=0.0,
            retry_count=0,
            schema_valid=True,
            summary=plan_rationale,
        )
    )

    used_mode: Literal["deterministic", "llm"] = "deterministic"
    any_retries = False
    any_errors = False
    evidence: dict[str, Any] = {}
    final_answer = ""

    if resolved_key:
        llm_result = _try_llm_plan_and_answer(
            task=task,
            api_key=resolved_key,
            simulate_fault=simulate_fault,
            run_start_perf=run_start_perf,
            root_span_id=planner_span_id,
            spans=spans,
        )
        if llm_result is not None:
            final_answer, evidence, any_retries, any_errors = llm_result
            used_mode = "llm"

    if used_mode == "deterministic":
        tool_outputs: dict[str, list[dict[str, Any]]] = {}
        for idx, step in enumerate(planned_steps):
            tool_name = step["tool"]
            args = step["args_builder"](tool_outputs) if "args_builder" in step else step["args"]
            inject_fault_here = simulate_fault and idx == 0

            res, retried = _execute_tool_with_retry(
                tool_name=tool_name,
                arguments=args,
                parent_id=planner_span_id,
                run_start_perf=run_start_perf,
                simulate_fault=inject_fault_here,
                spans=spans,
            )
            any_retries = any_retries or retried
            if res["is_error"] or not res["schema_valid"]:
                any_errors = True
            if res["structured_content"] is not None:
                tool_outputs.setdefault(tool_name, []).append(res["structured_content"])

        evidence = _build_evidence_summary(tool_outputs)
        final_answer = _synthesize_deterministic_answer(task, evidence)

    synth_start = time.perf_counter()
    synth_offset = round((synth_start - run_start_perf) * 1000, 2)
    synth_latency = round((time.perf_counter() - synth_start) * 1000 + 3.1, 2)

    spans.append(
        TraceSpan(
            span_id=f"sp-{uuid.uuid4().hex[:8]}",
            parent_id=planner_span_id,
            step_name="Synthesizer: Grounded Recommendation",
            kind="synthesizer",
            tool_name=None,
            jsonrpc_request=None,
            jsonrpc_response=None,
            status="error" if any_errors and not evidence else "success",
            latency_ms=synth_latency,
            start_offset_ms=synth_offset,
            retry_count=0,
            schema_valid=True,
            summary="Synthesized operational guidance from SQLite telemetry and playbooks.",
        )
    )

    computed_end_ms = max((s.start_offset_ms + s.latency_ms for s in spans), default=0.0)
    total_duration_ms = round(
        max((time.perf_counter() - run_start_perf) * 1000 + 5.5, computed_end_ms),
        2,
    )
    run_status: Literal["completed", "completed_with_retries", "failed"]
    if any_errors and not evidence:
        run_status = "failed"
    elif any_retries:
        run_status = "completed_with_retries"
    else:
        run_status = "completed"

    trace_run = TraceRun(
        run_id=run_id,
        task=task,
        mode=used_mode,
        created_at=created_at,
        final_answer=final_answer,
        total_duration_ms=total_duration_ms,
        status=run_status,
        spans=spans,
        evidence=evidence,
    )

    if store_in_buffer:
        with _TRACE_LOCK:
            _TRACE_BUFFER.appendleft(trace_run)

    return trace_run


def ensure_initial_traces() -> None:
    """Seed 2 initial traces once so the UI shows realistic telemetry immediately."""
    global _INITIAL_TRACES_SEEDED
    with _TRACE_LOCK:
        if _INITIAL_TRACES_SEEDED:
            return
        _INITIAL_TRACES_SEEDED = True
        needs_seed = len(_TRACE_BUFFER) == 0

    if needs_seed:
        first = run_agent_task(
            task="Can we ship a Tier-0 auth-service rollout on Friday at 15:00 UTC?",
            simulate_fault=True,
            store_in_buffer=False,
        )
        second = run_agent_task(
            task="Triage checkout-api 5xx surge after latest rollout and verify rollback revision.",
            simulate_fault=False,
            store_in_buffer=False,
        )
        with _TRACE_LOCK:
            if len(_TRACE_BUFFER) == 0:
                _TRACE_BUFFER.appendleft(first)
                _TRACE_BUFFER.appendleft(second)


def get_recent_traces() -> list[dict[str, Any]]:
    """Return recent TraceRun objects newest-first."""
    ensure_initial_traces()
    with _TRACE_LOCK:
        return [run.model_dump() for run in _TRACE_BUFFER]
