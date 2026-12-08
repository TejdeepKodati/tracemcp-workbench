"""SQLite telemetry database initialization and query helpers for TraceMCP."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DEFAULT_LOCAL_DB = DATA_DIR / "ops.db"

_ACTIVE_DB_PATH: Path | None = None


def _is_writable_dir(directory: Path) -> bool:
    """Return True if files can be created and modified inside directory."""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _serverless_tmp_db_path() -> Path:
    """Return writable /tmp path for serverless environments."""
    tmp_dir = Path("/tmp") if os.name != "nt" and Path("/tmp").exists() else Path(tempfile.gettempdir())
    return tmp_dir / "tracemcp_ops.db"


def resolve_db_path(explicit_path: str | Path | None = None) -> Path:
    """Determine SQLite database file path with serverless read-only fallback."""
    if explicit_path is not None:
        return Path(explicit_path)

    env_path = os.environ.get("TRACEMCP_DB_PATH")
    if env_path:
        return Path(env_path)

    if os.environ.get("VERCEL"):
        return _serverless_tmp_db_path()

    if _is_writable_dir(DATA_DIR):
        return DEFAULT_LOCAL_DB

    return _serverless_tmp_db_path()


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS services (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            tier TEXT NOT NULL,
            owner_team TEXT NOT NULL,
            repo TEXT NOT NULL,
            language TEXT NOT NULL,
            dependencies TEXT NOT NULL,
            port INTEGER NOT NULL,
            status TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS slos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            service_name TEXT UNIQUE NOT NULL,
            availability_target REAL NOT NULL,
            current_availability REAL NOT NULL,
            p99_latency_target_ms INTEGER NOT NULL,
            current_p99_ms INTEGER NOT NULL,
            error_budget_remaining_pct REAL NOT NULL,
            window_days INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS deployments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            deploy_id TEXT UNIQUE NOT NULL,
            service_name TEXT NOT NULL,
            version TEXT NOT NULL,
            git_sha TEXT NOT NULL,
            deployed_at TEXT NOT NULL,
            minutes_ago INTEGER NOT NULL,
            status TEXT NOT NULL,
            error_rate_pct REAL NOT NULL,
            p99_latency_ms INTEGER NOT NULL,
            consumer_lag INTEGER NOT NULL,
            pods_ready TEXT NOT NULL,
            author TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            incident_id TEXT UNIQUE NOT NULL,
            service_name TEXT NOT NULL,
            severity TEXT NOT NULL,
            status TEXT NOT NULL,
            title TEXT NOT NULL,
            started_at TEXT NOT NULL,
            summary TEXT NOT NULL
        );
        """
    )


def _seed_data(conn: sqlite3.Connection) -> None:
    count = conn.execute("SELECT COUNT(*) FROM services").fetchone()[0]
    if count > 0:
        return

    services = [
        (
            "auth-service",
            "Tier-0",
            "identity-platform",
            "platform/auth-service",
            "Go",
            json.dumps(["token-store", "user-db"]),
            8081,
            "healthy",
        ),
        (
            "checkout-api",
            "Tier-0",
            "commerce-core",
            "platform/checkout-api",
            "Python",
            json.dumps(["auth-service", "ledger-worker", "payments-gateway"]),
            8082,
            "degraded",
        ),
        (
            "search-indexer",
            "Tier-1",
            "discovery-infra",
            "platform/search-indexer",
            "Rust",
            json.dumps(["catalog-db", "kafka-events"]),
            8083,
            "degraded",
        ),
        (
            "ledger-worker",
            "Tier-0",
            "finops-core",
            "platform/ledger-worker",
            "Go",
            json.dumps(["ledger-pg", "kafka-events"]),
            8084,
            "healthy",
        ),
        (
            "edge-proxy",
            "Tier-0",
            "traffic-edge",
            "platform/edge-proxy",
            "Rust",
            json.dumps(["auth-service", "checkout-api"]),
            8443,
            "healthy",
        ),
    ]
    conn.executemany(
        """
        INSERT INTO services (name, tier, owner_team, repo, language, dependencies, port, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        services,
    )

    slos = [
        ("auth-service", 99.99, 99.995, 45, 28, 88.4, 30),
        ("checkout-api", 99.95, 99.120, 180, 485, 6.8, 30),
        ("search-indexer", 99.90, 99.780, 250, 410, 64.2, 30),
        ("ledger-worker", 99.99, 99.992, 120, 74, 91.5, 30),
        ("edge-proxy", 99.99, 99.996, 25, 14, 94.0, 30),
    ]
    conn.executemany(
        """
        INSERT INTO slos (
            service_name, availability_target, current_availability,
            p99_latency_target_ms, current_p99_ms, error_budget_remaining_pct, window_days
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        slos,
    )

    deployments = [
        (
            "dep-chk-482",
            "checkout-api",
            "v2.19.4",
            "9f3c21a",
            "2026-12-08T17:57:00Z",
            42,
            "degraded",
            3.45,
            485,
            0,
            "11/12",
            "release-bot",
        ),
        (
            "dep-chk-481",
            "checkout-api",
            "v2.19.3",
            "4a1b09e",
            "2026-12-07T17:15:00Z",
            1520,
            "healthy",
            0.12,
            142,
            0,
            "12/12",
            "release-bot",
        ),
        (
            "dep-srch-211",
            "search-indexer",
            "v1.14.2",
            "c72d8e4",
            "2026-12-08T17:04:00Z",
            95,
            "degraded",
            0.35,
            410,
            18420,
            "6/8",
            "release-bot",
        ),
        (
            "dep-srch-210",
            "search-indexer",
            "v1.14.1",
            "61e90b2",
            "2026-12-05T09:30:00Z",
            4870,
            "healthy",
            0.05,
            195,
            180,
            "8/8",
            "release-bot",
        ),
        (
            "dep-auth-904",
            "auth-service",
            "v4.8.1",
            "e10f44b",
            "2026-12-07T12:30:00Z",
            1800,
            "healthy",
            0.04,
            28,
            0,
            "16/16",
            "release-bot",
        ),
        (
            "dep-ldg-339",
            "ledger-worker",
            "v3.4.0",
            "8b91d2c",
            "2026-12-06T18:00:00Z",
            2880,
            "healthy",
            0.02,
            74,
            12,
            "8/8",
            "release-bot",
        ),
        (
            "dep-edg-718",
            "edge-proxy",
            "v5.1.0",
            "19d77a3",
            "2026-12-05T18:00:00Z",
            4320,
            "healthy",
            0.01,
            14,
            0,
            "24/24",
            "release-bot",
        ),
    ]
    conn.executemany(
        """
        INSERT INTO deployments (
            deploy_id, service_name, version, git_sha, deployed_at, minutes_ago,
            status, error_rate_pct, p99_latency_ms, consumer_lag, pods_ready, author
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        deployments,
    )

    incidents = [
        (
            "INC-2041",
            "checkout-api",
            "SEV-1",
            "open",
            "Elevated HTTP 502/503 responses on checkout-api after v2.19.4 rollout",
            "2026-12-08T18:05:00Z",
            "Error rate climbed to 3.45% and p99 latency reached 485ms within 42 minutes of deploying 9f3c21a.",
        ),
        (
            "INC-2042",
            "search-indexer",
            "SEV-2",
            "open",
            "Kafka consumer lag spike on catalog-events partition 4",
            "2026-12-08T17:20:00Z",
            "Consumer lag reached 18,420 messages with 6/8 pods ready during burst re-indexing.",
        ),
        (
            "INC-2038",
            "auth-service",
            "SEV-3",
            "resolved",
            "Transient token cache miss elevation during key rotation",
            "2026-12-06T08:12:00Z",
            "Resolved after cache warmer completed; zero user-facing impact.",
        ),
    ]
    conn.executemany(
        """
        INSERT INTO incidents (
            incident_id, service_name, severity, status, title, started_at, summary
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        incidents,
    )


def init_db(db_path: str | Path | None = None, force_reseed: bool = False) -> Path:
    """Initialize and seed SQLite telemetry DB, falling back to /tmp on OSError."""
    global _ACTIVE_DB_PATH
    target_path = resolve_db_path(db_path)

    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(target_path), check_same_thread=False)
    except (OSError, sqlite3.OperationalError):
        target_path = _serverless_tmp_db_path()
        target_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(target_path), check_same_thread=False)

    try:
        if force_reseed:
            conn.executescript(
                """
                DROP TABLE IF EXISTS incidents;
                DROP TABLE IF EXISTS deployments;
                DROP TABLE IF EXISTS slos;
                DROP TABLE IF EXISTS services;
                """
            )
        _create_schema(conn)
        _seed_data(conn)
        conn.commit()
    finally:
        conn.close()

    _ACTIVE_DB_PATH = target_path
    return target_path


def get_active_db_path() -> Path:
    """Return active SQLite path, initializing DB on demand."""
    if _ACTIVE_DB_PATH is None or not _ACTIVE_DB_PATH.exists():
        return init_db()
    return _ACTIVE_DB_PATH


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """Yield a sqlite3 connection configured with Row factory."""
    db_path = get_active_db_path()
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    """Convert sqlite3.Row to plain dictionary."""
    return {k: row[k] for k in row.keys()}
