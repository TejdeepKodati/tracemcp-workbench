# TraceMCP Workbench

An agentic tool-calling observability cockpit and Model Context Protocol (MCP) workbench for diagnosing microservice rollouts, validating JSON Schemas, tracing transient fault retries, and enforcing SRE change windows.

## Architecture

```mermaid
flowchart LR
    UI["Angular Telemetry Console\n(Waterfall + JSON-RPC Inspector)"] --> API["FastAPI Bridge\n(/api/agent/run, /api/mcp/call, /api/evals/run)"]
    API --> ORCH["Agent Orchestrator\n(Deterministic / OpenAI Tool Loop + Retry)"]
    ORCH -->|"JSON-RPC 2.0 + JSON Schema"| MCP["TraceMCP Server\n(mcp.server.mcpserver.MCPServer)"]
    CLI["External MCP Client\n(stdio transport)"] -->|"python -m backend.app.mcp_server"| MCP
    MCP --> DB["SQLite Telemetry DB\n(ops.db / /tmp/tracemcp_ops.db)"]
    MCP --> PB["Markdown Playbooks\n(TF-IDF Search)"]
    MCP --> POL["Rollout Policies\n(policies.json)"]
```

## Features

- **Real MCP Server (`stdio` + In-Process JSON-RPC 2.0)**: Built with the official Python `mcp` SDK (`MCPServer`) exposing 4 strictly typed tools with JSON Schema validation:
  1. `query_service_catalog` — Queries microservice ownership, criticality tier, upstream dependencies, and 30-day SLO budgets from SQLite.
  2. `check_deployment_health` — Inspects recent rollout SHAs, error rates, p99 latency, consumer lag, and active incidents (`healthy` | `degraded` | `rollback_recommended`).
  3. `search_incident_playbooks` — Searches operational markdown playbooks using TF-IDF + keyword scoring.
  4. `validate_change_window` — Evaluates `policies.json` maintenance windows, active SEV-1 blocks, and `<10%` error budget gates.
- **Distributed Trace Waterfall & Retry Recovery**: Every agent execution records ordered `planner`, `retry`, `mcp_tool`, and `synthesizer` spans with `start_offset_ms`, `latency_ms`, `schema_valid`, and exact JSON-RPC 2.0 `tools/call` envelopes. Toggle **Simulate Transient Fault** to inject a retryable `-32001` timeout and observe automated backoff recovery.
- **Interactive MCP Tool Catalog**: Inspect each tool's `inputSchema`, edit `tools/call` JSON arguments, test `-32602` schema rejections, and inspect live JSON-RPC wire payloads.
- **Automated Eval Benchmark**: Run a 6-case suite verifying tool precision, incident triage, SEV-1 rollout blocks, fault recovery, and strict JSON Schema validation.

## MCP `stdio` Setup

Any MCP-compatible client can attach directly to the stdio transport:

```json
{
  "mcpServers": {
    "tracemcp-ops": {
      "command": "python",
      "args": ["-m", "backend.app.mcp_server"]
    }
  }
}
```

## Local Development

### 1. Backend (FastAPI + SQLite + MCP)

```bash
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS/Linux:
# source .venv/bin/activate

pip install -r requirements.txt uvicorn
cp .env.example .env
uvicorn backend.app.main:app --reload --port 8000
```

Leave `OPENAI_API_KEY` blank in `.env` to run with the zero-config deterministic MCP tool planner, or set `OPENAI_API_KEY` to enable live OpenAI-compatible tool-calling mode.

### 2. Frontend (Angular 22 Standalone + Signals)

```bash
cd frontend
npm install
npm start
```

The Angular dev server proxies `/api/*` requests to `http://127.0.0.1:8000` via `frontend/proxy.conf.json`.

### 3. Production Frontend Build

```bash
cd frontend
npm run build
```

Production assets output to `frontend/dist/frontend/browser`.

## Running Tests

```bash
pytest -v
```

Tests cover SQLite initialization and serverless `/tmp` fallback, official `MCPServer` tool registration, all 4 MCP tools, JSON Schema `-32602` validation errors, simulated `-32001` fault retry recovery, the 6-case evaluation benchmark, and all FastAPI endpoints.

## Docker

```bash
docker compose up --build
```

The multi-stage `Dockerfile` builds the Angular browser bundle and serves both `/api/*` and the compiled SPA on `http://localhost:8000`.

## Vercel Serverless Deployment

- `vercel.json` builds the Angular bundle (`frontend/dist/frontend/browser`) and routes `/api/*` requests to `api/index.py` (exporting the FastAPI ASGI `app`).
- When `VERCEL` is set or `backend/data` is mounted read-only, `backend/app/db.py` automatically initializes and seeds SQLite at `/tmp/tracemcp_ops.db`.
