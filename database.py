"""SQLite database layer with safe per-user isolation for Google Sign-In.

What is SQLite?
SQLite is a lightweight, serverless database stored as a single local file
(`data/research_history.db`). It is built straight into Python, needs no setup
or password, and safely keeps each user's research runs across restarts.

Safety & design guarantees:
- All SQL uses parameterized placeholders (`?`) to prevent SQL injection.
- Initializing/migrating the database NEVER overwrites or wipes existing data.
- Every signed-in Google user gets isolated records keyed by their immutable
  `user_id` (Google `sub` claim). User B can never read or delete User A's runs.
- Pre-auth local records are preserved safely under `'legacy_local'` so they
  can be claimed into your Google account with one click.
- Writes use transactions so partial/corrupted saves cannot happen.
- Deletions require `confirm=True` to prevent accidental data loss.
"""

from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from config import DB_PATH
from models import IdeaDiscoveryInput, IdeaDiscoveryOutput, ResearchRunRecord

LEGACY_USER_ID = "legacy_local"


def _resolve_db_path(db_path: Path | str | None = None) -> Path:
    """Resolve database file path and ensure its parent folder exists."""
    target = Path(db_path) if db_path is not None else DB_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def _connect(db_path: Path | str | None = None) -> sqlite3.Connection:
    """Open a configured SQLite connection with foreign keys and safe row access."""
    target = _resolve_db_path(db_path)
    conn = sqlite3.connect(str(target), timeout=15.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn
    except Exception:
        conn.close()
        raise


def _validate_positive_id(record_id: object, label: str = "record_id") -> int:
    """Validate that a database ID is a positive integer (rejecting booleans/strings)."""
    if isinstance(record_id, bool) or not isinstance(record_id, int) or record_id <= 0:
        raise ValueError(f"{label} must be a positive integer (got {record_id!r}).")
    return record_id


def _clean_user_id(user_id: str | None) -> str:
    """Normalize a user_id string for writes (defaults to legacy_local)."""
    cleaned = (user_id or "").strip()
    return cleaned or LEGACY_USER_ID


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, definition: str) -> None:
    """Safely add a column to an existing SQLite table without losing data."""
    rows = conn.execute(f"PRAGMA table_info({table});").fetchall()
    existing_cols = {str(r["name"]) for r in rows}
    if column not in existing_cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition};")


def _compute_record_hash(record: ResearchRunRecord, user_id: str) -> str:
    """Create a deterministic per-user hash to prevent accidental duplicate saves."""
    payload = "|".join(
        [
            user_id,
            record.created_at.strip(),
            record.input_data.startup_idea.strip().lower(),
            record.input_data.target_audience.strip().lower(),
            record.input_data.target_region.strip().lower(),
            record.input_data.pricing_model,
            f"{record.ai_analysis.scorecard.overall_score:.1f}",
            str(len(record.sources)),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def init_db(db_path: Path | str | None = None) -> Path:
    """Create/migrate tables and indexes if missing. Never overwrites existing records."""
    target = _resolve_db_path(db_path)
    with closing(_connect(target)) as conn:
        with conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    user_id TEXT PRIMARY KEY,
                    email TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL DEFAULT '',
                    picture TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    last_login_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS research_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'legacy_local',
                    created_at TEXT NOT NULL,
                    startup_idea TEXT NOT NULL,
                    target_audience TEXT NOT NULL,
                    target_region TEXT NOT NULL,
                    pricing_model TEXT NOT NULL,
                    overall_score REAL NOT NULL,
                    verdict TEXT NOT NULL,
                    source_count INTEGER NOT NULL,
                    record_hash TEXT NOT NULL UNIQUE,
                    record_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS research_sources (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL,
                    source_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    retrieved_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES research_runs(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS idea_discovery_sessions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL DEFAULT 'legacy_local',
                    created_at TEXT NOT NULL,
                    industry_or_interest TEXT NOT NULL,
                    target_audience TEXT NOT NULL,
                    skill_level TEXT NOT NULL,
                    budget_usd REAL NOT NULL,
                    idea_count INTEGER NOT NULL,
                    request_json TEXT NOT NULL,
                    output_json TEXT NOT NULL
                );
                """
            )

            # Non-destructive migration for pre-auth databases created before user_id existed.
            _ensure_column(conn, "research_runs", "user_id", "TEXT NOT NULL DEFAULT 'legacy_local'")
            _ensure_column(conn, "idea_discovery_sessions", "user_id", "TEXT NOT NULL DEFAULT 'legacy_local'")

            conn.executescript(
                """
                CREATE INDEX IF NOT EXISTS idx_research_runs_user_id
                    ON research_runs(user_id);
                CREATE INDEX IF NOT EXISTS idx_research_runs_created_at
                    ON research_runs(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_research_runs_idea
                    ON research_runs(startup_idea);
                CREATE INDEX IF NOT EXISTS idx_research_runs_verdict
                    ON research_runs(verdict);
                CREATE INDEX IF NOT EXISTS idx_research_runs_score
                    ON research_runs(overall_score DESC);
                CREATE INDEX IF NOT EXISTS idx_research_sources_run_id
                    ON research_sources(run_id);
                CREATE INDEX IF NOT EXISTS idx_research_sources_url
                    ON research_sources(url);
                CREATE INDEX IF NOT EXISTS idx_idea_sessions_user_id
                    ON idea_discovery_sessions(user_id);
                CREATE INDEX IF NOT EXISTS idx_idea_sessions_created_at
                    ON idea_discovery_sessions(created_at DESC);
                CREATE INDEX IF NOT EXISTS idx_idea_sessions_industry
                    ON idea_discovery_sessions(industry_or_interest);
                """
            )
    return target


def upsert_user(
    user_id: str,
    email: str = "",
    name: str = "",
    picture: str = "",
    db_path: Path | str | None = None,
) -> None:
    """Create or update a signed-in Google user profile row."""
    clean_uid = _clean_user_id(user_id)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO users (user_id, email, name, picture, created_at, last_login_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    email = excluded.email,
                    name = excluded.name,
                    picture = excluded.picture,
                    last_login_at = excluded.last_login_at
                """,
                (clean_uid, email.strip().lower(), name.strip(), picture.strip(), now, now),
            )


def count_legacy_records(db_path: Path | str | None = None) -> dict[str, int]:
    """Count pre-auth local records that have not yet been claimed by a Google user."""
    return count_records(db_path=db_path, user_id=LEGACY_USER_ID)


def claim_legacy_records(user_id: str, db_path: Path | str | None = None) -> dict[str, int]:
    """Transfer existing `legacy_local` records into a signed-in user's account."""
    clean_uid = _clean_user_id(user_id)
    if clean_uid == LEGACY_USER_ID:
        raise ValueError("Cannot claim legacy records into legacy_local.")

    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        with conn:
            c1 = conn.execute(
                "UPDATE research_runs SET user_id = ? WHERE user_id = ?",
                (clean_uid, LEGACY_USER_ID),
            )
            c2 = conn.execute(
                "UPDATE idea_discovery_sessions SET user_id = ? WHERE user_id = ?",
                (clean_uid, LEGACY_USER_ID),
            )
            return {"research_runs": c1.rowcount, "idea_sessions": c2.rowcount}


def save_research_run(
    record: ResearchRunRecord,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> int:
    """Save a complete ResearchRunRecord scoped to `user_id` inside a transaction."""
    if not isinstance(record, ResearchRunRecord):
        raise TypeError("record must be a validated ResearchRunRecord instance.")

    owner = _clean_user_id(user_id)
    init_db(db_path)
    record_hash = _compute_record_hash(record, owner)
    serialized = record.model_dump_json()

    with closing(_connect(db_path)) as conn:
        with conn:
            existing = conn.execute(
                "SELECT id FROM research_runs WHERE record_hash = ? AND user_id = ?",
                (record_hash, owner),
            ).fetchone()
            if existing is not None:
                existing_id = int(existing["id"])
                record.id = existing_id
                return existing_id

            cursor = conn.execute(
                """
                INSERT INTO research_runs (
                    user_id,
                    created_at,
                    startup_idea,
                    target_audience,
                    target_region,
                    pricing_model,
                    overall_score,
                    verdict,
                    source_count,
                    record_hash,
                    record_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    record.created_at,
                    record.input_data.startup_idea,
                    record.input_data.target_audience,
                    record.input_data.target_region,
                    record.input_data.pricing_model,
                    record.ai_analysis.scorecard.overall_score,
                    record.ai_analysis.scorecard.verdict,
                    len(record.sources),
                    record_hash,
                    serialized,
                ),
            )
            run_id = int(cursor.lastrowid)

            source_rows = [
                (run_id, src.source_type, src.title, src.url, src.retrieved_at)
                for src in record.sources
            ]
            if source_rows:
                conn.executemany(
                    """
                    INSERT INTO research_sources (run_id, source_type, title, url, retrieved_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    source_rows,
                )

            record.id = run_id
            conn.execute(
                "UPDATE research_runs SET record_json = ? WHERE id = ?",
                (record.model_dump_json(), run_id),
            )
            return run_id


def load_research_run(
    run_id: int,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> ResearchRunRecord | None:
    """Load one ResearchRunRecord by ID (enforcing owner when `user_id` is given)."""
    clean_id = _validate_positive_id(run_id, "run_id")
    init_db(db_path)

    with closing(_connect(db_path)) as conn:
        if user_id is not None:
            row = conn.execute(
                "SELECT id, record_json FROM research_runs WHERE id = ? AND user_id = ?",
                (clean_id, _clean_user_id(user_id)),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT id, record_json FROM research_runs WHERE id = ?",
                (clean_id,),
            ).fetchone()
        if row is None:
            return None

        record = ResearchRunRecord.model_validate_json(row["record_json"])
        record.id = int(row["id"])
        return record


def get_source_urls_for_run(
    run_id: int,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> list[dict[str, str]]:
    """Return indexed source URL rows saved for a specific research run."""
    clean_id = _validate_positive_id(run_id, "run_id")
    init_db(db_path)

    with closing(_connect(db_path)) as conn:
        if user_id is not None:
            rows = conn.execute(
                """
                SELECT rs.source_type, rs.title, rs.url, rs.retrieved_at
                FROM research_sources rs
                JOIN research_runs rr ON rr.id = rs.run_id
                WHERE rs.run_id = ? AND rr.user_id = ?
                ORDER BY rs.id ASC
                """,
                (clean_id, _clean_user_id(user_id)),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT source_type, title, url, retrieved_at
                FROM research_sources
                WHERE run_id = ?
                ORDER BY id ASC
                """,
                (clean_id,),
            ).fetchall()
        return [dict(r) for r in rows]


def list_research_runs(
    limit: int = 50,
    offset: int = 0,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> list[dict[str, object]]:
    """List saved research run summaries (newest first), optionally scoped to `user_id`."""
    safe_limit = max(1, min(200, int(limit)))
    safe_offset = max(0, int(offset))
    init_db(db_path)

    with closing(_connect(db_path)) as conn:
        if user_id is not None:
            rows = conn.execute(
                """
                SELECT id, created_at, startup_idea, target_audience, target_region,
                       pricing_model, overall_score, verdict, source_count
                FROM research_runs
                WHERE user_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (_clean_user_id(user_id), safe_limit, safe_offset),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, created_at, startup_idea, target_audience, target_region,
                       pricing_model, overall_score, verdict, source_count
                FROM research_runs
                ORDER BY created_at DESC, id DESC
                LIMIT ? OFFSET ?
                """,
                (safe_limit, safe_offset),
            ).fetchall()
        return [dict(r) for r in rows]


def search_research_runs(
    query: str = "",
    verdict: str | None = None,
    min_score: float | None = None,
    limit: int = 50,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> list[dict[str, object]]:
    """Search saved research runs safely using parameterized filters."""
    safe_limit = max(1, min(200, int(limit)))
    init_db(db_path)

    clauses: list[str] = []
    params: list[object] = []

    if user_id is not None:
        clauses.append("user_id = ?")
        params.append(_clean_user_id(user_id))

    cleaned_query = (query or "").strip()
    if cleaned_query:
        pattern = f"%{cleaned_query}%"
        clauses.append("(startup_idea LIKE ? OR target_audience LIKE ? OR target_region LIKE ?)")
        params.extend([pattern, pattern, pattern])

    if verdict and verdict.strip():
        clauses.append("verdict = ?")
        params.append(verdict.strip())

    if min_score is not None:
        clauses.append("overall_score >= ?")
        params.append(float(min_score))

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"""
        SELECT id, created_at, startup_idea, target_audience, target_region,
               pricing_model, overall_score, verdict, source_count
        FROM research_runs
        {where_sql}
        ORDER BY created_at DESC, id DESC
        LIMIT ?
    """
    params.append(safe_limit)

    with closing(_connect(db_path)) as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def delete_research_run(
    run_id: int,
    confirm: bool = False,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> bool:
    """Delete a saved research run and its child source rows (owner-checked if given)."""
    if not confirm:
        raise ValueError("Refusing to delete without explicit confirm=True.")
    clean_id = _validate_positive_id(run_id, "run_id")
    init_db(db_path)

    with closing(_connect(db_path)) as conn:
        with conn:
            if user_id is not None:
                cursor = conn.execute(
                    "DELETE FROM research_runs WHERE id = ? AND user_id = ?",
                    (clean_id, _clean_user_id(user_id)),
                )
            else:
                cursor = conn.execute(
                    "DELETE FROM research_runs WHERE id = ?",
                    (clean_id,),
                )
            return cursor.rowcount > 0


def save_idea_session(
    request: IdeaDiscoveryInput,
    output: IdeaDiscoveryOutput,
    created_at: str | None = None,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> int:
    """Save an Idea Discovery session scoped to `user_id`."""
    if not isinstance(request, IdeaDiscoveryInput) or not isinstance(output, IdeaDiscoveryOutput):
        raise TypeError("Expected IdeaDiscoveryInput and IdeaDiscoveryOutput instances.")

    owner = _clean_user_id(user_id)
    init_db(db_path)
    ts = created_at or datetime.now(timezone.utc).isoformat(timespec="seconds")

    with closing(_connect(db_path)) as conn:
        with conn:
            cursor = conn.execute(
                """
                INSERT INTO idea_discovery_sessions (
                    user_id,
                    created_at,
                    industry_or_interest,
                    target_audience,
                    skill_level,
                    budget_usd,
                    idea_count,
                    request_json,
                    output_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner,
                    ts,
                    request.industry_or_interest,
                    request.target_audience,
                    request.skill_level,
                    float(request.budget_usd),
                    len(output.ideas),
                    request.model_dump_json(),
                    output.model_dump_json(),
                ),
            )
            return int(cursor.lastrowid)


def list_idea_sessions(
    limit: int = 50,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> list[dict[str, object]]:
    """List saved Idea Discovery sessions (newest first), optionally scoped to `user_id`."""
    safe_limit = max(1, min(200, int(limit)))
    init_db(db_path)

    with closing(_connect(db_path)) as conn:
        if user_id is not None:
            rows = conn.execute(
                """
                SELECT id, created_at, industry_or_interest, target_audience,
                       skill_level, budget_usd, idea_count
                FROM idea_discovery_sessions
                WHERE user_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (_clean_user_id(user_id), safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, created_at, industry_or_interest, target_audience,
                       skill_level, budget_usd, idea_count
                FROM idea_discovery_sessions
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
        return [dict(r) for r in rows]


def load_idea_session(
    session_id: int,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> dict[str, object] | None:
    """Load one Idea Discovery session by ID (owner-checked if `user_id` is given)."""
    clean_id = _validate_positive_id(session_id, "session_id")
    init_db(db_path)

    with closing(_connect(db_path)) as conn:
        if user_id is not None:
            row = conn.execute(
                """
                SELECT id, created_at, request_json, output_json
                FROM idea_discovery_sessions
                WHERE id = ? AND user_id = ?
                """,
                (clean_id, _clean_user_id(user_id)),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT id, created_at, request_json, output_json
                FROM idea_discovery_sessions
                WHERE id = ?
                """,
                (clean_id,),
            ).fetchone()
        if row is None:
            return None

        return {
            "id": int(row["id"]),
            "created_at": str(row["created_at"]),
            "request": IdeaDiscoveryInput.model_validate_json(row["request_json"]),
            "output": IdeaDiscoveryOutput.model_validate_json(row["output_json"]),
        }


def delete_idea_session(
    session_id: int,
    confirm: bool = False,
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> bool:
    """Delete a saved Idea Discovery session (requires confirm=True, owner-checked if given)."""
    if not confirm:
        raise ValueError("Refusing to delete without explicit confirm=True.")
    clean_id = _validate_positive_id(session_id, "session_id")
    init_db(db_path)

    with closing(_connect(db_path)) as conn:
        with conn:
            if user_id is not None:
                cursor = conn.execute(
                    "DELETE FROM idea_discovery_sessions WHERE id = ? AND user_id = ?",
                    (clean_id, _clean_user_id(user_id)),
                )
            else:
                cursor = conn.execute(
                    "DELETE FROM idea_discovery_sessions WHERE id = ?",
                    (clean_id,),
                )
            return cursor.rowcount > 0


def count_records(
    db_path: Path | str | None = None,
    user_id: str | None = None,
) -> dict[str, int]:
    """Return row counts for research runs, source URLs, and idea sessions."""
    init_db(db_path)
    with closing(_connect(db_path)) as conn:
        if user_id is not None:
            owner = _clean_user_id(user_id)
            runs = int(
                conn.execute("SELECT COUNT(*) FROM research_runs WHERE user_id = ?", (owner,)).fetchone()[0]
            )
            sources = int(
                conn.execute(
                    """
                    SELECT COUNT(*) FROM research_sources rs
                    JOIN research_runs rr ON rr.id = rs.run_id
                    WHERE rr.user_id = ?
                    """,
                    (owner,),
                ).fetchone()[0]
            )
            ideas = int(
                conn.execute("SELECT COUNT(*) FROM idea_discovery_sessions WHERE user_id = ?", (owner,)).fetchone()[0]
            )
        else:
            runs = int(conn.execute("SELECT COUNT(*) FROM research_runs").fetchone()[0])
            sources = int(conn.execute("SELECT COUNT(*) FROM research_sources").fetchone()[0])
            ideas = int(conn.execute("SELECT COUNT(*) FROM idea_discovery_sessions").fetchone()[0])
        return {"research_runs": runs, "research_sources": sources, "idea_sessions": ideas}
