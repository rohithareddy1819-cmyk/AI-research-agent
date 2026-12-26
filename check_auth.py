"""Verification suite for Google Sign-In auth gate & per-user data isolation.

Tests:
1. Signed-out visitor with missing secrets.toml sees clean setup login screen
   (cannot access any research page or database records).
2. Signed-out visitor with configured OAuth sees active 'Sign in with Google' button.
3. Strict per-user database isolation (User B cannot view, search, load, or delete
   User A's research runs or idea sessions).
4. Non-destructive SQLite schema migration preserves pre-auth `legacy_local` rows
   and allows claiming them safely into a Google account.
5. Signed-in UI shows user badge & Sign out button cleanly.
6. Production DB counts stay intact across schema migration.
"""

from __future__ import annotations

import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import auth
import database as db
from check_phase4 import _make_sample_record
from models import IdeaDiscoveryInput, IdeaDiscoveryOutput, StartupIdeaCandidate


def test_login_gate_when_signed_out() -> bool:
    print("--- 1. Login Gate Tests (Signed Out) ---")

    # 1a. Missing secrets.toml -> setup-required login screen, NO app pages rendered
    with (
        patch("auth.get_authenticated_user", return_value=None),
        patch("auth.is_google_auth_configured", return_value=False),
    ):
        at = AppTest.from_file("app.py", default_timeout=20).run()
        assert not at.exception, f"Login screen crashed: {at.exception}"
        assert len(at.sidebar.button) == 0, "Sidebar nav must NOT render when signed out!"
        assert any("Setup Required" in b.label for b in at.main.button)
    print("[PASS] 1a. Signed-out + unconfigured state shows clean setup guide (zero app pages leaked).")

    # 1b. Configured secrets.toml -> active 'Sign in with Google' button, NO app pages rendered
    with (
        patch("auth.get_authenticated_user", return_value=None),
        patch("auth.is_google_auth_configured", return_value=True),
    ):
        at = AppTest.from_file("app.py", default_timeout=20).run()
        assert not at.exception, f"Configured login screen crashed: {at.exception}"
        assert len(at.sidebar.button) == 0, "Sidebar nav must NOT render when signed out!"
        signin_btn = next(b for b in at.main.button if b.key == "btn_google_signin")
        assert signin_btn.label == "Sign in with Google"
        assert not signin_btn.disabled
    print("[PASS] 1b. Signed-out + configured state renders enabled 'Sign in with Google' button.")
    return True


def test_multi_user_isolation() -> bool:
    print("\n--- 2. Strict Per-User SQLite Isolation ---")
    with tempfile.TemporaryDirectory() as tmp_dir:
        temp_db = Path(tmp_dir) / "isolation.db"
        user_a = "google:111111"
        user_b = "google:222222"

        db.upsert_user(user_a, email="alice@example.com", name="Alice", db_path=temp_db)
        db.upsert_user(user_b, email="bob@example.com", name="Bob", db_path=temp_db)

        rec_a = _make_sample_record(idea="Alice secret SaaS idea", created_at="2026-12-26T09:00:00+00:00")
        run_a = db.save_research_run(rec_a, db_path=temp_db, user_id=user_a)

        idea_req = IdeaDiscoveryInput(industry_or_interest="Health coaching", num_ideas=3)
        idea_out = IdeaDiscoveryOutput(
            industry_summary="Private brainstorm.",
            ideas=[
                StartupIdeaCandidate(
                    title="CoachPulse",
                    one_liner="Client check-ins",
                    target_audience="Coaches",
                    problem_solved="Manual tracking",
                    suggested_monetization="$20/mo",
                    first_mvp_step="Interview 5 coaches",
                    difficulty="Low",
                    why_now="Growing remote coaching",
                )
            ],
        )
        sess_a = db.save_idea_session(idea_req, idea_out, db_path=temp_db, user_id=user_a)

        # User A sees own data
        assert db.count_records(db_path=temp_db, user_id=user_a) == {
            "research_runs": 1,
            "research_sources": 2,
            "idea_sessions": 1,
        }
        assert db.load_research_run(run_a, db_path=temp_db, user_id=user_a) is not None

        # User B sees ZERO of User A's data and CANNOT load or delete it!
        assert db.count_records(db_path=temp_db, user_id=user_b) == {
            "research_runs": 0,
            "research_sources": 0,
            "idea_sessions": 0,
        }
        assert db.search_research_runs(query="", db_path=temp_db, user_id=user_b) == []
        assert db.load_research_run(run_a, db_path=temp_db, user_id=user_b) is None
        assert db.get_source_urls_for_run(run_a, db_path=temp_db, user_id=user_b) == []
        assert db.delete_research_run(run_a, confirm=True, db_path=temp_db, user_id=user_b) is False
        assert db.list_idea_sessions(db_path=temp_db, user_id=user_b) == []
        assert db.load_idea_session(sess_a, db_path=temp_db, user_id=user_b) is None
        assert db.delete_idea_session(sess_a, confirm=True, db_path=temp_db, user_id=user_b) is False

        # Confirm User A's record stayed intact after Bob's denied attempts
        assert db.load_research_run(run_a, db_path=temp_db, user_id=user_a) is not None
        assert db.load_idea_session(sess_a, db_path=temp_db, user_id=user_a) is not None

    print("[PASS] User B cannot list, search, read, inspect URLs, or delete User A's data.")
    return True


def test_legacy_migration_and_claim() -> bool:
    print("\n--- 3. Pre-Auth Schema Migration & Claim Flow ---")
    with tempfile.TemporaryDirectory() as tmp_dir:
        old_db = Path(tmp_dir) / "old_schema.db"
        rec = _make_sample_record()
        with closing(sqlite3.connect(str(old_db))) as conn:
            with conn:
                conn.executescript(
                    """
                    CREATE TABLE research_runs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                    CREATE TABLE idea_discovery_sessions (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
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
                conn.execute(
                    """
                    INSERT INTO research_runs (
                        created_at, startup_idea, target_audience, target_region,
                        pricing_model, overall_score, verdict, source_count,
                        record_hash, record_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        rec.created_at,
                        rec.input_data.startup_idea,
                        rec.input_data.target_audience,
                        rec.input_data.target_region,
                        rec.input_data.pricing_model,
                        rec.ai_analysis.scorecard.overall_score,
                        rec.ai_analysis.scorecard.verdict,
                        len(rec.sources),
                        "old_hash_123",
                        rec.model_dump_json(),
                    ),
                )

        # Migrate safely
        db.init_db(old_db)
        assert db.count_legacy_records(db_path=old_db)["research_runs"] == 1

        # Claim into owner's Google account
        claimed = db.claim_legacy_records("google:owner_1", db_path=old_db)
        assert claimed["research_runs"] == 1
        assert db.count_legacy_records(db_path=old_db)["research_runs"] == 0
        assert db.count_records(db_path=old_db, user_id="google:owner_1")["research_runs"] == 1

    print("[PASS] Pre-auth database migrated with zero data loss and claimed safely.")
    return True


def test_signed_in_sidebar_user_card() -> bool:
    print("\n--- 4. Signed-In Profile Card & Sign Out Button ---")
    with tempfile.TemporaryDirectory() as tmp_dir:
        temp_db = Path(tmp_dir) / "signed_in.db"
        user = auth.AuthUser(
            user_id="google:999999",
            email="rohit@example.com",
            name="Rohit",
        )
        with (
            patch.object(db, "DB_PATH", temp_db),
            patch("auth.get_authenticated_user", return_value=user),
        ):
            at = AppTest.from_file("app.py", default_timeout=20).run()
            assert not at.exception, f"Signed-in UI crashed: {at.exception}"
            signout_btn = next(b for b in at.sidebar.button if b.key == "btn_google_signout")
            assert signout_btn.label == "Sign out"
            assert any("Rohit" in str(m.value) for m in at.sidebar.markdown)
    print("[PASS] Signed-in user profile card and Sign out button render cleanly.")
    return True


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Google Auth Check ===\n")
    before = db.count_records()

    t1 = test_login_gate_when_signed_out()
    t2 = test_multi_user_isolation()
    t3 = test_legacy_migration_and_claim()
    t4 = test_signed_in_sidebar_user_card()

    after = db.count_records()
    assert before == after, f"Production DB counts changed: {before} -> {after}"
    print(f"\n[PASS] Production DB migrated safely; all records intact (counts={after}).")

    print("\n=== Auth Summary ===")
    print(f"Login Gate (Signed Out)  : {'OK' if t1 else 'FAILED'}")
    print(f"Per-User Data Isolation  : {'OK' if t2 else 'FAILED'}")
    print(f"Legacy Migration & Claim : {'OK' if t3 else 'FAILED'}")
    print(f"Signed-In Sidebar UI     : {'OK' if t4 else 'FAILED'}")
    return 0 if all((t1, t2, t3, t4)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
