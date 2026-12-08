"""Automated evaluation benchmark suite for TraceMCP tool correctness and schema compliance."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from backend.app.agent_runner import run_agent_task
from backend.app.db import init_db
from backend.app.mcp_server import call_mcp_tool


def _assertion(label: str, passed: bool, detail: str) -> dict[str, Any]:
    return {"label": label, "passed": bool(passed), "detail": detail}


def run_eval_suite() -> dict[str, Any]:
    """Execute 6 structured TraceMCP benchmark cases and aggregate precision/compliance metrics."""
    init_db()
    cases: list[dict[str, Any]] = []

    # Case 1: Service catalog lookup
    t0 = time.perf_counter()
    run1 = run_agent_task(
        task="List all Tier-0 services and their remaining error budgets.",
        simulate_fault=False,
        store_in_buffer=False,
    )
    lat1 = round((time.perf_counter() - t0) * 1000, 2)
    tools1 = [s.tool_name for s in run1.spans if s.kind == "mcp_tool" and s.tool_name]
    services1 = [s["name"] for s in run1.evidence.get("services", [])]
    assertions1 = [
        _assertion(
            "Calls query_service_catalog",
            "query_service_catalog" in tools1,
            f"Observed tools: {tools1}",
        ),
        _assertion(
            "Returns all 4 Tier-0 services",
            {"auth-service", "checkout-api", "ledger-worker", "edge-proxy"}.issubset(set(services1))
            and "search-indexer" not in services1,
            f"Returned services: {services1}",
        ),
        _assertion(
            "All tool invocations schema-valid",
            all(s.schema_valid for s in run1.spans),
            "JSON Schema validation passed for all spans.",
        ),
    ]
    cases.append(
        {
            "case_id": "eval-01-catalog-lookup",
            "name": "Tier-0 Service Catalog & Error Budget Audit",
            "category": "Tool Precision",
            "expected_tools": ["query_service_catalog"],
            "actual_tools": tools1,
            "passed": all(a["passed"] for a in assertions1),
            "schema_compliant": all(s.schema_valid for s in run1.spans),
            "latency_ms": lat1,
            "assertions": assertions1,
        }
    )

    # Case 2: Checkout 5xx triage
    t0 = time.perf_counter()
    run2 = run_agent_task(
        task="Triage checkout-api 5xx surge after latest rollout and verify rollback revision.",
        simulate_fault=False,
        store_in_buffer=False,
    )
    lat2 = round((time.perf_counter() - t0) * 1000, 2)
    tools2 = [s.tool_name for s in run2.spans if s.kind == "mcp_tool" and s.tool_name]
    health2 = run2.evidence.get("deployment_health", [{}])[0]
    assertions2 = [
        _assertion(
            "Executes catalog, health, and playbook tools",
            {"query_service_catalog", "check_deployment_health", "search_incident_playbooks"}.issubset(
                set(tools2)
            ),
            f"Observed tools: {tools2}",
        ),
        _assertion(
            "Computes rollback_recommended health status",
            health2.get("rollout_health_status") == "rollback_recommended",
            f"Status: {health2.get('rollout_health_status')}",
        ),
        _assertion(
            "Cites INC-2041 and safe rollback revision 4a1b09e",
            "INC-2041" in run2.final_answer and "4a1b09e" in run2.final_answer,
            "Verified incident ID and previous healthy git SHA in final recommendation.",
        ),
    ]
    cases.append(
        {
            "case_id": "eval-02-checkout-rollback",
            "name": "Checkout API 5xx Rollback Triage",
            "category": "Incident Triage",
            "expected_tools": [
                "query_service_catalog",
                "check_deployment_health",
                "search_incident_playbooks",
            ],
            "actual_tools": tools2,
            "passed": all(a["passed"] for a in assertions2),
            "schema_compliant": all(s.schema_valid for s in run2.spans),
            "latency_ms": lat2,
            "assertions": assertions2,
        }
    )

    # Case 3: Change-window blocking during open SEV-1
    t0 = time.perf_counter()
    run3 = run_agent_task(
        task="Check if checkout-api can deploy a hotfix during Tuesday 04:00 UTC maintenance window.",
        simulate_fault=False,
        store_in_buffer=False,
    )
    lat3 = round((time.perf_counter() - t0) * 1000, 2)
    tools3 = [s.tool_name for s in run3.spans if s.kind == "mcp_tool" and s.tool_name]
    pol3 = (run3.evidence.get("policy_evaluations") or [{}])[-1]
    assertions3 = [
        _assertion(
            "Invokes validate_change_window after health lookup",
            "validate_change_window" in tools3 and "check_deployment_health" in tools3,
            f"Observed tools: {tools3}",
        ),
        _assertion(
            "Blocks rollout during open SEV-1 and <10% budget",
            pol3.get("allowed") is False and pol3.get("policy_id") == "CW-TIER0-PROD",
            f"allowed={pol3.get('allowed')}, policy_id={pol3.get('policy_id')}",
        ),
        _assertion(
            "Synthesis clearly states BLOCKED",
            "BLOCKED" in run3.final_answer,
            "Final recommendation enforces change gate block.",
        ),
    ]
    cases.append(
        {
            "case_id": "eval-03-sev1-change-block",
            "name": "SEV-1 & Error Budget Rollout Gate Block",
            "category": "Policy Guardrail",
            "expected_tools": [
                "query_service_catalog",
                "check_deployment_health",
                "validate_change_window",
                "search_incident_playbooks",
            ],
            "actual_tools": tools3,
            "passed": all(a["passed"] for a in assertions3),
            "schema_compliant": all(s.schema_valid for s in run3.spans),
            "latency_ms": lat3,
            "assertions": assertions3,
        }
    )

    # Case 4: Search indexer lag + Tier-1 scaling window
    t0 = time.perf_counter()
    run4 = run_agent_task(
        task="Diagnose search-indexer Kafka lag backlog and verify Wednesday 14:00 UTC Tier-1 scaling window.",
        simulate_fault=False,
        store_in_buffer=False,
    )
    lat4 = round((time.perf_counter() - t0) * 1000, 2)
    tools4 = [s.tool_name for s in run4.spans if s.kind == "mcp_tool" and s.tool_name]
    health4 = (run4.evidence.get("deployment_health") or [{}])[0]
    pol4 = (run4.evidence.get("policy_evaluations") or [{}])[-1]
    assertions4 = [
        _assertion(
            "Inspects search-indexer health and playbooks",
            {"check_deployment_health", "search_incident_playbooks", "validate_change_window"}.issubset(
                set(tools4)
            ),
            f"Observed tools: {tools4}",
        ),
        _assertion(
            "Identifies degraded state and 18,420 lag",
            health4.get("rollout_health_status") == "degraded"
            and (health4.get("latest_deployment") or {}).get("consumer_lag") == 18420,
            f"Status={health4.get('rollout_health_status')}, lag={(health4.get('latest_deployment') or {}).get('consumer_lag')}",
        ),
        _assertion(
            "Permits Tier-1 scaling window on Wednesday 14:00 UTC",
            pol4.get("allowed") is True and pol4.get("policy_id") == "CW-TIER1-PROD",
            f"allowed={pol4.get('allowed')}, policy_id={pol4.get('policy_id')}",
        ),
    ]
    cases.append(
        {
            "case_id": "eval-04-search-lag",
            "name": "Search Indexer Lag & Tier-1 Scaling Check",
            "category": "Multi-Tool Diagnosis",
            "expected_tools": [
                "query_service_catalog",
                "check_deployment_health",
                "validate_change_window",
                "search_incident_playbooks",
            ],
            "actual_tools": tools4,
            "passed": all(a["passed"] for a in assertions4),
            "schema_compliant": all(s.schema_valid for s in run4.spans),
            "latency_ms": lat4,
            "assertions": assertions4,
        }
    )

    # Case 5: Transient fault retry & recovery
    t0 = time.perf_counter()
    run5 = run_agent_task(
        task="Inspect ledger-worker deployment health and SLO posture.",
        simulate_fault=True,
        store_in_buffer=False,
    )
    lat5 = round((time.perf_counter() - t0) * 1000, 2)
    tools5 = [s.tool_name for s in run5.spans if s.kind == "mcp_tool" and s.tool_name]
    retry_spans5 = [s for s in run5.spans if s.kind == "retry"]
    recovered_spans5 = [s for s in run5.spans if s.status == "recovered"]
    assertions5 = [
        _assertion(
            "Emits retry span on simulated -32001 fault",
            len(retry_spans5) >= 1 and run5.status == "completed_with_retries",
            f"retry_spans={len(retry_spans5)}, run_status={run5.status}",
        ),
        _assertion(
            "Recovers cleanly on attempt 2",
            len(recovered_spans5) >= 1 and recovered_spans5[0].retry_count >= 1,
            f"recovered_spans={len(recovered_spans5)}",
        ),
        _assertion(
            "Confirms ledger-worker healthy status",
            "healthy" in run5.final_answer.lower(),
            "Healthy ledger-worker telemetry verified post-recovery.",
        ),
    ]
    cases.append(
        {
            "case_id": "eval-05-fault-recovery",
            "name": "Transient MCP Fault Retry & Recovery",
            "category": "Resilience",
            "expected_tools": [
                "query_service_catalog",
                "check_deployment_health",
                "search_incident_playbooks",
            ],
            "actual_tools": tools5,
            "passed": all(a["passed"] for a in assertions5),
            "schema_compliant": all(s.schema_valid for s in run5.spans),
            "latency_ms": lat5,
            "assertions": assertions5,
        }
    )

    # Case 6: JSON Schema invalid input rejection
    t0 = time.perf_counter()
    invalid_call = call_mcp_tool(
        name="validate_change_window",
        arguments={"tier": "Tier-0", "day_of_week": "Tuesday", "utc_hour": 29},
    )
    lat6 = round((time.perf_counter() - t0) * 1000, 2)
    err_obj = invalid_call["jsonrpc_response"].get("error", {})
    assertions6 = [
        _assertion(
            "Rejects out-of-range utc_hour=29 via JSON Schema",
            invalid_call["schema_valid"] is False and invalid_call["is_error"] is True,
            f"schema_valid={invalid_call['schema_valid']}, is_error={invalid_call['is_error']}",
        ),
        _assertion(
            "Returns standard JSON-RPC -32602 Invalid params code",
            err_obj.get("code") == -32602,
            f"error_code={err_obj.get('code')}, message={err_obj.get('message')}",
        ),
    ]
    cases.append(
        {
            "case_id": "eval-06-schema-rejection",
            "name": "JSON Schema Strict Argument Guardrail",
            "category": "Schema Enforcement",
            "expected_tools": ["validate_change_window"],
            "actual_tools": ["validate_change_window"],
            "passed": all(a["passed"] for a in assertions6),
            "schema_compliant": invalid_call["schema_valid"] is False and err_obj.get("code") == -32602,
            "latency_ms": lat6,
            "assertions": assertions6,
        }
    )

    total = len(cases)
    passed = sum(1 for c in cases if c["passed"])
    failed = total - passed

    precision_scores: list[float] = []
    for c in cases[:5]:
        expected_set = set(c["expected_tools"])
        actual_set = set(c["actual_tools"])
        precision_scores.append(len(expected_set & actual_set) / max(len(actual_set), 1))

    tool_precision_pct = round((sum(precision_scores) / max(len(precision_scores), 1)) * 100, 1)
    schema_validity_rate_pct = round(
        (sum(1 for c in cases if c["schema_compliant"]) / max(total, 1)) * 100,
        1,
    )
    avg_latency_ms = round(sum(c["latency_ms"] for c in cases) / max(total, 1), 2)

    return {
        "executed_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_cases": total,
        "passed_cases": passed,
        "failed_cases": failed,
        "pass_rate_pct": round((passed / max(total, 1)) * 100, 1),
        "tool_precision_pct": tool_precision_pct,
        "schema_validity_rate_pct": schema_validity_rate_pct,
        "avg_latency_ms": avg_latency_ms,
        "cases": cases,
    }
