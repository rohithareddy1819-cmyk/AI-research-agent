"""Phase 3 Verification Script: Revenue Math, AI Engine, Grounding & E2E Flow.

Tests:
1. Pure Decimal financial math against hand-calculated expected values.
2. Revenue edge cases (0 customers, 0% churn, unprofitable margin, invalid inputs).
3. Weighted validation scorecard deterministic calculation.
4. AI Engine robustness (invalid JSON retry, friendly errors, key redaction,
   fabricated URL stripping, deterministic scorecard override).
5. Live Gemini Idea Discovery (structured Pydantic validation).
6. Full live pipeline: Phase 2 collectors -> Gemini analysis -> Decimal revenue math.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from config import get_gemini_api_key
from models import (
    IdeaDiscoveryInput,
    ResearchInput,
    RevenueAssumptions,
    SourceEvidence,
)
from research import normalize_url
from research.collector import collect_all_research
from revenue import (
    calculate_revenue_estimate,
    calculate_single_scenario,
    calculate_weighted_validation_score,
)
from ai_engine import (
    AIEngineError,
    _call_gemini_for_model,
    _sanitize_error_message,
    analyze_startup_research,
    discover_startup_ideas,
)


def _assert_equal(actual, expected, label: str) -> None:
    if actual != expected:
        raise AssertionError(f"{label}: expected {expected!r}, got {actual!r}")


def test_revenue_known_math() -> bool:
    print("--- 1. Revenue Engine Exact Math Tests (Decimal) ---")
    try:
        assumptions = RevenueAssumptions(
            monthly_price_usd=29.00,
            monthly_fixed_cost_usd=200.00,
            variable_cost_per_customer_usd=4.00,
            conservative_customers_month_12=10,
            base_customers_month_12=50,
            optimistic_customers_month_12=120,
            monthly_churn_rate_pct=5.0,
            rationale="Known test fixture for exact verification.",
        )

        # Test each scenario independently.
        c = calculate_single_scenario("Conservative", 10, assumptions)
        _assert_equal(c.mrr_usd, 290.00, "Conservative MRR")
        _assert_equal(c.arr_usd, 3480.00, "Conservative ARR")
        _assert_equal(c.monthly_cost_usd, 240.00, "Conservative Cost")
        _assert_equal(c.monthly_profit_usd, 50.00, "Conservative Profit")
        _assert_equal(c.annual_profit_estimate_usd, 600.00, "Conservative Annual Profit")
        _assert_equal(c.estimated_ltv_usd, 500.00, "Conservative LTV")
        _assert_equal(c.break_even_customers, 8, "Conservative Break-even")

        b = calculate_single_scenario("Base", 50, assumptions)
        _assert_equal(b.mrr_usd, 1450.00, "Base MRR")
        _assert_equal(b.arr_usd, 17400.00, "Base ARR")
        _assert_equal(b.monthly_cost_usd, 400.00, "Base Cost")
        _assert_equal(b.monthly_profit_usd, 1050.00, "Base Profit")
        _assert_equal(b.annual_profit_estimate_usd, 12600.00, "Base Annual Profit")

        o = calculate_single_scenario("Optimistic", 120, assumptions)
        _assert_equal(o.mrr_usd, 3480.00, "Optimistic MRR")
        _assert_equal(o.arr_usd, 41760.00, "Optimistic ARR")
        _assert_equal(o.monthly_cost_usd, 680.00, "Optimistic Cost")
        _assert_equal(o.monthly_profit_usd, 2800.00, "Optimistic Profit")
        _assert_equal(o.annual_profit_estimate_usd, 33600.00, "Optimistic Annual Profit")

        # Full estimate matches independent results and carries proper origin label.
        full = calculate_revenue_estimate(assumptions)
        _assert_equal(len(full.scenarios), 3, "Scenario count")
        _assert_equal(full.scenarios[0].data_origin, "calculated_from_assumptions", "Data origin")

        # Decimal cent precision test ($19.99 x 3 = $59.97 exact).
        precise = RevenueAssumptions(
            monthly_price_usd=19.99,
            monthly_fixed_cost_usd=0.00,
            variable_cost_per_customer_usd=0.10,
            conservative_customers_month_12=3,
            base_customers_month_12=10,
            optimistic_customers_month_12=20,
            monthly_churn_rate_pct=10.0,
        )
        ps = calculate_single_scenario("Conservative", 3, precise)
        _assert_equal(ps.mrr_usd, 59.97, "Precision MRR")
        _assert_equal(ps.monthly_cost_usd, 0.30, "Precision Cost")
        _assert_equal(ps.monthly_profit_usd, 59.67, "Precision Profit")
        _assert_equal(ps.estimated_ltv_usd, 198.90, "Precision LTV")

        # Weighted validation score deterministic check.
        score, verdict = calculate_weighted_validation_score(8, 8, 6, 7, 7, 9)
        # 8*0.22 + 8*0.22 + 6*0.14 + 7*0.16 + 7*0.16 + 9*0.10 = 7.50 -> 75.0
        _assert_equal(score, 75.0, "Weighted score")
        _assert_equal(verdict, "Strong Opportunity", "Weighted verdict")

        print("[PASS] Conservative, Base, Optimistic, Decimal cents, and Scorecard math match exactly.")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Revenue math check failed: {exc}")
        return False


def test_revenue_edge_cases() -> bool:
    print("\n--- 2. Revenue Edge Cases & Invalid Inputs ---")
    try:
        # 0 customers
        zero_a = RevenueAssumptions(
            monthly_price_usd=25,
            monthly_fixed_cost_usd=100,
            variable_cost_per_customer_usd=5,
            conservative_customers_month_12=0,
            base_customers_month_12=10,
            optimistic_customers_month_12=30,
            monthly_churn_rate_pct=0.0,  # 0% churn must not divide by zero
        )
        zc = calculate_single_scenario("Conservative", 0, zero_a)
        _assert_equal(zc.mrr_usd, 0.0, "Zero customer MRR")
        _assert_equal(zc.monthly_profit_usd, -100.0, "Zero customer profit")
        _assert_equal(zc.estimated_ltv_usd, None, "0% churn LTV undefined")
        _assert_equal(zc.break_even_customers, 5, "Break-even with 0 customers")

        # Negative unit margin (price < variable cost)
        bad_margin = RevenueAssumptions(
            monthly_price_usd=10,
            monthly_fixed_cost_usd=50,
            variable_cost_per_customer_usd=15,
            conservative_customers_month_12=5,
            base_customers_month_12=10,
            optimistic_customers_month_12=20,
            monthly_churn_rate_pct=5.0,
        )
        bm = calculate_single_scenario("Base", 10, bad_margin)
        _assert_equal(bm.break_even_customers, None, "Unprofitable margin break-even")
        _assert_equal(bm.monthly_profit_usd, -100.0, "Unprofitable margin profit")

        # Fixed cost 0 + negative margin must still report None (not 0)
        bm_zero_fixed = RevenueAssumptions(
            monthly_price_usd=10,
            monthly_fixed_cost_usd=0,
            variable_cost_per_customer_usd=15,
            conservative_customers_month_12=1,
            base_customers_month_12=2,
            optimistic_customers_month_12=3,
            monthly_churn_rate_pct=5.0,
        )
        _assert_equal(
            calculate_single_scenario("Base", 2, bm_zero_fixed).break_even_customers,
            None,
            "Zero fixed + negative margin break-even",
        )

        # Missing input (None) rejected
        for bad_call, desc in [
            (lambda: calculate_revenue_estimate(None), "None assumptions"),  # type: ignore[arg-type]
            (
                lambda: calculate_revenue_estimate(
                    RevenueAssumptions(
                        monthly_price_usd=20,
                        conservative_customers_month_12=50,
                        base_customers_month_12=20,
                        optimistic_customers_month_12=100,
                    )
                ),
                "Out-of-order scenarios",
            ),
            (
                lambda: calculate_single_scenario("Base", -5, zero_a),
                "Negative customer count",
            ),
            (
                lambda: RevenueAssumptions(monthly_price_usd=0),
                "Zero price",
            ),
            (
                lambda: RevenueAssumptions(monthly_price_usd=20, monthly_fixed_cost_usd=-10),
                "Negative fixed cost",
            ),
        ]:
            rejected = False
            try:
                bad_call()
            except Exception:  # noqa: BLE001
                rejected = True
            if not rejected:
                raise AssertionError(f"Expected rejection for: {desc}")

        print("[PASS] Zero customers, 0% churn, negative margin, and invalid inputs handled safely.")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Revenue edge-case check failed: {exc}")
        return False


class _MockModels:
    def __init__(self, responses: list[object]):
        self._responses = list(responses)
        self.calls = 0

    def generate_content(self, model: str, contents: str, config=None):
        item = self._responses[self.calls]
        self.calls += 1
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(text=item)


class _MockClient:
    def __init__(self, responses: list[object]):
        self.models = _MockModels(responses)


def test_ai_engine_robustness() -> bool:
    print("\n--- 3. AI Engine Validation, Retry, Grounding & Security Tests (Mocked) ---")
    try:
        # 3a. Key redaction in errors
        secret = "SUPER_SECRET_TEST_KEY_12345"
        sanitized = _sanitize_error_message(f"Auth failed for key {secret}", secret)
        if secret in sanitized or "[REDACTED_KEY]" not in sanitized:
            raise AssertionError("API key was not redacted properly!")

        # 3b. Invalid JSON retry recovers cleanly on attempt 2
        valid_idea_json = json.dumps({
            "industry_summary": "AI brainstorm summary.",
            "ideas": [
                {
                    "title": "InvoiceNudge",
                    "one_liner": "Polite automated reminders for overdue freelancer invoices.",
                    "target_audience": "Freelancers",
                    "problem_solved": "Late payments hurt cash flow.",
                    "suggested_monetization": "$15/month subscription",
                    "first_mvp_step": "Interview 5 freelancers this week.",
                    "difficulty": "Low",
                    "why_now": "Freelance work keeps expanding.",
                    "data_origin": "ai_estimate",
                }
            ],
            "data_origin": "ai_estimate",
        })
        mock_retry_client = _MockClient(["NOT VALID JSON {{{", valid_idea_json])
        from models import IdeaDiscoveryOutput
        parsed_idea, _ = _call_gemini_for_model(
            prompt="test",
            target_model=IdeaDiscoveryOutput,
            max_retries=2,
            _client=mock_retry_client,  # type: ignore[arg-type]
        )
        _assert_equal(parsed_idea.ideas[0].title, "InvoiceNudge", "Retry recovered JSON")
        _assert_equal(mock_retry_client.models.calls, 2, "Retry attempt count")

        # 3c. Rate-limit error translates to friendly message
        rate_client = _MockClient([RuntimeError("429 RESOURCE_EXHAUSTED quota exceeded")])
        try:
            _call_gemini_for_model(
                prompt="test",
                target_model=IdeaDiscoveryOutput,
                max_retries=0,
                _client=rate_client,  # type: ignore[arg-type]
            )
            raise AssertionError("Expected AIEngineError on 429 rate limit")
        except AIEngineError as err:
            if "rate limit" not in str(err).lower():
                raise AssertionError(f"Expected friendly rate-limit message, got: {err}")

        # 3d. Fabricated URL stripping & deterministic scorecard override
        real_src = SourceEvidence(
            source_type="github",
            title="real/tool",
            url="https://github.com/real/tool",
            snippet="Open source invoice reminder tool.",
        )
        mock_analysis_json = json.dumps({
            "executive_summary": "Grounded summary.",
            "market_overview": "Overview.",
            "competitors": [
                {
                    "name": "Real Tool",
                    "url": "https://github.com/real/tool",
                    "summary": "Real repo from sources.",
                    "target_customer": "Freelancers",
                    "pricing_notes": "Not publicly verified in retrieved sources",
                    "strengths": ["Open source"],
                    "weaknesses": ["Self-hosted"],
                    "differentiation_opportunity": "Managed SaaS",
                    "evidence_urls": [
                        "https://github.com/real/tool",
                        "https://fabricated-fake-url.example/ghost",
                    ],
                },
                {
                    "name": "Ghost Competitor",
                    "url": "https://fake-competitor.example/",
                    "summary": "Hallucinated URL test.",
                    "evidence_urls": ["https://fake-competitor.example/"],
                },
            ],
            "demand_signals": [
                {
                    "theme": "Late payments",
                    "pain_point": "Manual chasing wastes time.",
                    "evidence_summary": "Test signal.",
                    "evidence_urls": [
                        "https://github.com/real/tool",
                        "https://fake-hn.example/item?id=999",
                    ],
                    "severity": 4,
                }
            ],
            "scorecard": {
                "problem_urgency": {"score": 5, "rationale": "r"},
                "market_demand": {"score": 5, "rationale": "r"},
                "competitive_whitespace": {"score": 5, "rationale": "r"},
                "differentiation_strength": {"score": 5, "rationale": "r"},
                "monetization_potential": {"score": 5, "rationale": "r"},
                "execution_feasibility": {"score": 5, "rationale": "r"},
                "overall_score": 99.0,  # Intentionally wrong AI score — Python must override to 50.0!
                "verdict": "Strong Opportunity",
                "summary": "Test",
            },
            "key_risks": ["Risk 1"],
            "recommended_mvp_features": ["MVP 1"],
            "validation_experiments": ["Exp 1"],
            "revenue_assumptions": {
                "monthly_price_usd": 19,
                "monthly_fixed_cost_usd": 100,
                "variable_cost_per_customer_usd": 2,
                "conservative_customers_month_12": 100,  # Intentionally unordered
                "base_customers_month_12": 20,
                "optimistic_customers_month_12": 50,
                "monthly_churn_rate_pct": 5,
                "rationale": "Test assumptions",
            },
        })
        mock_analysis_client = _MockClient([mock_analysis_json])
        inp = ResearchInput(
            startup_idea="AI invoice reminder assistant for freelancers",
            target_audience="Freelancers",
            estimated_monthly_price_usd=19.0,
        )
        analysis = analyze_startup_research(
            research_input=inp,
            sources=[real_src],
            _client=mock_analysis_client,  # type: ignore[arg-type]
        )

        # Verify fabricated URLs removed and real URL retained
        _assert_equal(analysis.competitors[0].url, "https://github.com/real/tool", "Real URL kept")
        _assert_equal(analysis.competitors[0].evidence_urls, ["https://github.com/real/tool"], "Fake evidence URL stripped")
        _assert_equal(analysis.competitors[1].url, "", "Hallucinated competitor URL stripped")
        _assert_equal(analysis.demand_signals[0].evidence_urls, ["https://github.com/real/tool"], "Fake demand URL stripped")
        # Verify Python overrode overall_score & verdict deterministically
        _assert_equal(analysis.scorecard.overall_score, 50.0, "Scorecard override")
        _assert_equal(analysis.scorecard.verdict, "High Risk - Pivot Recommended", "Verdict override")
        # Verify assumptions were sorted cleanly
        _assert_equal(analysis.revenue_assumptions.conservative_customers_month_12, 20, "Sorted conservative")
        _assert_equal(analysis.revenue_assumptions.base_customers_month_12, 50, "Sorted base")
        _assert_equal(analysis.revenue_assumptions.optimistic_customers_month_12, 100, "Sorted optimistic")
        # Verify uncertainty & grounding guard notes exist (4 fake URLs across comp url + evidence_urls + demand urls)
        if "UNCERTAINTY" not in analysis.source_quality_note or "removed 4 unverified URL" not in analysis.source_quality_note:
            raise AssertionError(f"Expected uncertainty & grounding notes, got: {analysis.source_quality_note}")

        print("[PASS] Retry recovery, friendly 429 error, key redaction, URL grounding, and score override all passed.")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] AI engine robustness test failed: {exc}")
        return False


def test_live_idea_discovery() -> bool:
    print("\n--- 4. Live Gemini Idea Discovery Test ---")
    try:
        req = IdeaDiscoveryInput(
            industry_or_interest="Invoice and payment automation for freelancers",
            target_audience="Independent designers and developers",
            skill_level="beginner",
            budget_usd=300.0,
            num_ideas=3,
        )
        result = discover_startup_ideas(req)
        _assert_equal(result.data_origin, "ai_estimate", "Idea discovery origin")
        if len(result.ideas) != 3:
            raise AssertionError(f"Expected 3 ideas, got {len(result.ideas)}")
        print(f"[PASS] Received {len(result.ideas)} validated ideas from Gemini.")
        for idx, idea in enumerate(result.ideas, start=1):
            print(f"       {idx}. {idea.title} (difficulty={idea.difficulty}) — {idea.one_liner[:80]}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Live Idea Discovery failed: {exc}")
        return False


def test_live_end_to_end_pipeline() -> bool:
    print("\n--- 5. Live End-to-End Pipeline: Phase 2 -> Gemini AI -> Decimal Revenue ---")
    try:
        inp = ResearchInput(
            startup_idea="AI invoice reminder assistant for freelancers",
            target_audience="Freelance designers and developers",
            target_region="Global",
            pricing_model="subscription",
            estimated_monthly_price_usd=19.0,
            budget_usd=500.0,
        )
        sources, statuses = collect_all_research(inp, max_per_source=4, polite_delay_seconds=0.4)
        active = sum(1 for s in statuses if s.ok and s.items_found > 0)
        print(f"       Collected {len(sources)} unique live sources ({active}/{len(statuses)} active).")

        analysis = analyze_startup_research(inp, sources, statuses)
        allowed_urls = {normalize_url(s.url) for s in sources if s.url}

        # Ensure zero fabricated URLs survived anywhere.
        for comp in analysis.competitors:
            if comp.url and normalize_url(comp.url) not in allowed_urls:
                raise AssertionError(f"Fabricated competitor URL leaked: {comp.url}")
            for u in comp.evidence_urls:
                if normalize_url(u) not in allowed_urls:
                    raise AssertionError(f"Fabricated competitor evidence URL leaked: {u}")

        for sig in analysis.demand_signals:
            for u in sig.evidence_urls:
                if normalize_url(u) not in allowed_urls:
                    raise AssertionError(f"Fabricated demand URL leaked: {u}")

        revenue_estimate = calculate_revenue_estimate(analysis.revenue_assumptions)

        print(f"       Model used       : {analysis.model_used}")
        print(f"       Competitors      : {len(analysis.competitors)}")
        print(f"       Demand signals   : {len(analysis.demand_signals)}")
        print(f"       Score & Verdict  : {analysis.scorecard.overall_score}/100 ({analysis.scorecard.verdict})")
        print(f"       Source note      : {analysis.source_quality_note}")
        for sc in revenue_estimate.scenarios:
            print(
                f"       Revenue [{sc.scenario_name:<12}]: "
                f"{sc.customers_month_12} cust | MRR=${sc.mrr_usd:,.2f} | "
                f"ARR=${sc.arr_usd:,.2f} | Profit/mo=${sc.monthly_profit_usd:,.2f} | "
                f"Break-even={sc.break_even_customers}"
            )

        # Ensure key never appears anywhere in serialized outputs.
        api_key = get_gemini_api_key()
        serialized = analysis.model_dump_json() + revenue_estimate.model_dump_json()
        if api_key and api_key in serialized:
            raise AssertionError("CRITICAL: API key found in output payload!")

        print("[PASS] Full live research -> AI analysis -> Decimal revenue pipeline succeeded!")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] End-to-end pipeline failed: {exc}")
        return False


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Phase 3 Check ===\n")
    t1 = test_revenue_known_math()
    t2 = test_revenue_edge_cases()
    t3 = test_ai_engine_robustness()
    t4 = test_live_idea_discovery()
    t5 = test_live_end_to_end_pipeline()

    print("\n=== Phase 3 Summary ===")
    print(f"Revenue Exact Math       : {'OK' if t1 else 'FAILED'}")
    print(f"Revenue Edge Cases       : {'OK' if t2 else 'FAILED'}")
    print(f"AI Robustness & Grounding: {'OK' if t3 else 'FAILED'}")
    print(f"Live Idea Discovery      : {'OK' if t4 else 'FAILED'}")
    print(f"Live E2E Pipeline        : {'OK' if t5 else 'FAILED'}")

    if all((t1, t2, t3, t4, t5)):
        print("\nAll Phase 3 tests passed! Ready for Phase 4 (SQLite Research History).")
        return 0
    print("\nPhase 3 has failing test(s) that must be fixed before Phase 4.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
