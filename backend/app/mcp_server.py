"""Model Context Protocol (MCP) server and JSON-RPC 2.0 tool dispatcher for TraceMCP."""

from __future__ import annotations

import json
import math
import re
import time
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

import jsonschema
from mcp.server.mcpserver import MCPServer

from backend.app.db import DATA_DIR, get_connection, init_db, row_to_dict

PLAYBOOKS_DIR = DATA_DIR / "playbooks"
POLICIES_PATH = DATA_DIR / "policies.json"

mcp_server = MCPServer(
    name="tracemcp-ops",
    title="TraceMCP Operational Telemetry Server",
    description="MCP server exposing service catalog, deployment health, SRE playbooks, and rollout policy gates.",
    instructions="Use query_service_catalog and check_deployment_health before evaluating rollout policy with validate_change_window.",
)


def _tokenize(text: str) -> list[str]:
    """Tokenize text while preserving hyphenated identifiers and splitting parts."""
    raw_tokens = re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower())
    expanded: list[str] = []
    for tok in raw_tokens:
        expanded.append(tok)
        if "-" in tok:
            expanded.extend(part for part in tok.split("-") if part)
    return expanded


def _load_playbook_sections() -> list[dict[str, str]]:
    """Parse markdown playbooks into searchable sections."""
    sections: list[dict[str, str]] = []
    if not PLAYBOOKS_DIR.exists():
        return sections

    for path in sorted(PLAYBOOKS_DIR.glob("*.md")):
        raw = path.read_text(encoding="utf-8")
        lines = raw.splitlines()
        doc_title = path.stem
        for line in lines:
            if line.startswith("# "):
                doc_title = line[2:].strip()
                break

        current_heading = "Overview"
        current_lines: list[str] = []
        for line in lines:
            if line.startswith("## "):
                body = "\n".join(current_lines).strip()
                if body and not body.startswith("# "):
                    sections.append(
                        {
                            "playbook": path.name,
                            "title": doc_title,
                            "section": current_heading,
                            "content": body,
                        }
                    )
                current_heading = line[3:].strip()
                current_lines = []
            elif not line.startswith("# "):
                current_lines.append(line)

        trailing = "\n".join(current_lines).strip()
        if trailing:
            sections.append(
                {
                    "playbook": path.name,
                    "title": doc_title,
                    "section": current_heading,
                    "content": trailing,
                }
            )

    return sections


def _query_service_catalog_impl(
    service_name: str | None = None,
    tier: str | None = None,
) -> dict[str, Any]:
    """Query SQLite services and SLO tables with optional filters."""
    init_db()
    clauses: list[str] = []
    params: list[Any] = []

    if service_name:
        clauses.append("LOWER(s.name) LIKE LOWER(?)")
        params.append(f"%{service_name.strip()}%")
    if tier:
        clauses.append("LOWER(s.tier) = LOWER(?)")
        params.append(tier.strip())

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT
            s.name,
            s.tier,
            s.owner_team,
            s.repo,
            s.language,
            s.dependencies,
            s.port,
            s.status,
            slo.availability_target,
            slo.current_availability,
            slo.p99_latency_target_ms,
            slo.current_p99_ms,
            slo.error_budget_remaining_pct,
            slo.window_days
        FROM services s
        LEFT JOIN slos slo ON slo.service_name = s.name
        {where_sql}
        ORDER BY s.tier ASC, s.name ASC
    """
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()

    results: list[dict[str, Any]] = []
    for row in rows:
        item = row_to_dict(row)
        item["dependencies"] = json.loads(item["dependencies"])
        results.append(item)

    return {
        "services": results,
        "count": len(results),
        "filters": {"service_name": service_name, "tier": tier},
    }


def _check_deployment_health_impl(service_name: str) -> dict[str, Any]:
    """Inspect recent deployments, active incidents, and SLO posture for a service."""
    init_db()
    target = service_name.strip()
    with get_connection() as conn:
        svc_row = conn.execute(
            "SELECT * FROM services WHERE LOWER(name) = LOWER(?)",
            (target,),
        ).fetchone()
        if svc_row is None:
            return {
                "found": False,
                "service_name": target,
                "rollout_health_status": "unknown",
                "error": f"Service '{target}' does not exist in the telemetry catalog.",
            }

        canonical_name = svc_row["name"]
        deploy_rows = conn.execute(
            """
            SELECT * FROM deployments
            WHERE service_name = ?
            ORDER BY minutes_ago ASC
            """,
            (canonical_name,),
        ).fetchall()
        incident_rows = conn.execute(
            """
            SELECT * FROM incidents
            WHERE service_name = ? AND status = 'open'
            ORDER BY severity ASC, started_at DESC
            """,
            (canonical_name,),
        ).fetchall()
        slo_row = conn.execute(
            "SELECT * FROM slos WHERE service_name = ?",
            (canonical_name,),
        ).fetchone()

    deployments = [row_to_dict(r) for r in deploy_rows]
    active_incidents = [row_to_dict(r) for r in incident_rows]
    slo = row_to_dict(slo_row) if slo_row else None

    latest = deployments[0] if deployments else None
    previous_healthy = next(
        (d for d in deployments[1:] if d["status"] == "healthy"),
        None,
    )

    has_sev1 = any(inc["severity"] == "SEV-1" for inc in active_incidents)
    has_sev2 = any(inc["severity"] == "SEV-2" for inc in active_incidents)
    budget_pct = float(slo["error_budget_remaining_pct"]) if slo else 100.0
    error_rate = float(latest["error_rate_pct"]) if latest else 0.0
    minutes_ago = int(latest["minutes_ago"]) if latest else 9999
    consumer_lag = int(latest["consumer_lag"]) if latest else 0

    if has_sev1 or (error_rate > 2.0 and minutes_ago <= 120) or budget_pct < 10.0:
        health_status = "rollback_recommended"
        if previous_healthy:
            recommended_action = (
                f"Initiate immediate rollback of {canonical_name} from {latest['version']} "
                f"({latest['git_sha']}) to healthy revision {previous_healthy['version']} "
                f"({previous_healthy['git_sha']})."
            )
        else:
            recommended_action = (
                f"Halt traffic expansion and mitigate active SEV-1 conditions on {canonical_name}."
            )
    elif has_sev2 or error_rate > 0.25 or consumer_lag > 1000 or (latest and latest["status"] == "degraded"):
        health_status = "degraded"
        recommended_action = (
            f"Investigate degradation on {canonical_name} (lag={consumer_lag}, "
            f"error_rate={error_rate}%) and consult matching incident playbook."
        )
    else:
        health_status = "healthy"
        recommended_action = f"{canonical_name} deployment posture is healthy within SLO targets."

    return {
        "found": True,
        "service_name": canonical_name,
        "tier": svc_row["tier"],
        "rollout_health_status": health_status,
        "latest_deployment": latest,
        "previous_healthy_deployment": previous_healthy,
        "recent_deployments": deployments,
        "active_incidents": active_incidents,
        "slo": slo,
        "recommended_action": recommended_action,
    }


def _search_incident_playbooks_impl(query: str, top_k: int = 3) -> dict[str, Any]:
    """Search operational markdown playbooks using TF-IDF + keyword boosting."""
    sections = _load_playbook_sections()
    query_tokens = _tokenize(query)
    if not sections or not query_tokens:
        return {"query": query, "matches": [], "total_sections_indexed": len(sections)}

    doc_tokens: list[list[str]] = []
    doc_freq: Counter[str] = Counter()
    for sec in sections:
        combined = f"{sec['playbook']} {sec['title']} {sec['section']} {sec['content']}"
        tokens = _tokenize(combined)
        doc_tokens.append(tokens)
        for unique_tok in set(tokens):
            doc_freq[unique_tok] += 1

    num_docs = len(sections)
    scored: list[dict[str, Any]] = []
    query_lower = query.lower()

    for idx, sec in enumerate(sections):
        tokens = doc_tokens[idx]
        tf = Counter(tokens)
        total_len = max(len(tokens), 1)
        score = 0.0
        matched_terms: set[str] = set()

        for qtok in set(query_tokens):
            if tf[qtok] > 0:
                matched_terms.add(qtok)
                idf = math.log((1.0 + num_docs) / (1.0 + doc_freq[qtok])) + 1.0
                score += (tf[qtok] / total_len) * idf

        header_text = f"{sec['playbook']} {sec['title']} {sec['section']}".lower()
        for qtok in set(query_tokens):
            if qtok in header_text:
                score += 0.25

        if query_lower in sec["content"].lower() or query_lower in header_text:
            score += 0.5

        if score > 0:
            scored.append(
                {
                    "playbook": sec["playbook"],
                    "title": sec["title"],
                    "section": sec["section"],
                    "score": round(score, 4),
                    "matched_terms": sorted(matched_terms),
                    "content": sec["content"],
                }
            )

    scored.sort(key=lambda item: item["score"], reverse=True)
    return {
        "query": query,
        "matches": scored[:top_k],
        "total_sections_indexed": num_docs,
    }


def _validate_change_window_impl(
    tier: str,
    day_of_week: str,
    utc_hour: int,
    open_sev1: bool = False,
    error_budget_pct: float = 100.0,
) -> dict[str, Any]:
    """Evaluate deployment readiness against policies.json rules."""
    policies = json.loads(POLICIES_PATH.read_text(encoding="utf-8"))
    windows: list[dict[str, Any]] = policies.get("change_windows", [])
    rule = next((w for w in windows if w["tier"].lower() == tier.strip().lower()), None)

    if rule is None:
        return {
            "allowed": False,
            "policy_id": "CW-UNKNOWN",
            "tier": tier,
            "day_of_week": day_of_week,
            "utc_hour": utc_hour,
            "requires_approval_from": ["SRE Lead"],
            "max_concurrent_deploys": 0,
            "reasons": [f"No change window policy defined for tier '{tier}'."],
        }

    reasons: list[str] = []
    allowed = True
    policy_id = rule["id"]
    allowed_days = rule.get("allowed_days", [])
    start_hour, end_hour = rule.get("allowed_utc_hours", [0, 24])

    if rule.get("freeze_active"):
        allowed = False
        reasons.append(f"Policy {policy_id} has an active global deployment freeze.")

    if day_of_week not in allowed_days:
        allowed = False
        if tier == "Tier-0" and day_of_week in {"Saturday", "Sunday"}:
            reasons.append(
                f"Blocked by weekend_tier0_rollout: {day_of_week} is outside {policy_id} allowed days ({', '.join(allowed_days)})."
            )
        else:
            reasons.append(
                f"{day_of_week} is outside {policy_id} allowed days ({', '.join(allowed_days)})."
            )

    if not (start_hour <= utc_hour < end_hour):
        allowed = False
        reasons.append(
            f"{utc_hour:02d}:00 UTC is outside {policy_id} maintenance window "
            f"[{start_hour:02d}:00, {end_hour:02d}:00) UTC."
        )

    if open_sev1:
        allowed = False
        reasons.append(
            "Blocked by open_sev1_incident: production rollouts are prohibited while a SEV-1 incident is open."
        )

    if error_budget_pct < 10.0:
        allowed = False
        reasons.append(
            f"Blocked by error_budget_exhausted_under_10_percent: remaining error budget is {error_budget_pct:.1f}% (< 10.0%)."
        )

    if allowed:
        reasons.append(
            f"Approved under {policy_id}: {day_of_week} {utc_hour:02d}:00 UTC is within allowed window, "
            f"no open SEV-1 incident, and error budget is {error_budget_pct:.1f}% (>= 10.0%)."
        )

    return {
        "allowed": allowed,
        "policy_id": policy_id,
        "tier": rule["tier"],
        "day_of_week": day_of_week,
        "utc_hour": utc_hour,
        "open_sev1": open_sev1,
        "error_budget_pct": error_budget_pct,
        "requires_approval_from": rule.get("requires_approval_from", []),
        "max_concurrent_deploys": rule.get("max_concurrent_deploys", 1),
        "reasons": reasons,
    }


@mcp_server.tool(
    name="query_service_catalog",
    description="Query microservice ownership, tier, dependencies, and SLO telemetry from SQLite.",
)
def query_service_catalog(service_name: str | None = None, tier: str | None = None) -> dict[str, Any]:
    """MCP tool wrapper for querying services and SLOs."""
    return _query_service_catalog_impl(service_name=service_name, tier=tier)


@mcp_server.tool(
    name="check_deployment_health",
    description="Inspect latest rollout SHA, error rate, p99 latency, active incidents, and compute rollout health status.",
)
def check_deployment_health(service_name: str) -> dict[str, Any]:
    """MCP tool wrapper for deployment health diagnostics."""
    return _check_deployment_health_impl(service_name=service_name)


@mcp_server.tool(
    name="search_incident_playbooks",
    description="Search SRE operational markdown playbooks for triage and escalation procedures.",
)
def search_incident_playbooks(query: str, top_k: int = 3) -> dict[str, Any]:
    """MCP tool wrapper for searching incident playbooks."""
    return _search_incident_playbooks_impl(query=query, top_k=top_k)


@mcp_server.tool(
    name="validate_change_window",
    description="Evaluate rollout eligibility against change window policies, open SEV-1 state, and remaining error budget.",
)
def validate_change_window(
    tier: str,
    day_of_week: str,
    utc_hour: int,
    open_sev1: bool = False,
    error_budget_pct: float = 100.0,
) -> dict[str, Any]:
    """MCP tool wrapper for change window policy evaluation."""
    return _validate_change_window_impl(
        tier=tier,
        day_of_week=day_of_week,
        utc_hour=utc_hour,
        open_sev1=open_sev1,
        error_budget_pct=error_budget_pct,
    )


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "query_service_catalog",
        "title": "Query Service Catalog",
        "description": "Query microservice ownership, tier, upstream dependencies, and 30d SLO metrics from SQLite.",
        "annotations": {"readOnlyHint": True, "idempotentHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "service_name": {
                    "type": ["string", "null"],
                    "description": "Optional service name filter (e.g., checkout-api, auth-service).",
                },
                "tier": {
                    "type": ["string", "null"],
                    "enum": ["Tier-0", "Tier-1", None],
                    "description": "Optional criticality tier filter.",
                },
            },
            "additionalProperties": False,
        },
        "sampleArguments": {"service_name": "checkout-api"},
    },
    {
        "name": "check_deployment_health",
        "title": "Check Deployment Health",
        "description": "Inspect recent deployment SHAs, 5xx error rates, consumer lag, active incidents, and compute rollout health (healthy | degraded | rollback_recommended).",
        "annotations": {"readOnlyHint": True, "idempotentHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "service_name": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Exact target service name to inspect.",
                },
            },
            "required": ["service_name"],
            "additionalProperties": False,
        },
        "sampleArguments": {"service_name": "checkout-api"},
    },
    {
        "name": "search_incident_playbooks",
        "title": "Search Incident Playbooks",
        "description": "Search markdown SRE incident playbooks with TF-IDF relevance scoring and return matching operational sections.",
        "annotations": {"readOnlyHint": True, "idempotentHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "minLength": 1,
                    "description": "Symptom keywords, service name, or policy phrase.",
                },
                "top_k": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 10,
                    "default": 3,
                    "description": "Maximum number of playbook sections to return.",
                },
            },
            "required": ["query"],
            "additionalProperties": False,
        },
        "sampleArguments": {"query": "checkout-api 5xx rollback", "top_k": 2},
    },
    {
        "name": "validate_change_window",
        "title": "Validate Change Window",
        "description": "Evaluate rollout rules in policies.json for service tier, UTC schedule, open SEV-1 status, and remaining error budget.",
        "annotations": {"readOnlyHint": True, "idempotentHint": True},
        "inputSchema": {
            "type": "object",
            "properties": {
                "tier": {
                    "type": "string",
                    "enum": ["Tier-0", "Tier-1"],
                    "description": "Service tier.",
                },
                "day_of_week": {
                    "type": "string",
                    "enum": [
                        "Monday",
                        "Tuesday",
                        "Wednesday",
                        "Thursday",
                        "Friday",
                        "Saturday",
                        "Sunday",
                    ],
                    "description": "Day of week in UTC.",
                },
                "utc_hour": {
                    "type": "integer",
                    "minimum": 0,
                    "maximum": 23,
                    "description": "Planned UTC deployment hour (0-23).",
                },
                "open_sev1": {
                    "type": "boolean",
                    "default": False,
                    "description": "Whether a SEV-1 incident is currently open on the service.",
                },
                "error_budget_pct": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 100.0,
                    "default": 100.0,
                    "description": "Remaining 30d error budget percentage.",
                },
            },
            "required": ["tier", "day_of_week", "utc_hour"],
            "additionalProperties": False,
        },
        "sampleArguments": {
            "tier": "Tier-0",
            "day_of_week": "Tuesday",
            "utc_hour": 4,
            "open_sev1": True,
            "error_budget_pct": 6.8,
        },
    },
]

_TOOL_HANDLERS = {
    "query_service_catalog": _query_service_catalog_impl,
    "check_deployment_health": _check_deployment_health_impl,
    "search_incident_playbooks": _search_incident_playbooks_impl,
    "validate_change_window": _validate_change_window_impl,
}

_TOOL_BY_NAME = {tool["name"]: tool for tool in TOOL_DEFINITIONS}


def list_mcp_tools() -> list[dict[str, Any]]:
    """Return MCP tool definitions with full JSON Schema inputSchema."""
    return [dict(tool) for tool in TOOL_DEFINITIONS]


def call_mcp_tool(
    name: str,
    arguments: dict[str, Any] | None = None,
    simulate_transient_fault: bool = False,
    attempt: int = 1,
    request_id: str | int | None = None,
) -> dict[str, Any]:
    """Validate arguments against JSON Schema and dispatch a JSON-RPC 2.0 MCP tools/call."""
    started = time.perf_counter()
    req_id = request_id or f"req-{uuid.uuid4().hex[:8]}"
    safe_args = {} if arguments is None else arguments

    jsonrpc_request = {
        "jsonrpc": "2.0",
        "id": req_id,
        "method": "tools/call",
        "params": {
            "name": name,
            "arguments": safe_args,
        },
    }

    tool_def = _TOOL_BY_NAME.get(name)
    if tool_def is None:
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "tool_name": name,
            "jsonrpc_request": jsonrpc_request,
            "jsonrpc_response": {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": -32601,
                    "message": f"Method not found: unknown MCP tool '{name}'.",
                },
            },
            "structured_content": None,
            "schema_valid": False,
            "is_error": True,
            "retryable": False,
            "latency_ms": latency_ms,
        }

    if not isinstance(safe_args, dict):
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "tool_name": name,
            "jsonrpc_request": jsonrpc_request,
            "jsonrpc_response": {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": -32602,
                    "message": "Invalid params: tool arguments must be a JSON object.",
                },
            },
            "structured_content": None,
            "schema_valid": False,
            "is_error": True,
            "retryable": False,
            "latency_ms": latency_ms,
        }

    try:
        jsonschema.validate(instance=safe_args, schema=tool_def["inputSchema"])
    except jsonschema.ValidationError as exc:
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "tool_name": name,
            "jsonrpc_request": jsonrpc_request,
            "jsonrpc_response": {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": -32602,
                    "message": f"Invalid params: {exc.message}",
                    "data": {
                        "validation_error": exc.message,
                        "path": list(exc.path),
                        "validator": exc.validator,
                    },
                },
            },
            "structured_content": None,
            "schema_valid": False,
            "is_error": True,
            "retryable": False,
            "latency_ms": latency_ms,
        }

    if simulate_transient_fault and attempt == 1:
        # Simulated downstream transport blip to demonstrate retry and recovery tracing.
        time.sleep(0.012)
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return {
            "tool_name": name,
            "jsonrpc_request": jsonrpc_request,
            "jsonrpc_response": {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {
                    "code": -32001,
                    "message": "Transient upstream telemetry timeout (retryable).",
                    "data": {
                        "retryable": True,
                        "attempt": attempt,
                        "backoff_hint_ms": 40,
                    },
                },
            },
            "structured_content": None,
            "schema_valid": True,
            "is_error": True,
            "retryable": True,
            "latency_ms": latency_ms,
        }

    handler = _TOOL_HANDLERS[name]
    result_payload = handler(**safe_args)
    is_tool_error = result_payload.get("found") is False
    latency_ms = round((time.perf_counter() - started) * 1000, 2)

    jsonrpc_response = {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": {
            "content": [
                {
                    "type": "text",
                    "text": json.dumps(result_payload, indent=2),
                }
            ],
            "structuredContent": result_payload,
            "isError": is_tool_error,
        },
    }

    return {
        "tool_name": name,
        "jsonrpc_request": jsonrpc_request,
        "jsonrpc_response": jsonrpc_response,
        "structured_content": result_payload,
        "schema_valid": True,
        "is_error": is_tool_error,
        "retryable": False,
        "latency_ms": latency_ms,
    }


if __name__ == "__main__":
    init_db()
    mcp_server.run(transport="stdio")
