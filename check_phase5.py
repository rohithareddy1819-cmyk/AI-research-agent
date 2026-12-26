"""Phase 5 Verification Script: Downloadable PDF & Excel Reports.

Verifies:
1. PDF generation produces valid in-memory `%PDF-` bytes without temp files.
2. Excel generation produces a valid `.xlsx` workbook (ZIP/PK signature).
3. All 7 required worksheet names exist exactly as specified.
4. Key cell values, currency formatting, and clickable hyperlinks are verified.
5. Unicode characters (₹, €, smart quotes, em-dashes) render cleanly without errors.
6. Empty lists and `None` LTV / break-even values display honestly as 'N/A'.
7. User's real `data/research_history.db` is NOT modified.
"""

from __future__ import annotations

import io
import tempfile
from pathlib import Path

from openpyxl import load_workbook

import database as db
from models import (
    AIAnalysisOutput,
    CompetitorProfile,
    DemandSignal,
    DimensionScore,
    ResearchInput,
    ResearchRunRecord,
    RevenueAssumptions,
    SourceEvidence,
    SourceFetchStatus,
    ValidationScorecard,
)
from reports import (
    EXCEL_SHEET_NAMES,
    build_export_filename,
    generate_excel_bytes,
    generate_pdf_bytes,
)
from revenue import calculate_revenue_estimate


def _make_unicode_record() -> ResearchRunRecord:
    assumptions = RevenueAssumptions(
        monthly_price_usd=19.0,
        monthly_fixed_cost_usd=120.0,
        variable_cost_per_customer_usd=2.5,
        conservative_customers_month_12=15,
        base_customers_month_12=60,
        optimistic_customers_month_12=150,
        monthly_churn_rate_pct=5.0,
        rationale="Planning estimate for freelancers paying ~₹1,600 or €18 — not a guarantee.",
    )
    analysis = AIAnalysisOutput(
        executive_summary="“Smart quotes” — tested with ₹1,600 / €18 pricing and em-dashes.",
        market_overview="Active freelance automation space with open-source and SaaS options.",
        competitors=[
            CompetitorProfile(
                name="minvoice",
                url="https://github.com/ddyy/minvoice",
                summary="Open-source invoice tool with simple reminders.",
                target_customer="Solo developers",
                pricing_notes="Free / open-source",
                strengths=["Free", "Simple setup"],
                weaknesses=["Self-hosted"],
                differentiation_opportunity="Managed cloud app with polite AI follow-ups",
                evidence_urls=["https://github.com/ddyy/minvoice"],
            )
        ],
        demand_signals=[
            DemandSignal(
                theme="Late payments",
                pain_point="“Chasing clients” wastes hours every month — cash flow suffers.",
                evidence_summary="Observed in real Hacker News threads.",
                evidence_urls=["https://news.ycombinator.com/item?id=24626595"],
                severity=4,
            )
        ],
        scorecard=ValidationScorecard(
            problem_urgency=DimensionScore(score=7, rationale="Frequent freelancer pain"),
            market_demand=DimensionScore(score=7, rationale="Active search & HN interest"),
            competitive_whitespace=DimensionScore(score=6, rationale="Room for simpler UX"),
            differentiation_strength=DimensionScore(score=7, rationale="Polite AI tone"),
            monetization_potential=DimensionScore(score=7, rationale="Clear ROI vs ₹1,600/mo"),
            execution_feasibility=DimensionScore(score=8, rationale="Achievable MVP scope"),
            overall_score=69.2,
            verdict="Promising - Validate Further",
            summary="Good candidate — interview 10 freelancers before building.",
        ),
        key_risks=["Freelancers may rely on free email drafts"],
        recommended_mvp_features=["Scheduled email sequence with polite tone presets"],
        validation_experiments=["Manually send reminders for 5 freelancers for free"],
        revenue_assumptions=assumptions,
        source_quality_note="Grounded in 2 test sources.",
        model_used="gemini-3.5-flash-lite",
    )
    return ResearchRunRecord(
        created_at="2026-12-23T10:30:00+00:00",
        input_data=ResearchInput(
            startup_idea="AI invoice reminder assistant — freelancer edition",
            target_audience="Freelance designers & devs",
            target_region="India & Europe (€ / ₹)",
            pricing_model="subscription",
            estimated_monthly_price_usd=19.0,
            budget_usd=500.0,
            notes="Check “polite tone” preference across ₹1,600 / €18 tiers.",
        ),
        sources=[
            SourceEvidence(
                source_type="github",
                title="ddyy/minvoice",
                url="https://github.com/ddyy/minvoice",
                snippet="Open-source invoicing repo.",
                retrieved_at="2026-12-23T10:29:00+00:00",
            ),
            SourceEvidence(
                source_type="hackernews",
                title="3 key RPA+ML insights from invoice automation",
                url="https://news.ycombinator.com/item?id=24626595",
                snippet="Real founder discussion about invoice workflows.",
                retrieved_at="2026-12-23T10:29:01+00:00",
            ),
        ],
        source_statuses=[
            SourceFetchStatus(source_type="github", ok=True, items_found=1, elapsed_seconds=0.4),
            SourceFetchStatus(source_type="hackernews", ok=True, items_found=1, elapsed_seconds=0.3),
        ],
        ai_analysis=analysis,
        revenue_estimate=calculate_revenue_estimate(assumptions),
    )


def _make_empty_and_none_record() -> ResearchRunRecord:
    """Edge-case record with empty lists and None LTV + None break-even."""
    assumptions = RevenueAssumptions(
        monthly_price_usd=10.0,
        monthly_fixed_cost_usd=100.0,
        variable_cost_per_customer_usd=15.0,  # Negative unit margin -> break-even is None!
        conservative_customers_month_12=0,
        base_customers_month_12=5,
        optimistic_customers_month_12=10,
        monthly_churn_rate_pct=0.0,  # 0% churn -> LTV is None!
        rationale="Stress-test record for None LTV and unreachable break-even.",
    )
    analysis = AIAnalysisOutput(
        executive_summary="Sparse evidence test case.",
        market_overview="No live sources returned.",
        competitors=[],
        demand_signals=[],
        scorecard=ValidationScorecard(
            problem_urgency=DimensionScore(score=3, rationale="Uncertain"),
            market_demand=DimensionScore(score=2, rationale="No evidence"),
            competitive_whitespace=DimensionScore(score=5, rationale="Unknown"),
            differentiation_strength=DimensionScore(score=4, rationale="Unknown"),
            monetization_potential=DimensionScore(score=2, rationale="Negative unit margin"),
            execution_feasibility=DimensionScore(score=6, rationale="Simple app"),
            overall_score=34.2,
            verdict="Weak Signal",
            summary="High uncertainty — pivot or rethink pricing.",
        ),
        key_risks=[],
        recommended_mvp_features=[],
        validation_experiments=[],
        revenue_assumptions=assumptions,
        source_quality_note="HIGH UNCERTAINTY: 0 live sources.",
        model_used="gemini-3.5-flash-lite",
    )
    return ResearchRunRecord(
        created_at="2026-12-23T10:31:00+00:00",
        input_data=ResearchInput(
            startup_idea="Unvalidated edge-case tool",
            target_audience="Test users",
            estimated_monthly_price_usd=10.0,
        ),
        sources=[],
        source_statuses=[],
        ai_analysis=analysis,
        revenue_estimate=calculate_revenue_estimate(assumptions),
    )


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Phase 5 Check ===\n")
    before_counts = db.count_records()

    unicode_rec = _make_unicode_record()
    edge_rec = _make_empty_and_none_record()

    # 1. PDF generation + signature + Unicode check
    pdf_bytes = generate_pdf_bytes(unicode_rec)
    assert pdf_bytes.startswith(b"%PDF-"), "PDF bytes do not start with %PDF- signature!"
    assert len(pdf_bytes) > 5000, f"PDF looks unexpectedly tiny: {len(pdf_bytes)} bytes"
    assert b"/URI" in pdf_bytes, "PDF missing clickable hyperlink URI annotations!"
    print(f"[PASS] 1. Unicode PDF generated in memory ({len(pdf_bytes):,} bytes, valid %PDF-, clickable URIs present).")

    # 2. PDF edge case (empty lists + None LTV & break-even)
    edge_pdf_bytes = generate_pdf_bytes(edge_rec)
    assert edge_pdf_bytes.startswith(b"%PDF-") and len(edge_pdf_bytes) > 3000
    print(f"[PASS] 2. Edge-case PDF (empty lists + None LTV/break-even) generated cleanly ({len(edge_pdf_bytes):,} bytes).")

    # 3. Excel generation + signature + all 7 worksheet names + values + hyperlinks
    xlsx_bytes = generate_excel_bytes(unicode_rec)
    assert xlsx_bytes.startswith(b"PK\x03\x04"), "Excel bytes do not start with valid ZIP/XLSX signature!"

    wb = load_workbook(io.BytesIO(xlsx_bytes))
    assert tuple(wb.sheetnames) == EXCEL_SHEET_NAMES, f"Sheet mismatch: {wb.sheetnames}"
    print(f"[PASS] 3. Excel generated in memory ({len(xlsx_bytes):,} bytes) with all 7 required sheets.")

    # Verify key values & clickable links
    assert wb["Overview"]["B4"].value == unicode_rec.input_data.startup_idea
    assert wb["Overview"]["B13"].value == 69.2
    assert wb["Competitors"]["B2"].hyperlink is not None
    assert wb["Competitors"]["B2"].hyperlink.target == "https://github.com/ddyy/minvoice"
    assert wb["Live Sources"]["D2"].hyperlink is not None
    assert wb["Live Sources"]["D2"].hyperlink.target == "https://github.com/ddyy/minvoice"
    assert wb["Revenue Scenarios"]["C2"].value == 285.0  # 15 * $19
    assert wb["Revenue Scenarios"]["C3"].value == 1140.0  # 60 * $19
    assert wb["Revenue Scenarios"]["C4"].value == 2850.0  # 150 * $19
    print("[PASS] 4. Excel key cell values, formulas/currency cells, and clickable URLs verified.")

    # 5. Excel edge-case check (None LTV / break-even displayed as 'N/A', never '0')
    edge_xlsx = generate_excel_bytes(edge_rec)
    ewb = load_workbook(io.BytesIO(edge_xlsx))
    assert tuple(ewb.sheetnames) == EXCEL_SHEET_NAMES
    assert ewb["Revenue Scenarios"]["H2"].value == "N/A", "None LTV should display as 'N/A'"
    assert ewb["Revenue Scenarios"]["I2"].value == "N/A", "None break-even should display as 'N/A'"
    print("[PASS] 5. Excel edge case displays None LTV and break-even honestly as 'N/A'.")

    # 6. Write & re-read from temp directory (never touches production history DB)
    with tempfile.TemporaryDirectory() as tmp_dir:
        pdf_path = Path(tmp_dir) / build_export_filename(unicode_rec, "pdf")
        xlsx_path = Path(tmp_dir) / build_export_filename(unicode_rec, "xlsx")
        pdf_path.write_bytes(pdf_bytes)
        xlsx_path.write_bytes(xlsx_bytes)
        assert pdf_path.exists() and xlsx_path.exists()
        reloaded = load_workbook(xlsx_path)
        assert len(reloaded.sheetnames) == 7
        print(f"[PASS] 6. Temp file write/reload verified ({pdf_path.name}, {xlsx_path.name}).")

    # 7. Ensure user's real DB was never modified
    after_counts = db.count_records()
    assert before_counts == after_counts, f"DB counts changed unexpectedly: {before_counts} -> {after_counts}"
    print(f"[PASS] 7. Production database untouched (counts={after_counts}).")

    print("\n=== Phase 5 Summary ===")
    print("PDF Report (Unicode + Links) : OK")
    print("Excel Workbook (7 Sheets)    : OK")
    print("Edge Cases & None Handling   : OK")
    print("Production DB Safety         : OK")
    print("\nAll Phase 5 tests passed! Ready for Phase 6 (Streamlit Web UI).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
