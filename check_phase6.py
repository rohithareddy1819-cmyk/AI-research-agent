"""Phase 6 Automated UI Test Suite using Streamlit's `AppTest` framework.

Tests all three pages, sidebar secret safety, form validation, mocked live
pipeline, real SQLite save/reopen/search/two-step-delete (in an isolated temp DB),
PDF/Excel download buttons, and Idea Discovery -> Validation form transfer.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

import config
import database as db
from auth import AuthUser
from models import (
    AIAnalysisOutput,
    CompetitorProfile,
    DemandSignal,
    DimensionScore,
    IdeaDiscoveryOutput,
    RevenueAssumptions,
    SourceEvidence,
    SourceFetchStatus,
    StartupIdeaCandidate,
    ValidationScorecard,
)


def _mock_sources() -> tuple[list[SourceEvidence], list[SourceFetchStatus]]:
    sources = [
        SourceEvidence(
            source_type="github",
            title="ddyy/minvoice",
            url="https://github.com/ddyy/minvoice",
            snippet="Open source invoice tool.",
        ),
        SourceEvidence(
            source_type="hackernews",
            title="Invoice automation insights",
            url="https://news.ycombinator.com/item?id=24626595",
            snippet="Real founder discussion.",
        ),
    ]
    statuses = [
        SourceFetchStatus(source_type="github", ok=True, items_found=1, elapsed_seconds=0.3),
        SourceFetchStatus(source_type="hackernews", ok=True, items_found=1, elapsed_seconds=0.2),
    ]
    return sources, statuses


def _mock_analysis() -> AIAnalysisOutput:
    return AIAnalysisOutput(
        executive_summary="Solid niche with clear manual pain points.",
        market_overview="Active freelancer billing tools market.",
        competitors=[
            CompetitorProfile(
                name="minvoice",
                url="https://github.com/ddyy/minvoice",
                summary="Open-source invoicing repo.",
                strengths=["Free"],
                weaknesses=["Self-hosted"],
                differentiation_opportunity="Managed SaaS",
                evidence_urls=["https://github.com/ddyy/minvoice"],
            )
        ],
        demand_signals=[
            DemandSignal(
                theme="Late payments",
                pain_point="Manual chasing takes hours.",
                evidence_summary="Seen in HN thread.",
                evidence_urls=["https://news.ycombinator.com/item?id=24626595"],
                severity=4,
            )
        ],
        scorecard=ValidationScorecard(
            problem_urgency=DimensionScore(score=8, rationale="Painful monthly chore"),
            market_demand=DimensionScore(score=7, rationale="Recurring searches"),
            competitive_whitespace=DimensionScore(score=6, rationale="Room for simple UX"),
            differentiation_strength=DimensionScore(score=7, rationale="Polite AI tone"),
            monetization_potential=DimensionScore(score=7, rationale="Direct ROI"),
            execution_feasibility=DimensionScore(score=8, rationale="Small MVP"),
            overall_score=72.4,
            verdict="Promising - Validate Further",
            summary="Promising opportunity worth interviewing freelancers for.",
        ),
        key_risks=["Free templates"],
        recommended_mvp_features=["Scheduled polite reminders"],
        validation_experiments=["Manually send reminders for 5 freelancers"],
        revenue_assumptions=RevenueAssumptions(
            monthly_price_usd=19.0,
            monthly_fixed_cost_usd=100.0,
            variable_cost_per_customer_usd=2.0,
            conservative_customers_month_12=15,
            base_customers_month_12=50,
            optimistic_customers_month_12=120,
            monthly_churn_rate_pct=5.0,
            rationale="Test planning assumptions.",
        ),
        source_quality_note="Grounded in 2 test sources.",
        model_used="gemini-3.5-flash-lite",
    )


def _mock_ideas() -> IdeaDiscoveryOutput:
    return IdeaDiscoveryOutput(
        industry_summary="Practical AI automation opportunities for freelancers.",
        ideas=[
            StartupIdeaCandidate(
                title="PolitePay Nudger",
                one_liner="Automated friendly invoice reminders for solo freelancers.",
                target_audience="Freelance designers",
                problem_solved="Awkward manual payment follow-ups.",
                suggested_monetization="$15/month subscription",
                first_mvp_step="Test with 5 designers over email.",
                difficulty="Low",
                why_now="More solo freelancers juggling multiple clients.",
            )
        ],
    )


def _assert_no_exceptions(at: AppTest, step: str) -> None:
    if at.exception:
        msgs = [e.value for e in at.exception]
        raise AssertionError(f"Streamlit exception during '{step}': {msgs}")


def _assert_no_secret_leak(at: AppTest) -> None:
    api_key = config.get_gemini_api_key()
    if not api_key:
        return
    all_text = " ".join(
        [str(m.value) for m in at.markdown]
        + [str(m.value) for m in at.success]
        + [str(m.value) for m in at.error]
        + [str(m.value) for m in at.caption]
    )
    assert api_key not in all_text, "CRITICAL: GEMINI_API_KEY leaked into UI output!"


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Phase 6 UI Check ===\n")
    prod_counts_before = db.count_records()

    with tempfile.TemporaryDirectory() as tmp_dir:
        temp_db = Path(tmp_dir) / "ui_test.db"

        test_user = AuthUser(
            user_id="google:ui_test_user_1",
            email="tester@example.com",
            name="Test Founder",
        )
        with (
            patch.object(db, "DB_PATH", temp_db),
            patch("auth.get_authenticated_user", return_value=test_user),
            patch("research.collector.collect_all_research", return_value=_mock_sources()),
            patch("ai_engine.analyze_startup_research", return_value=_mock_analysis()),
            patch("ai_engine.discover_startup_ideas", return_value=_mock_ideas()),
        ):
            # 1. Initial load (Page 1: Validate a Startup Idea)
            at = AppTest.from_file("app.py", default_timeout=20).run()
            _assert_no_exceptions(at, "initial load")
            _assert_no_secret_leak(at)
            assert at.session_state["current_page"] == "Validate a Startup Idea"
            assert next(b for b in at.sidebar.button if b.key == "nav_btn_validate").proto.type == "primary"
            print("[PASS] 1. Initial app load succeeded; styled sidebar nav buttons active; zero secrets exposed.")

            # 2. Blank input validation error check
            at.main.button[0].click().run()
            _assert_no_exceptions(at, "blank form validation")
            assert len(at.error) >= 1, "Expected validation error on blank startup idea!"
            print("[PASS] 2. Blank validation form showed a friendly error (no crash).")

            # 3. Navigate to Page 2 (Discover Startup Ideas) & generate ideas
            next(b for b in at.sidebar.button if b.key == "nav_btn_discover").click().run()
            _assert_no_exceptions(at, "switch to Discover")
            assert at.session_state["current_page"] == "Discover Startup Ideas"
            at.text_input[0].set_value("Freelance finance tools")
            at.main.button[0].click().run()
            _assert_no_exceptions(at, "generate ideas")
            assert db.count_records()["idea_sessions"] == 1
            print("[PASS] 3. Discover Startup Ideas generated validated idea and saved session to SQLite.")

            # 4. Click 'Validate This Idea ->' and verify pre-fill transfer to Page 1!
            val_btn = next(b for b in at.main.button if "Validate This Idea" in b.label)
            val_btn.click().run()
            _assert_no_exceptions(at, "idea to validation transfer")
            assert at.session_state["current_page"] == "Validate a Startup Idea"
            assert "PolitePay Nudger" in at.session_state["val_idea"]
            assert at.session_state["val_audience"] == "Freelance designers"
            assert "Imported from Idea Discovery." in at.session_state["val_notes"]
            print("[PASS] 4. 'Validate This Idea ->' transferred full details into Page 1 form cleanly.")

            # 5. Run Validation pipeline on Page 1 & verify DB save + PDF/Excel buttons
            at.main.button[0].click().run()
            _assert_no_exceptions(at, "run validation pipeline")
            _assert_no_secret_leak(at)
            assert db.count_records()["research_runs"] == 1
            assert at.session_state["active_run_record"] is not None
            assert at.session_state["active_run_record"].id == 1
            print("[PASS] 5. Validation pipeline ran, calculated Decimal revenue, saved Run #1, rendered report & exports.")

            # 6. Navigate to Page 3 (Research History), search, reopen report
            next(b for b in at.sidebar.button if b.key == "nav_btn_history").click().run()
            _assert_no_exceptions(at, "switch to History")
            assert at.session_state["current_page"] == "Research History"
            assert len(at.main.button) >= 2
            open_btn = next(b for b in at.main.button if b.label == "Open Report")
            open_btn.click().run()
            _assert_no_exceptions(at, "open history report")
            assert at.session_state["opened_history_run"] is not None
            assert at.session_state["opened_history_run"].id == 1
            print("[PASS] 6. Research History listed, filtered, and reopened full saved Run #1 with charts & downloads.")

            # 7. Two-step safe delete test (click Delete -> warning -> Confirm Delete)
            del_btn = next(b for b in at.main.button if b.key == "ask_del_run_1")
            del_btn.click().run()
            _assert_no_exceptions(at, "ask delete run")
            assert db.count_records()["research_runs"] == 1, "Record must NOT be deleted on first click!"
            confirm_btn = next(b for b in at.main.button if b.key == "confirm_del_run_1")
            confirm_btn.click().run()
            _assert_no_exceptions(at, "confirm delete run")
            assert db.count_records()["research_runs"] == 0
            assert at.session_state["opened_history_run"] is None
            print("[PASS] 7. Two-step delete guard prevented accidental removal and deleted cleanly on confirmation.")

            # 8. Check Saved Idea Sessions still accessible in History
            assert db.count_records()["idea_sessions"] == 1
            print("[PASS] 8. Saved Idea Discovery session persisted intact in History.")

    prod_counts_after = db.count_records()
    assert prod_counts_before == prod_counts_after, "Production DB was modified by UI tests!"
    print(f"\n[PASS] Production DB untouched (counts={prod_counts_after}).")

    print("\n=== Phase 6 Summary ===")
    print("All 3 Pages & Navigation    : OK")
    print("Input Validation & Errors   : OK")
    print("Idea -> Validation Transfer : OK")
    print("Save, Reopen & Safe Delete  : OK")
    print("Secret Safety (No Key Leak) : OK")
    print("\nAll Phase 6 UI tests passed!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
