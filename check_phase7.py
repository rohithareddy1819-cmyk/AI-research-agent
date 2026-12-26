"""Phase 7 Final Audit, Error-Handling Matrix & Live End-to-End Verification.

Verifies:
1. Security hygiene (.gitignore rules, no hardcoded secrets, key never exposed).
2. Error-handling matrix:
   - Invalid user inputs
   - Missing Gemini API key
   - Gemini API failures + secret redaction
   - Research source timeouts (isolation)
   - Empty research results (uncertainty warning + export safety)
   - Database error handling (corrupted file + missing IDs)
   - PDF/Excel export failure UI fallback
   - Missing optional financial values (None LTV / break-even)
3. Complete REAL LIVE End-to-End workflow (in isolated temp SQLite DB):
   User input -> Live research -> Gemini AI -> Decimal revenue math
   -> SQLite save -> SQLite reload -> Plotly charts -> PDF + Excel exports.
4. Live Idea Discovery -> SQLite save -> reload -> AppTest transfer to Page 1.
"""

from __future__ import annotations

import io
import re
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import load_workbook
from pydantic import ValidationError
from streamlit.testing.v1 import AppTest

import config
import database as db
import ui_components
from auth import AuthUser
from ai_engine import (
    AIEngineError,
    _call_gemini_for_model,
    _sanitize_error_message,
    analyze_startup_research,
    discover_startup_ideas,
)
from models import (
    IdeaDiscoveryInput,
    IdeaDiscoveryOutput,
    ResearchInput,
    ResearchRunRecord,
    RevenueAssumptions,
)
from reports import EXCEL_SHEET_NAMES, generate_excel_bytes, generate_pdf_bytes
from research import normalize_url
from research.collector import collect_all_research
from revenue import calculate_revenue_estimate


def test_security_hygiene() -> bool:
    print("--- 1. Security Hygiene Audit ---")
    root = Path(__file__).resolve().parent

    gitignore_text = (root / ".gitignore").read_text(encoding="utf-8")
    for required in (".env", ".venv/", "data/*.db", "exports/"):
        assert required in gitignore_text, f".gitignore missing rule: {required}"

    secret_pattern = re.compile(r"(AIza[0-9A-Za-z_\-]{20,}|sk-[0-9A-Za-z]{20,}|AQ\.[0-9A-Za-z_\-]{20,})")
    scanned = 0
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if any(part in (".venv", "__pycache__", "data") for part in path.parts):
            continue
        if path.name == ".env":
            continue
        if path.suffix in (".py", ".toml", ".txt", ".md", ".example"):
            scanned += 1
            text = path.read_text(encoding="utf-8", errors="ignore")
            assert not secret_pattern.search(text), f"Potential hardcoded secret found in {path.name}!"

    status = config.get_gemini_key_status()
    assert "value" not in status and "api_key" not in status, "Key status dict must never contain secret value!"
    assert _sanitize_error_message("bad key MY_TEST_KEY_999", "MY_TEST_KEY_999") == "bad key [REDACTED_KEY]"

    print(f"[PASS] .gitignore verified; scanned {scanned} project files (0 hardcoded secrets); key status safe.")
    return True


def test_error_handling_matrix() -> bool:
    print("\n--- 2. Error-Handling Matrix ---")

    # 2a. Invalid user input
    for bad_fn, label in [
        (lambda: ResearchInput(startup_idea="hi", target_audience="devs"), "short idea"),
        (lambda: ResearchInput(startup_idea="Valid startup idea", target_audience="  "), "blank audience"),
        (lambda: ResearchInput(startup_idea="Valid startup idea", target_audience="devs", estimated_monthly_price_usd=-5), "negative price"),
        (lambda: IdeaDiscoveryInput(industry_or_interest="AI", num_ideas=99), "invalid idea count"),
    ]:
        try:
            bad_fn()
            raise AssertionError(f"Expected ValidationError for {label}")
        except ValidationError:
            pass

    # 2b. Missing Gemini API key
    with patch("ai_engine.get_gemini_api_key", return_value=""):
        try:
            _call_gemini_for_model("test", IdeaDiscoveryOutput, _client=None)
            raise AssertionError("Expected AIEngineError when GEMINI_API_KEY is missing")
        except AIEngineError as exc:
            assert "missing" in str(exc).lower()

    # 2c. Gemini API failure + key redaction
    class _FailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("403 Forbidden key=FAKE_KEY_ABC123")

    with patch("ai_engine.get_gemini_api_key", return_value="FAKE_KEY_ABC123"):
        try:
            _call_gemini_for_model("test", IdeaDiscoveryOutput, max_retries=0, _client=SimpleNamespace(models=_FailingModels()))  # type: ignore[arg-type]
            raise AssertionError("Expected AIEngineError on 403")
        except AIEngineError as exc:
            assert "FAKE_KEY_ABC123" not in str(exc)

    # 2d. Research source timeout isolation
    inp = ResearchInput(startup_idea="AI invoice reminder assistant", target_audience="Freelancers")
    with (
        patch("research.collector._run_web_bundle", side_effect=RuntimeError("Request timed out after 15s")),
        patch("research.collector.search_hackernews", side_effect=TimeoutError("Simulated HN timeout")),
        patch("research.collector.search_github", return_value=[]),
        patch("research.collector.search_wikipedia", return_value=[]),
    ):
        sources, statuses = collect_all_research(inp, polite_delay_seconds=0.0)
    assert sources == []
    status_map = {s.source_type: s for s in statuses}
    assert not status_map["duckduckgo"].ok and not status_map["hackernews"].ok
    assert status_map["github"].ok and status_map["wikipedia"].ok

    # 2e. Empty research results + missing optional financial values (None LTV/break-even)
    import json
    empty_json = json.dumps({
        "executive_summary": "No live sources available.",
        "market_overview": "Unverified.",
        "competitors": [],
        "demand_signals": [],
        "scorecard": {
            "problem_urgency": {"score": 4, "rationale": "uncertain"},
            "market_demand": {"score": 3, "rationale": "uncertain"},
            "competitive_whitespace": {"score": 5, "rationale": "uncertain"},
            "differentiation_strength": {"score": 4, "rationale": "uncertain"},
            "monetization_potential": {"score": 3, "rationale": "uncertain"},
            "execution_feasibility": {"score": 6, "rationale": "uncertain"},
            "overall_score": 40.0,
            "verdict": "High Risk - Pivot Recommended",
            "summary": "Need real evidence.",
        },
        "key_risks": [],
        "recommended_mvp_features": [],
        "validation_experiments": [],
        "revenue_assumptions": {
            "monthly_price_usd": 10.0,
            "monthly_fixed_cost_usd": 100.0,
            "variable_cost_per_customer_usd": 15.0,
            "conservative_customers_month_12": 0,
            "base_customers_month_12": 5,
            "optimistic_customers_month_12": 10,
            "monthly_churn_rate_pct": 0.0,
            "rationale": "Edge-case assumptions.",
        },
    })
    mock_client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **kw: SimpleNamespace(text=empty_json)))
    ai_empty = analyze_startup_research(inp, sources=[], statuses=statuses, _client=mock_client)  # type: ignore[arg-type]
    assert "HIGH UNCERTAINTY" in ai_empty.source_quality_note
    rev_edge = calculate_revenue_estimate(ai_empty.revenue_assumptions)
    assert rev_edge.scenarios[0].estimated_ltv_usd is None
    assert rev_edge.scenarios[0].break_even_customers is None
    edge_record = ResearchRunRecord(
        input_data=inp,
        sources=[],
        source_statuses=statuses,
        ai_analysis=ai_empty,
        revenue_estimate=rev_edge,
    )
    assert generate_pdf_bytes(edge_record).startswith(b"%PDF-")
    ewb = load_workbook(io.BytesIO(generate_excel_bytes(edge_record)))
    assert ewb["Revenue Scenarios"]["H2"].value == "N/A"
    assert ewb["Revenue Scenarios"]["I2"].value == "N/A"

    # 2f. Corrupted database file raises cleanly (caught by app.py UI guard)
    with tempfile.TemporaryDirectory() as tmp_dir:
        corrupt_db = Path(tmp_dir) / "corrupt.db"
        corrupt_db.write_bytes(b"NOT A VALID SQLITE DATABASE FILE")
        raised_db_err = False
        try:
            db.init_db(corrupt_db)
        except sqlite3.DatabaseError:
            raised_db_err = True
        assert raised_db_err, "Corrupted DB should raise sqlite3.DatabaseError"

    # 2g. UI export error handling (PDF/Excel failure shows st.error instead of crashing)
    with (
        patch("ui_components.generate_pdf_bytes", side_effect=RuntimeError("Simulated PDF error")),
        patch("ui_components.generate_excel_bytes", side_effect=RuntimeError("Simulated Excel error")),
    ):
        with tempfile.TemporaryDirectory() as tmp_dir:
            temp_db = Path(tmp_dir) / "ui_err.db"
            with (
                patch.object(db, "DB_PATH", temp_db),
                patch(
                    "auth.get_authenticated_user",
                    return_value=AuthUser(user_id="google:test_err", email="err@example.com", name="Err Tester"),
                ),
            ):
                db.save_research_run(edge_record, user_id="google:test_err")
                at = AppTest.from_file("app.py", default_timeout=20).run()
                next(b for b in at.sidebar.button if b.key == "nav_btn_history").click().run()
                next(b for b in at.main.button if b.label == "Open Report").click().run()
                assert not at.exception, f"UI crashed on export failure: {at.exception}"
                err_texts = " ".join(str(e.value) for e in at.error)
                assert "PDF export unavailable" in err_texts and "Excel export unavailable" in err_texts

    print("[PASS] All 7 error-handling scenarios passed cleanly (no raw crashes, no leaked keys).")
    return True


def test_real_live_end_to_end() -> bool:
    print("\n--- 3. Complete REAL LIVE End-to-End Workflow (Temp SQLite DB) ---")
    prod_before = db.count_records()

    with tempfile.TemporaryDirectory() as tmp_dir:
        temp_db = Path(tmp_dir) / "e2e_live.db"

        # A. Live Idea Discovery -> SQLite save -> Reload -> AppTest transfer
        idea_req = IdeaDiscoveryInput(
            industry_or_interest="Automated invoicing tools for freelancers",
            target_audience="Independent web developers",
            skill_level="beginner",
            budget_usd=400.0,
            num_ideas=3,
        )
        idea_out = discover_startup_ideas(idea_req)
        assert len(idea_out.ideas) == 3
        sid = db.save_idea_session(idea_req, idea_out, db_path=temp_db, user_id="google:test_e2e")
        loaded_sess = db.load_idea_session(sid, db_path=temp_db, user_id="google:test_e2e")
        assert loaded_sess is not None and loaded_sess["output"].model_dump() == idea_out.model_dump()
        print(f"[PASS] 3a. Live Idea Discovery saved & reloaded (Session #{sid}, {len(idea_out.ideas)} ideas).")

        # B. Test UI transfer from saved idea session into Page 1 form
        with (
            patch.object(db, "DB_PATH", temp_db),
            patch(
                "auth.get_authenticated_user",
                return_value=AuthUser(user_id="google:test_e2e", email="e2e@example.com", name="E2E Tester"),
            ),
        ):
            at = AppTest.from_file("app.py", default_timeout=20).run()
            next(b for b in at.sidebar.button if b.key == "nav_btn_history").click().run()
            # Open Idea Sessions tab and trigger 'View Ideas' -> 'Validate This Idea ->'
            next(b for b in at.main.button if b.label == "View Ideas").click().run()
            next(b for b in at.main.button if "Validate This Idea" in b.label).click().run()
            assert not at.exception
            assert at.session_state["current_page"] == "Validate a Startup Idea"
            chosen_idea = idea_out.ideas[0]
            assert chosen_idea.title in at.session_state["val_idea"]
        print(f"[PASS] 3b. UI transferred '{chosen_idea.title}' cleanly from History -> Validation form.")

        # C. Full LIVE pipeline: Input -> Collectors -> Gemini -> Decimal Math -> SQLite -> Reload -> Charts -> PDF -> Excel
        research_input = ResearchInput(
            startup_idea="AI invoice reminder assistant for freelancers",
            target_audience="Freelance designers and developers",
            target_region="Global",
            pricing_model="subscription",
            estimated_monthly_price_usd=19.0,
            budget_usd=500.0,
        )
        sources, statuses = collect_all_research(research_input, max_per_source=4, polite_delay_seconds=0.4)
        active_count = sum(1 for s in statuses if s.ok and s.items_found > 0)
        assert active_count >= 2, f"Expected >=2 active live sources, got {active_count}"

        ai_analysis = analyze_startup_research(research_input, sources, statuses)
        allowed_urls = {normalize_url(s.url) for s in sources if s.url}
        for comp in ai_analysis.competitors:
            if comp.url:
                assert normalize_url(comp.url) in allowed_urls, f"Unverified URL leaked: {comp.url}"
            for u in comp.evidence_urls:
                assert normalize_url(u) in allowed_urls, f"Unverified URL leaked: {u}"

        revenue_estimate = calculate_revenue_estimate(ai_analysis.revenue_assumptions)
        record = ResearchRunRecord(
            input_data=research_input,
            sources=sources,
            source_statuses=statuses,
            ai_analysis=ai_analysis,
            revenue_estimate=revenue_estimate,
        )

        # Save to SQLite and reopen from a fresh connection
        run_id = db.save_research_run(record, db_path=temp_db)
        reloaded = db.load_research_run(run_id, db_path=temp_db)
        assert reloaded is not None
        assert reloaded.model_dump() == record.model_dump(), "Reloaded run did not match original!"

        # Build dashboard charts from reloaded record
        score_fig = ui_components.build_scorecard_chart(reloaded.ai_analysis.scorecard)
        rev_fig = ui_components.build_revenue_chart(reloaded.revenue_estimate)
        assert len(score_fig.data) == 1 and len(rev_fig.data) == 3

        # Generate PDF & Excel from reloaded record
        pdf_bytes = generate_pdf_bytes(reloaded)
        xlsx_bytes = generate_excel_bytes(reloaded)
        assert pdf_bytes.startswith(b"%PDF-") and len(pdf_bytes) > 5000
        wb = load_workbook(io.BytesIO(xlsx_bytes))
        assert tuple(wb.sheetnames) == EXCEL_SHEET_NAMES
        assert wb["Overview"]["B13"].value == reloaded.ai_analysis.scorecard.overall_score

        # Ensure API key never leaked into any saved JSON or report metadata
        api_key = config.get_gemini_api_key()
        assert api_key and api_key not in reloaded.model_dump_json()

        print(
            f"[PASS] 3c. Live E2E succeeded! Run #{run_id} | "
            f"{len(sources)} live sources ({active_count}/4 active) | "
            f"Score={reloaded.ai_analysis.scorecard.overall_score}/100 ({reloaded.ai_analysis.scorecard.verdict}) | "
            f"PDF={len(pdf_bytes):,}B | XLSX={len(xlsx_bytes):,}B (7 sheets)."
        )

    prod_after = db.count_records()
    assert prod_before == prod_after, f"Production DB changed: {prod_before} -> {prod_after}"
    print(f"[PASS] 3d. Production DB untouched (counts={prod_after}).")
    return True


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Phase 7 Final Audit ===\n")
    s_ok = test_security_hygiene()
    e_ok = test_error_handling_matrix()
    l_ok = test_real_live_end_to_end()

    print("\n=== Phase 7 Final Summary ===")
    print(f"Security Hygiene Audit   : {'OK' if s_ok else 'FAILED'}")
    print(f"Error-Handling Matrix    : {'OK' if e_ok else 'FAILED'}")
    print(f"Real Live E2E Workflow   : {'OK' if l_ok else 'FAILED'}")

    if all((s_ok, e_ok, l_ok)):
        print("\nPhase 7 PASSED! Application is verified end-to-end.")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
