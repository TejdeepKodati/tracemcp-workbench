"""FastAPI HTTP bridge for TraceMCP workbench, MCP tool catalog, traces, and evals."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.app.agent_runner import ensure_initial_traces, get_recent_traces, run_agent_task
from backend.app.db import get_active_db_path, init_db
from backend.app.evaluator import run_eval_suite
from backend.app.mcp_server import call_mcp_tool, list_mcp_tools

CURATED_SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "checkout-5xx-triage",
        "label": "Checkout 5xx Triage",
        "category": "Incident Response",
        "task": "Triage checkout-api 5xx surge after latest rollout and verify rollback revision.",
        "recommended_fault_injection": False,
    },
    {
        "id": "tier0-friday-gate",
        "label": "Tier-0 Friday Gate",
        "category": "Policy Gate",
        "task": "Can we ship a Tier-0 auth-service rollout on Friday at 15:00 UTC?",
        "recommended_fault_injection": True,
    },
    {
        "id": "search-indexer-lag",
        "label": "Search Lag Backlog",
        "category": "Capacity & Scaling",
        "task": "Diagnose search-indexer Kafka lag backlog and verify Wednesday 14:00 UTC Tier-1 scaling window.",
        "recommended_fault_injection": False,
    },
    {
        "id": "tier0-sev1-block",
        "label": "SEV-1 Rollout Block",
        "category": "Change Control",
        "task": "Check if checkout-api can deploy a hotfix during Tuesday 04:00 UTC maintenance window.",
        "recommended_fault_injection": False,
    },
]


class McpCallRequest(BaseModel):
    """Direct JSON-RPC 2.0 tools/call invocation request."""

    name: str = Field(..., min_length=1, description="MCP tool name")
    arguments: dict[str, Any] = Field(default_factory=dict)
    simulate_transient_fault: bool = False
    attempt: int = Field(default=1, ge=1, le=5)


class AgentRunRequest(BaseModel):
    """Agent execution payload."""

    task: str = Field(..., min_length=1, max_length=2000)
    simulate_fault: bool = False
    api_key: str | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    ensure_initial_traces()
    yield


app = FastAPI(
    title="TraceMCP Workbench API",
    version="1.0.0",
    description="Observability cockpit and Model Context Protocol bridge for SRE agent workflows.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    """Return service health, active SQLite path, and runtime mode."""
    db_path = init_db()
    tools = list_mcp_tools()
    has_llm_key = bool(os.environ.get("OPENAI_API_KEY", "").strip())
    return {
        "status": "ok",
        "service": "tracemcp-workbench",
        "mcp_server": "tracemcp-ops",
        "protocol": "MCP / JSON-RPC 2.0",
        "tools_count": len(tools),
        "db_backend": "sqlite",
        "db_path": str(db_path),
        "active_db": str(get_active_db_path()),
        "default_mode": "llm" if has_llm_key else "deterministic",
    }


@app.get("/api/mcp/tools")
def get_mcp_tools() -> dict[str, Any]:
    """Return all registered MCP tool schemas."""
    return {
        "server": "tracemcp-ops",
        "protocol": "MCP / JSON-RPC 2.0",
        "tools": list_mcp_tools(),
    }


@app.post("/api/mcp/call")
def invoke_mcp_tool(payload: McpCallRequest) -> dict[str, Any]:
    """Invoke a single MCP tool via JSON-RPC 2.0 tools/call envelope."""
    init_db()
    return call_mcp_tool(
        name=payload.name,
        arguments=payload.arguments,
        simulate_transient_fault=payload.simulate_transient_fault,
        attempt=payload.attempt,
    )


@app.get("/api/scenarios")
def get_scenarios() -> dict[str, Any]:
    """Return curated SRE operational tasks."""
    return {"scenarios": CURATED_SCENARIOS}


@app.post("/api/agent/run")
def run_agent(payload: AgentRunRequest) -> dict[str, Any]:
    """Run the MCP agent orchestrator and return a structured TraceRun."""
    clean_task = payload.task.strip()
    if not clean_task:
        raise HTTPException(status_code=422, detail="Task prompt must not be empty.")
    trace_run = run_agent_task(
        task=clean_task,
        simulate_fault=payload.simulate_fault,
        api_key=payload.api_key,
        store_in_buffer=True,
    )
    return trace_run.model_dump()


@app.get("/api/traces")
def list_traces() -> dict[str, Any]:
    """Return recent agent trace runs newest-first."""
    init_db()
    traces = get_recent_traces()
    return {"traces": traces, "count": len(traces)}


@app.post("/api/evals/run")
def execute_evals() -> dict[str, Any]:
    """Execute the automated TraceMCP evaluation benchmark suite."""
    return run_eval_suite()


_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
_STATIC_CANDIDATES = [
    _PROJECT_ROOT / "static",
    _PROJECT_ROOT / "frontend" / "dist" / "frontend" / "browser",
]
for _static_dir in _STATIC_CANDIDATES:
    if _static_dir.exists() and (_static_dir / "index.html").exists():
        app.mount("/", StaticFiles(directory=str(_static_dir), html=True), name="static")
        break
