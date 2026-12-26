"""Phase 4 Verification Script: SQLite Research History Database.

Uses an isolated temporary database directory (`tempfile.TemporaryDirectory`) so
your real `data/research_history.db` is NEVER polluted by test records.
Also initializes the real DB path schema check without inserting fake data.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import database as db
from config import DB_PATH
from models import (
    AIAnalysisOutput,
    CompetitorProfile,
    DemandSignal,
    DimensionScore,
    IdeaDiscoveryInput,
    IdeaDiscoveryOutput,
    ResearchInput,
    ResearchRunRecord,
    RevenueAssumptions,
    SourceEvidence,
    SourceFetchStatus,
    StartupIdeaCandidate,
    ValidationScorecard,
)
from revenue import calculate_revenue_estimate


def _make_sample_record(
    idea: str = "AI invoice reminder assistant for freelancers",
    audience: str = "Freelance designers",
    region: str = "Global",
    created_at: str = "2026-12-23T10:00:00+00:00",
    score: float = 68.5,
) -> ResearchRunRecord:
    assumptions = RevenueAssumptions(
        monthly_price_usd=19.0,
        monthly_fixed_cost_usd=120.0,
        variable_cost_per_customer_usd=2.5,
        conservative_customers_month_12=15,
        base_customers_month_12=60,
        optimistic_customers_month_12=150,
        monthly_churn_rate_pct=5.0,
        rationale="Sample test assumptions.",
    )
    analysis = AIAnalysisOutput(
        executive_summary="Solid niche pain point with existing alternatives.",
        market_overview="Active freelancer tooling market.",
        competitors=[
            CompetitorProfile(
                name="minvoice",
                url="https://github.com/ddyy/minvoice",
                summary="Open-source invoice tool.",
                strengths=["Free"],
                weaknesses=["Self-hosted"],
                evidence_urls=["https://github.com/ddyy/minvoice"],
            )
        ],
        demand_signals=[
            DemandSignal(
                theme="Late payments",
                pain_point="Manual chasing takes time.",
                evidence_summary="Observed in HN discussions.",
                evidence_urls=["https://news.ycombinator.com/item?id=24626595"],
                severity=4,
            )
        ],
        scorecard=ValidationScorecard(
            problem_urgency=DimensionScore(score=7, rationale="Frequent problem"),
            market_demand=DimensionScore(score=7, rationale="Recurring discussions"),
            competitive_whitespace=DimensionScore(score=6, rationale="Room for simple UX"),
            differentiation_strength=DimensionScore(score=7, rationale="Polite AI tone"),
            monetization_potential=DimensionScore(score=7, rationale="Clear ROI"),
            execution_feasibility=DimensionScore(score=8, rationale="Beginner friendly"),
            overall_score=score,
            verdict="Promising - Validate Further",
            summary="Worth validating with 10 freelancer interviews.",
        ),
        key_risks=["Crowded space"],
        recommended_mvp_features=["Automated email sequence"],
        validation_experiments=["Interview 10 freelancers"],
        revenue_assumptions=assumptions,
        source_quality_note="Grounded in 2 test sources.",
        model_used="gemini-3.5-flash-lite",
    )
    return ResearchRunRecord(
        created_at=created_at,
        input_data=ResearchInput(
            startup_idea=idea,
            target_audience=audience,
            target_region=region,
            pricing_model="subscription",
            estimated_monthly_price_usd=19.0,
            budget_usd=500.0,
        ),
        sources=[
            SourceEvidence(
                source_type="github",
                title="ddyy/minvoice",
                url="https://github.com/ddyy/minvoice",
                snippet="Open source invoice tool.",
                retrieved_at="2026-12-23T09:59:00+00:00",
            ),
            SourceEvidence(
                source_type="hackernews",
                title="Invoice automation insights",
                url="https://news.ycombinator.com/item?id=24626595",
                snippet="HN discussion snippet.",
                retrieved_at="2026-12-23T09:59:01+00:00",
            ),
        ],
        source_statuses=[
            SourceFetchStatus(source_type="github", ok=True, items_found=1, elapsed_seconds=0.5),
            SourceFetchStatus(source_type="hackernews", ok=True, items_found=1, elapsed_seconds=0.4),
        ],
        ai_analysis=analysis,
        revenue_estimate=calculate_revenue_estimate(assumptions),
    )


def run_isolated_tests() -> bool:
    with tempfile.TemporaryDirectory() as tmp_dir:
        test_db = Path(tmp_dir) / "test_research_history.db"

        # 1. Database creation & non-destructive re-init
        created_path = db.init_db(test_db)
        assert created_path.exists(), "Test DB file was not created."
        print(f"[PASS] 1. Database created cleanly at isolated temp path.")

        # 2. Save & load complete ResearchRunRecord (exact round-trip equality!)
        rec1 = _make_sample_record()
        run_id_1 = db.save_research_run(rec1, db_path=test_db)
        loaded_1 = db.load_research_run(run_id_1, db_path=test_db)
        assert loaded_1 is not None, "Saved record could not be reloaded."
        assert loaded_1.model_dump() == rec1.model_dump(), "Reloaded record did not match original!"
        print(f"[PASS] 2. Complete ResearchRunRecord saved (id={run_id_1}) and reloaded with zero nested data loss.")

        # 3. Source URLs & timestamps preserved in child table
        urls = db.get_source_urls_for_run(run_id_1, db_path=test_db)
        assert len(urls) == 2 and urls[0]["url"] == "https://github.com/ddyy/minvoice"
        assert urls[0]["retrieved_at"] == "2026-12-23T09:59:00+00:00"
        print("[PASS] 3. Source URLs and retrieval timestamps preserved in indexed child table.")

        # 4. Duplicate save prevention
        dup_id = db.save_research_run(rec1, db_path=test_db)
        assert dup_id == run_id_1, "Duplicate save inserted a second row!"
        assert db.count_records(db_path=test_db)["research_runs"] == 1
        print("[PASS] 4. Exact duplicate save safely returned existing ID (no duplicate row).")

        # 5. Re-init does not overwrite existing data
        db.init_db(test_db)
        assert db.count_records(db_path=test_db)["research_runs"] == 1
        print("[PASS] 5. Re-initializing database did not overwrite existing records.")

        # 6. Save second record + listing + search (including SQL injection safety!)
        rec2 = _make_sample_record(
            idea="Micro-SaaS meal planner for busy parents",
            audience="Working parents",
            region="India",
            created_at="2026-12-23T10:15:00+00:00",
            score=78.0,
        )
        run_id_2 = db.save_research_run(rec2, db_path=test_db)
        listed = db.list_research_runs(db_path=test_db)
        assert len(listed) == 2 and listed[0]["id"] == run_id_2, "Newest-first listing failed."

        found_meal = db.search_research_runs(query="meal planner", db_path=test_db)
        assert len(found_meal) == 1 and found_meal[0]["id"] == run_id_2

        found_score = db.search_research_runs(min_score=75.0, db_path=test_db)
        assert len(found_score) == 1 and found_score[0]["id"] == run_id_2

        # SQL injection attempt must be harmless
        injected = db.search_research_runs(query="' OR 1=1 --", db_path=test_db)
        assert len(injected) == 0, "Parameterized query failed to neutralize SQL injection!"
        print("[PASS] 6. Listing, keyword/score search, and SQL-injection safety passed.")

        # 7. Missing ID & invalid ID handling
        assert db.load_research_run(99999, db_path=test_db) is None
        bad_id_rejected = False
        try:
            db.load_research_run(-1, db_path=test_db)
        except ValueError:
            bad_id_rejected = True
        assert bad_id_rejected
        print("[PASS] 7. Missing IDs return None and invalid IDs raise ValueError.")

        # 8. Accidental delete protection & cascading delete
        blocked_delete = False
        try:
            db.delete_research_run(run_id_1, db_path=test_db)  # confirm=False by default!
        except ValueError:
            blocked_delete = True
        assert blocked_delete
        assert db.delete_research_run(run_id_1, confirm=True, db_path=test_db) is True
        assert db.load_research_run(run_id_1, db_path=test_db) is None
        assert len(db.get_source_urls_for_run(run_id_1, db_path=test_db)) == 0  # ON DELETE CASCADE
        assert db.delete_research_run(99999, confirm=True, db_path=test_db) is False
        print("[PASS] 8. Safe delete guard (confirm=True) and cascading source cleanup passed.")

        # 9. Idea Discovery sessions CRUD
        idea_req = IdeaDiscoveryInput(
            industry_or_interest="Personal finance",
            target_audience="Students",
            skill_level="beginner",
            budget_usd=200.0,
            num_ideas=3,
        )
        idea_out = IdeaDiscoveryOutput(
            industry_summary="Brainstorm summary.",
            ideas=[
                StartupIdeaCandidate(
                    title="BudgetBuddy Lite",
                    one_liner="Simple weekly spending alerts via email.",
                    target_audience="Students",
                    problem_solved="Overspending before month end.",
                    suggested_monetization="$5/month",
                    first_mvp_step="Share a Google Sheet template with 10 students.",
                    difficulty="Low",
                    why_now="Rising living costs.",
                )
            ],
        )
        sid = db.save_idea_session(idea_req, idea_out, db_path=test_db)
        sessions = db.list_idea_sessions(db_path=test_db)
        assert len(sessions) == 1 and sessions[0]["id"] == sid
        loaded_sess = db.load_idea_session(sid, db_path=test_db)
        assert loaded_sess is not None
        assert loaded_sess["output"].model_dump() == idea_out.model_dump()
        assert db.load_idea_session(99999, db_path=test_db) is None
        assert db.delete_idea_session(sid, confirm=True, db_path=test_db) is True
        print("[PASS] 9. Idea Discovery session save, list, load, missing-ID, and delete passed.")

        # 10. Persistence across fresh connections verified (each call opens & closes fresh conn)
        counts = db.count_records(db_path=test_db)
        assert counts == {"research_runs": 1, "research_sources": 2, "idea_sessions": 0}
        print("[PASS] 10. Persistence across fresh SQLite connections verified.")

    # Verify default production DB path resolves cleanly (creates empty schema only, no test rows).
    prod_path = db.init_db()
    assert prod_path == DB_PATH
    prod_counts = db.count_records()
    print(f"\n[PASS] Production DB initialized cleanly at {prod_path} (counts={prod_counts}, zero test pollution).")
    return True


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Phase 4 Check ===\n")
    try:
        ok = run_isolated_tests()
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Phase 4 test error: {exc}")
        return 1

    print("\n=== Phase 4 Summary ===")
    print(f"SQLite Database Layer : {'OK' if ok else 'FAILED'}")
    print("\nAll Phase 4 tests passed! Ready for Phase 5 (PDF & Excel Reports).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
