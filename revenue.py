"""Deterministic revenue modeling engine using Python `Decimal` arithmetic.

Why Decimal instead of float?
Standard floating-point math can introduce tiny rounding surprises (like
0.1 + 0.2 = 0.30000000000000004). Financial math should always use Decimal so
every dollar and cent is exact and reproducible.

Gemini NEVER performs calculations here — AI only suggests explicit input
assumptions (clearly labeled 'ai_estimate'), and this module computes every
number deterministically (labeled 'calculated_from_assumptions').
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_CEILING, ROUND_HALF_UP
from typing import Literal

from models import RevenueAssumptions, RevenueEstimate, RevenueScenario

TWO_DP = Decimal("0.01")
TWELVE = Decimal("12")
ONE_HUNDRED = Decimal("100")
ZERO = Decimal("0")


def _to_decimal(value: object, field_name: str) -> Decimal:
    """Safely convert a numeric input into a finite Decimal value."""
    if value is None or isinstance(value, bool):
        raise ValueError(f"{field_name} is missing or not a valid number.")
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{field_name} must be a valid number (got {value!r}).") from exc
    if not dec.is_finite():
        raise ValueError(f"{field_name} must be a finite number (got {value!r}).")
    return dec


def _money(value: Decimal) -> Decimal:
    """Round a Decimal dollar amount to 2 decimal places using standard rounding."""
    return value.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def _validate_assumptions(assumptions: RevenueAssumptions | None) -> dict[str, Decimal | int]:
    """Validate every financial input before running scenario formulas."""
    if assumptions is None:
        raise ValueError("Revenue assumptions cannot be missing (None).")

    price = _to_decimal(assumptions.monthly_price_usd, "monthly_price_usd")
    fixed_cost = _to_decimal(assumptions.monthly_fixed_cost_usd, "monthly_fixed_cost_usd")
    var_cost = _to_decimal(
        assumptions.variable_cost_per_customer_usd,
        "variable_cost_per_customer_usd",
    )
    churn_pct = _to_decimal(assumptions.monthly_churn_rate_pct, "monthly_churn_rate_pct")

    if price <= ZERO:
        raise ValueError("monthly_price_usd must be greater than 0.")
    if fixed_cost < ZERO:
        raise ValueError("monthly_fixed_cost_usd cannot be negative.")
    if var_cost < ZERO:
        raise ValueError("variable_cost_per_customer_usd cannot be negative.")
    if churn_pct < ZERO or churn_pct > ONE_HUNDRED:
        raise ValueError("monthly_churn_rate_pct must be between 0 and 100.")

    for label, count in (
        ("conservative_customers_month_12", assumptions.conservative_customers_month_12),
        ("base_customers_month_12", assumptions.base_customers_month_12),
        ("optimistic_customers_month_12", assumptions.optimistic_customers_month_12),
    ):
        if count is None or isinstance(count, bool) or not isinstance(count, int):
            raise ValueError(f"{label} must be an integer.")
        if count < 0:
            raise ValueError(f"{label} cannot be negative.")

    if not (
        assumptions.conservative_customers_month_12
        <= assumptions.base_customers_month_12
        <= assumptions.optimistic_customers_month_12
    ):
        raise ValueError(
            "Customer scenario counts must satisfy: Conservative <= Base <= Optimistic."
        )

    return {
        "price": price,
        "fixed_cost": fixed_cost,
        "var_cost": var_cost,
        "churn_pct": churn_pct,
    }


def compute_break_even_customers(
    monthly_price: Decimal,
    monthly_fixed_cost: Decimal,
    variable_cost_per_customer: Decimal,
) -> tuple[int | None, str]:
    """Calculate whole customers required to cover monthly fixed + variable costs.

    Formula:
        contribution_margin = monthly_price - variable_cost_per_customer
        break_even = ceil(monthly_fixed_cost / contribution_margin)

    Returns (None, explanation) if unit economics cannot break even (price <= variable cost).
    """
    contribution_margin = monthly_price - variable_cost_per_customer
    if contribution_margin < ZERO:
        return (
            None,
            "Unit economics warning: monthly price is below variable cost per customer, "
            "so every additional customer increases the loss.",
        )

    if monthly_fixed_cost == ZERO:
        return 0, "Fixed cost is $0.00 and unit margin is non-negative, so break-even is 0 customers."

    if contribution_margin == ZERO:
        return (
            None,
            "Unit economics warning: monthly price equals variable cost per customer, "
            "so fixed costs can never be recovered.",
        )

    needed = (monthly_fixed_cost / contribution_margin).to_integral_value(
        rounding=ROUND_CEILING
    )
    return int(needed), ""


def compute_estimated_ltv(
    monthly_price: Decimal,
    variable_cost_per_customer: Decimal,
    monthly_churn_pct: Decimal,
) -> tuple[Decimal | None, str]:
    """Calculate gross-margin Customer Lifetime Value (LTV).

    Formula (when churn > 0):
        gross_margin_per_customer = monthly_price - variable_cost_per_customer
        churn_rate = monthly_churn_pct / 100
        LTV = gross_margin_per_customer / churn_rate

    Returns (None, explanation) when churn is 0% (avoids division by zero).
    """
    if monthly_churn_pct == ZERO:
        return None, "LTV is undefined when monthly churn rate is 0% (avoids division by zero)."

    gross_margin = monthly_price - variable_cost_per_customer
    churn_rate = monthly_churn_pct / ONE_HUNDRED
    ltv = _money(gross_margin / churn_rate)
    return ltv, ""


def calculate_single_scenario(
    scenario_name: Literal["Conservative", "Base", "Optimistic"],
    customers_month_12: int,
    assumptions: RevenueAssumptions,
) -> RevenueScenario:
    """Independently calculate one revenue scenario using exact Decimal formulas.

    Formulas:
        MRR            = monthly_price * customers_month_12
        ARR            = MRR * 12
        Monthly Cost   = monthly_fixed_cost + (variable_cost_per_customer * customers_month_12)
        Monthly Profit = MRR - Monthly Cost
        Annual Profit  = Monthly Profit * 12  (run-rate estimate at Month 12 volume)
    """
    if customers_month_12 is None or isinstance(customers_month_12, bool) or not isinstance(customers_month_12, int):
        raise ValueError("customers_month_12 must be a whole integer.")
    if customers_month_12 < 0:
        raise ValueError("customers_month_12 cannot be negative.")

    values = _validate_assumptions(assumptions)
    price = Decimal(values["price"])
    fixed_cost = Decimal(values["fixed_cost"])
    var_cost = Decimal(values["var_cost"])
    churn_pct = Decimal(values["churn_pct"])

    cust_dec = Decimal(customers_month_12)
    mrr = _money(price * cust_dec)
    arr = _money(mrr * TWELVE)
    monthly_cost = _money(fixed_cost + (var_cost * cust_dec))
    monthly_profit = _money(mrr - monthly_cost)
    annual_profit = _money(monthly_profit * TWELVE)

    break_even, be_note = compute_break_even_customers(price, fixed_cost, var_cost)
    ltv, ltv_note = compute_estimated_ltv(price, var_cost, churn_pct)

    notes_list = [n for n in (be_note, ltv_note) if n]
    if customers_month_12 == 0:
        notes_list.insert(0, "Zero paying customers modeled: revenue is $0.00; only fixed cost applies.")

    return RevenueScenario(
        scenario_name=scenario_name,
        customers_month_12=customers_month_12,
        mrr_usd=float(mrr),
        arr_usd=float(arr),
        monthly_cost_usd=float(monthly_cost),
        monthly_profit_usd=float(monthly_profit),
        annual_profit_estimate_usd=float(annual_profit),
        estimated_ltv_usd=float(ltv) if ltv is not None else None,
        break_even_customers=break_even,
        notes=" ".join(notes_list),
    )


def calculate_revenue_estimate(assumptions: RevenueAssumptions) -> RevenueEstimate:
    """Calculate Conservative, Base, and Optimistic scenarios independently."""
    _validate_assumptions(assumptions)

    scenarios = [
        calculate_single_scenario(
            "Conservative",
            assumptions.conservative_customers_month_12,
            assumptions,
        ),
        calculate_single_scenario(
            "Base",
            assumptions.base_customers_month_12,
            assumptions,
        ),
        calculate_single_scenario(
            "Optimistic",
            assumptions.optimistic_customers_month_12,
            assumptions,
        ),
    ]

    return RevenueEstimate(assumptions=assumptions, scenarios=scenarios)


def calculate_weighted_validation_score(
    problem_urgency: int,
    market_demand: int,
    competitive_whitespace: int,
    differentiation_strength: int,
    monetization_potential: int,
    execution_feasibility: int,
) -> tuple[float, Literal["Strong Opportunity", "Promising - Validate Further", "High Risk - Pivot Recommended", "Weak Signal"]]:
    """Deterministically compute overall 0-100 validation score and verdict in Python.

    Weights sum to 1.00:
    - Problem Urgency          : 22%
    - Market Demand            : 22%
    - Competitive Whitespace   : 14%
    - Differentiation Strength : 16%
    - Monetization Potential   : 16%
    - Execution Feasibility    : 10%
    """
    weighted_10 = (
        Decimal(problem_urgency) * Decimal("0.22")
        + Decimal(market_demand) * Decimal("0.22")
        + Decimal(competitive_whitespace) * Decimal("0.14")
        + Decimal(differentiation_strength) * Decimal("0.16")
        + Decimal(monetization_potential) * Decimal("0.16")
        + Decimal(execution_feasibility) * Decimal("0.10")
    )
    score_100 = (weighted_10 * Decimal("10")).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    score_float = float(score_100)

    if score_float >= 75.0:
        verdict = "Strong Opportunity"
    elif score_float >= 55.0:
        verdict = "Promising - Validate Further"
    elif score_float >= 35.0:
        verdict = "High Risk - Pivot Recommended"
    else:
        verdict = "Weak Signal"

    return score_float, verdict
