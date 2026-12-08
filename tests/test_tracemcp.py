"""Comprehensive test suite for TraceMCP backend, MCP server, agent runner, evals, and FastAPI."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app.agent_runner import run_agent_task
from backend.app.db import get_connection, init_db, resolve_db_path
from backend.app.evaluator import run_eval_suite
from backend.app.main import app
from backend.app.mcp_server import call_mcp_tool, list_mcp_tools, mcp_server


@pytest.fixture(autouse=True)
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Use an isolated temporary SQLite DB for every test."""
    db_file = tmp_path / "test_ops.db"
    monkeypatch.setenv("TRACEMCP_DB_PATH", str(db_file))
    init_db(db_file, force_reseed=True)
    return db_file


def test_sqlite_initialization_and_serverless_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify SQLite tables, seeded records, and VERCEL temp fallback path."""
    with get_connection() as conn:
        services = [r["name"] for r in conn.execute("SELECT name FROM services").fetchall()]
        assert set(services) == {
            "auth-service",
            "checkout-api",
            "search-indexer",
            "ledger-worker",
            "edge-proxy",
        }
        assert conn.execute("SELECT COUNT(*) FROM deployments").fetchone()[0] >= 5
        assert conn.execute("SELECT COUNT(*) FROM incidents").fetchone()[0] >= 2
        assert conn.execute("SELECT COUNT(*) FROM slos").fetchone()[0] == 5

    monkeypatch.delenv("TRACEMCP_DB_PATH", raising=False)
    monkeypatch.setenv("VERCEL", "1")
    vercel_path = resolve_db_path()
    assert vercel_path.name == "tracemcp_ops.db"


def test_mcp_sdk_server_registers_all_four_tools() -> None:
    """Verify official mcp.server.mcpserver.MCPServer exposes all 4 tools and executes."""
    tools = asyncio.run(mcp_server.list_tools())
    tool_names = {t.name for t in tools}
    assert tool_names == {
        "query_service_catalog",
        "check_deployment_health",
        "search_incident_playbooks",
        "validate_change_window",
    }

    sdk_result = asyncio.run(
        mcp_server.call_tool("query_service_catalog", {"service_name": "checkout-api"})
    )
    assert sdk_result.is_error is False
    assert len(list_mcp_tools()) == 4


def test_mcp_tools_functional_outputs() -> None:
    """Verify all 4 MCP tools return accurate domain telemetry and policy evaluations."""
    cat_res = call_mcp_tool("query_service_catalog", {"tier": "Tier-0"})
    assert cat_res["schema_valid"] is True
    assert cat_res["is_error"] is False
    svc_names = {s["name"] for s in cat_res["structured_content"]["services"]}
    assert svc_names == {"auth-service", "checkout-api", "ledger-worker", "edge-proxy"}

    chk_health = call_mcp_tool("check_deployment_health", {"service_name": "checkout-api"})
    assert chk_health["structured_content"]["rollout_health_status"] == "rollback_recommended"
    assert chk_health["structured_content"]["previous_healthy_deployment"]["git_sha"] == "4a1b09e"

    srch_health = call_mcp_tool("check_deployment_health", {"service_name": "search-indexer"})
    assert srch_health["structured_content"]["rollout_health_status"] == "degraded"
    assert srch_health["structured_content"]["latest_deployment"]["consumer_lag"] == 18420

    auth_health = call_mcp_tool("check_deployment_health", {"service_name": "auth-service"})
    assert auth_health["structured_content"]["rollout_health_status"] == "healthy"

    missing_health = call_mcp_tool("check_deployment_health", {"service_name": "unknown-svc"})
    assert missing_health["is_error"] is True
    assert missing_health["structured_content"]["found"] is False

    pb_res = call_mcp_tool(
        "search_incident_playbooks",
        {"query": "checkout-api 5xx rollback", "top_k": 2},
    )
    assert pb_res["structured_content"]["matches"][0]["playbook"] == "checkout_5xx.md"

    allowed_win = call_mcp_tool(
        "validate_change_window",
        {
            "tier": "Tier-0",
            "day_of_week": "Tuesday",
            "utc_hour": 4,
            "open_sev1": False,
            "error_budget_pct": 88.4,
        },
    )
    assert allowed_win["structured_content"]["allowed"] is True
    assert allowed_win["structured_content"]["policy_id"] == "CW-TIER0-PROD"

    blocked_sev1 = call_mcp_tool(
        "validate_change_window",
        {
            "tier": "Tier-0",
            "day_of_week": "Tuesday",
            "utc_hour": 4,
            "open_sev1": True,
            "error_budget_pct": 6.8,
        },
    )
    assert blocked_sev1["structured_content"]["allowed"] is False
    assert any("open_sev1_incident" in r for r in blocked_sev1["structured_content"]["reasons"])


def test_mcp_schema_validation_errors() -> None:
    """Verify strict JSON Schema enforcement and JSON-RPC error envelopes."""
    bad_hour = call_mcp_tool(
        "validate_change_window",
        {"tier": "Tier-0", "day_of_week": "Tuesday", "utc_hour": 29},
    )
    assert bad_hour["schema_valid"] is False
    assert bad_hour["is_error"] is True
    assert bad_hour["jsonrpc_response"]["error"]["code"] == -32602

    missing_req = call_mcp_tool("check_deployment_health", {})
    assert missing_req["schema_valid"] is False
    assert missing_req["jsonrpc_response"]["error"]["code"] == -32602

    extra_prop = call_mcp_tool(
        "query_service_catalog",
        {"service_name": "auth-service", "unexpected_field": True},
    )
    assert extra_prop["schema_valid"] is False

    unknown_tool = call_mcp_tool("does_not_exist", {})
    assert unknown_tool["schema_valid"] is False
    assert unknown_tool["jsonrpc_response"]["error"]["code"] == -32601


def test_simulated_transient_fault_and_agent_retry_recovery() -> None:
    """Verify -32001 fault simulation and agent retry-with-backoff recovery spans."""
    first_attempt = call_mcp_tool(
        "query_service_catalog",
        {"service_name": "auth-service"},
        simulate_transient_fault=True,
        attempt=1,
    )
    assert first_attempt["is_error"] is True
    assert first_attempt["retryable"] is True
    assert first_attempt["jsonrpc_response"]["error"]["code"] == -32001

    second_attempt = call_mcp_tool(
        "query_service_catalog",
        {"service_name": "auth-service"},
        simulate_transient_fault=True,
        attempt=2,
    )
    assert second_attempt["is_error"] is False
    assert second_attempt["structured_content"]["count"] == 1

    trace = run_agent_task(
        task="Can we ship a Tier-0 auth-service rollout on Friday at 15:00 UTC?",
        simulate_fault=True,
        store_in_buffer=False,
    )
    assert trace.mode == "deterministic"
    assert trace.status == "completed_with_retries"
    retry_spans = [s for s in trace.spans if s.kind == "retry"]
    recovered_spans = [s for s in trace.spans if s.status == "recovered"]
    assert len(retry_spans) == 1
    assert len(recovered_spans) == 1
    assert recovered_spans[0].retry_count == 1
    assert "BLOCKED" in trace.final_answer


def test_evaluation_suite_passes_all_cases() -> None:
    """Verify automated eval benchmark achieves 100% pass rate and schema compliance."""
    report = run_eval_suite()
    assert report["total_cases"] == 6
    assert report["passed_cases"] == 6
    assert report["failed_cases"] == 0
    assert report["pass_rate_pct"] == 100.0
    assert report["tool_precision_pct"] == 100.0
    assert report["schema_validity_rate_pct"] == 100.0


def test_fastapi_endpoints_and_vercel_entrypoint() -> None:
    """Verify all FastAPI endpoints and Vercel ASGI entrypoint import."""
    from api.index import app as vercel_app

    assert vercel_app is app

    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"
        assert health.json()["tools_count"] == 4

        tools_resp = client.get("/api/mcp/tools")
        assert tools_resp.status_code == 200
        assert len(tools_resp.json()["tools"]) == 4

        call_resp = client.post(
            "/api/mcp/call",
            json={
                "name": "check_deployment_health",
                "arguments": {"service_name": "checkout-api"},
            },
        )
        assert call_resp.status_code == 200
        assert call_resp.json()["schema_valid"] is True
        assert (
            call_resp.json()["structured_content"]["rollout_health_status"]
            == "rollback_recommended"
        )

        scenarios_resp = client.get("/api/scenarios")
        assert scenarios_resp.status_code == 200
        assert len(scenarios_resp.json()["scenarios"]) == 4

        traces_resp = client.get("/api/traces")
        assert traces_resp.status_code == 200
        assert len(traces_resp.json()["traces"]) >= 2

        run_resp = client.post(
            "/api/agent/run",
            json={
                "task": "Diagnose search-indexer Kafka lag backlog and verify Wednesday 14:00 UTC Tier-1 scaling window.",
                "simulate_fault": True,
            },
        )
        assert run_resp.status_code == 200
        run_data = run_resp.json()
        assert run_data["status"] == "completed_with_retries"
        assert any(s["kind"] == "retry" for s in run_data["spans"])

        empty_run = client.post("/api/agent/run", json={"task": "   "})
        assert empty_run.status_code == 422

        eval_resp = client.post("/api/evals/run")
        assert eval_resp.status_code == 200
        assert eval_resp.json()["pass_rate_pct"] == 100.0
