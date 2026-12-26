"""Reusable Streamlit UI presentation components (charts, badges, report view).

Design separation:
- NO research scraping, Gemini prompts, SQL queries, or financial math lives here.
- This file strictly renders validated models and calls existing backend helpers
  (`revenue.calculate_revenue_estimate`, `reports.generate_pdf_bytes`,
  `reports.generate_excel_bytes`, `database.save_research_run`).
"""

from __future__ import annotations

import html
from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import database as db
from models import (
    ResearchRunRecord,
    RevenueAssumptions,
    RevenueEstimate,
    ValidationScorecard,
)
from reports import build_export_filename, generate_excel_bytes, generate_pdf_bytes
from revenue import calculate_revenue_estimate


def inject_custom_css() -> None:
    """Apply clean, modern spacing, cards, and provenance badge styles."""
    st.markdown(
        """
        <style>
            .block-container {
                padding-top: 1.8rem;
                padding-bottom: 2.5rem;
                max-width: 1220px;
            }
            .hero-card {
                background: linear-gradient(135deg, #0F172A 0%, #1E293B 65%, #1D4ED8 100%);
                color: #FFFFFF;
                border-radius: 14px;
                padding: 1.5rem 1.8rem;
                margin-bottom: 1.2rem;
                box-shadow: 0 8px 24px rgba(15, 23, 42, 0.08);
            }
            .hero-card h1 {
                margin: 0 0 0.35rem 0;
                font-size: 1.65rem;
                font-weight: 700;
                color: #FFFFFF;
            }
            .hero-card p {
                margin: 0;
                color: #E2E8F0;
                font-size: 0.96rem;
                line-height: 1.45;
            }
            .info-card {
                background: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 12px;
                padding: 1rem 1.15rem;
                margin-bottom: 0.85rem;
                box-shadow: 0 1px 3px rgba(15, 23, 42, 0.04);
            }
            .kpi-card {
                background: #FFFFFF;
                border: 1px solid #E2E8F0;
                border-radius: 12px;
                padding: 0.9rem 1rem;
                text-align: left;
                height: 100%;
            }
            .kpi-label {
                font-size: 0.78rem;
                font-weight: 600;
                color: #64748B;
                text-transform: uppercase;
                letter-spacing: 0.04em;
                margin-bottom: 0.25rem;
            }
            .kpi-value {
                font-size: 1.4rem;
                font-weight: 700;
                color: #0F172A;
                line-height: 1.2;
            }
            .kpi-sub {
                font-size: 0.78rem;
                color: #64748B;
                margin-top: 0.2rem;
            }
            .badge {
                display: inline-block;
                padding: 0.16rem 0.55rem;
                border-radius: 999px;
                font-size: 0.72rem;
                font-weight: 600;
                letter-spacing: 0.02em;
                vertical-align: middle;
                margin-left: 0.35rem;
            }
            .badge-real {
                background: #DCFCE7;
                color: #166534;
                border: 1px solid #BBF7D0;
            }
            .badge-ai {
                background: #FEF3C7;
                color: #92400E;
                border: 1px solid #FDE68A;
            }
            .badge-math {
                background: #DBEAFE;
                color: #1E40AF;
                border: 1px solid #BFDBFE;
            }
            .badge-mixed {
                background: #EDE9FE;
                color: #5B21B6;
                border: 1px solid #DDD6FE;
            }
            .verdict-strong {
                background: #DCFCE7;
                border-left: 5px solid #16A34A;
                color: #14532D;
            }
            .verdict-promising {
                background: #DBEAFE;
                border-left: 5px solid #2563EB;
                color: #1E3A8A;
            }
            .verdict-risk {
                background: #FEF3C7;
                border-left: 5px solid #D97706;
                color: #78350F;
            }
            .verdict-weak {
                background: #FEE2E2;
                border-left: 5px solid #DC2626;
                color: #7F1D1D;
            }
            .verdict-banner {
                border-radius: 10px;
                padding: 0.9rem 1.15rem;
                margin: 0.4rem 0 1rem 0;
            }
            .sidebar-brand {
                font-size: 1.16rem;
                font-weight: 700;
                color: inherit;
                margin-bottom: 0.15rem;
                letter-spacing: -0.01em;
            }
            .sidebar-sub {
                font-size: 0.8rem;
                color: inherit;
                opacity: 0.72;
                margin-bottom: 1.1rem;
            }
            .sidebar-nav-label {
                font-size: 0.7rem;
                font-weight: 700;
                letter-spacing: 0.08em;
                text-transform: uppercase;
                opacity: 0.6;
                margin: 0.1rem 0 0.45rem 0.15rem;
            }
            /* Executive full-width sidebar navigation buttons */
            [data-testid="stSidebar"] div[data-testid="stButton"] > button {
                justify-content: flex-start !important;
                text-align: left !important;
                padding: 0.68rem 0.9rem !important;
                border-radius: 10px !important;
                font-size: 0.93rem !important;
                font-weight: 600 !important;
                transition: transform 0.15s ease, box-shadow 0.15s ease, border-color 0.15s ease !important;
                margin-bottom: 0.15rem !important;
            }
            [data-testid="stSidebar"] div[data-testid="stButton"] > button p {
                margin: 0 !important;
                text-align: left !important;
            }
            [data-testid="stSidebar"] div[data-testid="stButton"] > button[kind="secondary"] {
                border: 1px solid rgba(148, 163, 184, 0.28) !important;
                background: rgba(148, 163, 184, 0.06) !important;
            }
            [data-testid="stSidebar"] div[data-testid="stButton"] > button[kind="secondary"]:hover {
                border-color: rgba(37, 99, 235, 0.65) !important;
                background: rgba(37, 99, 235, 0.12) !important;
                transform: translateX(3px);
            }
            [data-testid="stSidebar"] div[data-testid="stButton"] > button[kind="primary"] {
                background: linear-gradient(135deg, #2563EB 0%, #1D4ED8 100%) !important;
                border: 1px solid #3B82F6 !important;
                color: #FFFFFF !important;
                box-shadow: 0 6px 16px rgba(37, 99, 235, 0.30) !important;
            }
            [data-testid="stSidebar"] div[data-testid="stButton"] > button[kind="primary"]:hover {
                background: linear-gradient(135deg, #1D4ED8 0%, #1E40AF 100%) !important;
                box-shadow: 0 8px 20px rgba(37, 99, 235, 0.40) !important;
            }
            /* Subtle top padding reduction inside sidebar */
            [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {
                gap: 0.42rem;
            }
        </style>
        """,
        unsafe_allow_html=True,
    )


def esc(value: object) -> str:
    """HTML-escape untrusted text before rendering inside styled HTML cards."""
    return html.escape(str(value or ""))


def origin_badge_html(origin: str) -> str:
    """Return a color-coded HTML pill showing where data came from."""
    mapping = {
        "real_source": ("badge-real", "REAL SOURCE"),
        "ai_estimate": ("badge-ai", "AI ESTIMATE"),
        "calculated_from_assumptions": ("badge-math", "CALCULATED MATH"),
        "real_source_plus_ai": ("badge-mixed", "REAL SOURCE + AI"),
    }
    css_class, label = mapping.get(origin, ("badge-ai", origin.upper()))
    return f'<span class="badge {css_class}">{label}</span>'


def verdict_css_class(verdict: str) -> str:
    if verdict == "Strong Opportunity":
        return "verdict-strong"
    if verdict == "Promising - Validate Further":
        return "verdict-promising"
    if verdict == "High Risk - Pivot Recommended":
        return "verdict-risk"
    return "verdict-weak"


def fmt_money(value: float | None) -> str:
    if value is None:
        return "N/A"
    return f"${value:,.2f}"


def fmt_int(value: int | None) -> str:
    if value is None:
        return "N/A"
    return f"{value:,}"


def build_scorecard_chart(scorecard: ValidationScorecard) -> go.Figure:
    """Create a clean horizontal bar chart for the 6 validation dimensions."""
    labels = [
        "Execution Feasibility (10%)",
        "Monetization Potential (16%)",
        "Differentiation Strength (16%)",
        "Competitive Whitespace (14%)",
        "Market Demand (22%)",
        "Problem Urgency (22%)",
    ]
    scores = [
        scorecard.execution_feasibility.score,
        scorecard.monetization_potential.score,
        scorecard.differentiation_strength.score,
        scorecard.competitive_whitespace.score,
        scorecard.market_demand.score,
        scorecard.problem_urgency.score,
    ]
    colors = [
        "#16A34A" if s >= 7 else "#2563EB" if s >= 5 else "#D97706" if s >= 4 else "#DC2626"
        for s in scores
    ]

    fig = go.Figure(
        go.Bar(
            x=scores,
            y=labels,
            orientation="h",
            marker=dict(color=colors, line=dict(width=0)),
            text=[f"{s}/10" for s in scores],
            textposition="outside",
            hovertemplate="<b>%{y}</b><br>Score: %{x}/10<extra></extra>",
        )
    )
    fig.update_layout(
        title=dict(text="Validation Scorecard Breakdown (1–10)", font=dict(size=14, color="#0F172A")),
        xaxis=dict(range=[0, 11.2], tickvals=[0, 2, 4, 6, 8, 10], gridcolor="#E2E8F0"),
        yaxis=dict(tickfont=dict(size=12, color="#1E293B")),
        margin=dict(l=10, r=28, t=42, b=18),
        height=310,
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
    )
    return fig


def build_revenue_chart(revenue_estimate: RevenueEstimate) -> go.Figure:
    """Create a grouped bar chart comparing MRR, Cost, and Profit across scenarios."""
    names = [s.scenario_name for s in revenue_estimate.scenarios]
    mrr_vals = [s.mrr_usd for s in revenue_estimate.scenarios]
    cost_vals = [s.monthly_cost_usd for s in revenue_estimate.scenarios]
    profit_vals = [s.monthly_profit_usd for s in revenue_estimate.scenarios]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            name="Monthly Revenue (MRR)",
            x=names,
            y=mrr_vals,
            marker_color="#2563EB",
            hovertemplate="<b>%{x}</b><br>MRR: $%{y:,.2f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Monthly Cost",
            x=names,
            y=cost_vals,
            marker_color="#94A3B8",
            hovertemplate="<b>%{x}</b><br>Cost: $%{y:,.2f}<extra></extra>",
        )
    )
    fig.add_trace(
        go.Bar(
            name="Monthly Profit",
            x=names,
            y=profit_vals,
            marker_color="#16A34A",
            hovertemplate="<b>%{x}</b><br>Profit: $%{y:,.2f}<extra></extra>",
        )
    )
    fig.update_layout(
        title=dict(text="Month 12 Scenario Comparison (USD / Month)", font=dict(size=14, color="#0F172A")),
        barmode="group",
        yaxis=dict(tickprefix="$", gridcolor="#E2E8F0"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        margin=dict(l=12, r=12, t=58, b=16),
        height=330,
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
    )
    return fig


def _render_kpi_card(label: str, value: str, subtitle: str = "") -> None:
    st.markdown(
        f"""
        <div class="kpi-card">
            <div class="kpi-label">{esc(label)}</div>
            <div class="kpi-value">{esc(value)}</div>
            <div class="kpi-sub">{esc(subtitle)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_source_status_summary(record: ResearchRunRecord) -> None:
    """Display an honest status summary table for every live collector."""
    if not record.source_statuses:
        st.info("No collector status logs were recorded for this run.")
        return
    rows = []
    for s in record.source_statuses:
        rows.append(
            {
                "Source": s.source_type.title(),
                "Status": "Connected" if s.ok else "Unavailable",
                "Items Found": s.items_found,
                "Time (s)": s.elapsed_seconds,
                "Notes": s.error_message or "OK",
            }
        )
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


def render_report_view(
    record: ResearchRunRecord,
    key_prefix: str,
    allow_assumption_edit: bool = True,
    user_id: str | None = None,
) -> None:
    """Render a complete, interactive research report with charts & downloads.

    Shared by BOTH 'Validate a Startup Idea' and 'Research History' so zero
    rendering logic is duplicated.
    """
    inp = record.input_data
    ai = record.ai_analysis
    sc = ai.scorecard

    # Allow live deterministic recalculation of revenue assumptions inside UI state
    # without altering the original saved SQLite record unless explicitly saved.
    override_key = f"{key_prefix}_adjusted_revenue"
    active_revenue: RevenueEstimate = st.session_state.get(override_key) or record.revenue_estimate

    # Build an export snapshot reflecting any adjusted financial assumptions.
    export_record = record.model_copy(deep=True)
    export_record.revenue_estimate = active_revenue
    export_record.ai_analysis.revenue_assumptions = active_revenue.assumptions

    base_scenario = next(
        (s for s in active_revenue.scenarios if s.scenario_name == "Base"),
        active_revenue.scenarios[0],
    )

    # Verdict banner
    v_cls = verdict_css_class(sc.verdict)
    st.markdown(
        f"""
        <div class="verdict-banner {v_cls}">
            <div style="font-size:0.8rem;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;">
                Validation Verdict {origin_badge_html('ai_estimate')} {origin_badge_html('calculated_from_assumptions')}
            </div>
            <div style="font-size:1.35rem;font-weight:700;margin-top:0.2rem;">
                {esc(sc.verdict)} — {sc.overall_score:.1f} / 100
            </div>
            <div style="font-size:0.92rem;margin-top:0.25rem;">{esc(sc.summary)}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Top KPI row
    k1, k2, k3, k4 = st.columns(4)
    with k1:
        _render_kpi_card("Overall Score", f"{sc.overall_score:.1f}/100", "Weighted in Python (Decimal)")
    with k2:
        _render_kpi_card("Live Sources", str(len(record.sources)), "Unique URLs collected")
    with k3:
        _render_kpi_card("Base MRR (Mo 12)", fmt_money(base_scenario.mrr_usd), f"{base_scenario.customers_month_12:,} paying customers")
    with k4:
        _render_kpi_card("Break-Even", fmt_int(base_scenario.break_even_customers), "Customers needed / month")

    st.write("")

    # One-click Download Bar (in-memory PDF & Excel generated by reports.py)
    dl1, dl2, dl3 = st.columns([1, 1, 2])
    with dl1:
        try:
            pdf_bytes = generate_pdf_bytes(export_record)
            st.download_button(
                label="Download PDF Report",
                data=pdf_bytes,
                file_name=build_export_filename(export_record, "pdf"),
                mime="application/pdf",
                type="primary",
                width="stretch",
                key=f"{key_prefix}_dl_pdf",
            )
        except Exception as exc:  # noqa: BLE001
            st.error(f"PDF export unavailable: {exc}")
    with dl2:
        try:
            excel_bytes = generate_excel_bytes(export_record)
            st.download_button(
                label="Download Excel Report",
                data=excel_bytes,
                file_name=build_export_filename(export_record, "xlsx"),
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                width="stretch",
                key=f"{key_prefix}_dl_xlsx",
            )
        except Exception as exc:  # noqa: BLE001
            st.error(f"Excel export unavailable: {exc}")
    with dl3:
        saved_label = f"Saved Run #{record.id}" if record.id else "Not yet saved"
        st.caption(
            f"{saved_label}  •  Created (UTC): `{record.created_at}`  •  "
            f"Model: `{ai.model_used or 'N/A'}`"
        )

    if ai.source_quality_note:
        st.info(f"**Evidence Quality & Uncertainty Note:** {ai.source_quality_note}")

    tabs = st.tabs(
        [
            "Overview & Scorecard",
            f"Competitors ({len(ai.competitors)})",
            f"Demand Signals ({len(ai.demand_signals)})",
            "Revenue Model",
            "MVP, Risks & Experiments",
            f"Live Sources ({len(record.sources)})",
        ]
    )

    # --- Tab 1: Overview & Scorecard ---
    with tabs[0]:
        left, right = st.columns([1.05, 1])
        with left:
            st.markdown(
                f"#### Executive Summary {origin_badge_html('ai_estimate')}",
                unsafe_allow_html=True,
            )
            st.write(ai.executive_summary)
            st.markdown(
                f"#### Market Overview {origin_badge_html('real_source_plus_ai')}",
                unsafe_allow_html=True,
            )
            st.write(ai.market_overview)

            st.markdown("#### Research Inputs")
            st.markdown(
                f"- **Startup Idea:** {inp.startup_idea}\n"
                f"- **Target Audience:** {inp.target_audience}\n"
                f"- **Region:** {inp.target_region}\n"
                f"- **Pricing Model:** `{inp.pricing_model}` ({fmt_money(inp.estimated_monthly_price_usd)}/mo)\n"
                f"- **Starting Budget:** {fmt_money(inp.budget_usd)}\n"
                f"- **Notes:** {inp.notes or 'None provided'}"
            )

        with right:
            st.plotly_chart(
                build_scorecard_chart(sc),
                width="stretch",
                key=f"{key_prefix}_score_chart",
            )

        st.markdown("#### Dimension Rationale")
        dim_list = [
            ("Problem Urgency (22%)", sc.problem_urgency),
            ("Market Demand (22%)", sc.market_demand),
            ("Competitive Whitespace (14%)", sc.competitive_whitespace),
            ("Differentiation Strength (16%)", sc.differentiation_strength),
            ("Monetization Potential (16%)", sc.monetization_potential),
            ("Execution Feasibility (10%)", sc.execution_feasibility),
        ]
        d_cols = st.columns(2)
        for idx, (title, dim) in enumerate(dim_list):
            with d_cols[idx % 2]:
                with st.container(border=True):
                    st.markdown(f"**{title}** — `{dim.score}/10`")
                    st.write(dim.rationale)
                    if dim.key_evidence:
                        st.caption(f"Evidence: {dim.key_evidence}")

    # --- Tab 2: Competitors ---
    with tabs[1]:
        st.markdown(
            f"#### Competitors Grounded in Retrieved Sources {origin_badge_html('real_source_plus_ai')}",
            unsafe_allow_html=True,
        )
        if not ai.competitors:
            st.warning(
                "No competitors were grounded in the retrieved sources for this run. "
                "Try broadening your keywords or enabling more sources."
            )
        for comp in ai.competitors:
            with st.container(border=True):
                title_line = f"### {comp.name}"
                st.markdown(title_line)
                st.write(comp.summary)
                m1, m2 = st.columns(2)
                with m1:
                    st.markdown(f"**Target customer:** {comp.target_customer or 'Not specified'}")
                    if comp.strengths:
                        st.markdown("**Strengths:** " + " • ".join(comp.strengths))
                with m2:
                    st.markdown(f"**Pricing notes:** {comp.pricing_notes}")
                    if comp.weaknesses:
                        st.markdown("**Weaknesses / gaps:** " + " • ".join(comp.weaknesses))
                if comp.differentiation_opportunity:
                    st.success(f"**Differentiation opportunity:** {comp.differentiation_opportunity}")

                links = []
                if comp.url and comp.url.startswith(("http://", "https://")):
                    links.append(f"[Primary link]({comp.url})")
                for u in comp.evidence_urls:
                    if u != comp.url and u.startswith(("http://", "https://")):
                        links.append(f"[Evidence source]({u})")
                if links:
                    st.markdown(" **|** ".join(links))
                else:
                    st.caption("No direct source URL linked for this entry.")

    # --- Tab 3: Demand Signals ---
    with tabs[2]:
        st.markdown(
            f"#### Customer Pain Points & Demand Signals {origin_badge_html('real_source_plus_ai')}",
            unsafe_allow_html=True,
        )
        if not ai.demand_signals:
            st.warning("No demand signals were extracted from the retrieved sources.")
        for sig in ai.demand_signals:
            with st.container(border=True):
                st.markdown(f"**{sig.theme}** — Severity: `{sig.severity}/5`")
                st.markdown(f"**Pain point:** {sig.pain_point}")
                st.write(sig.evidence_summary)
                valid_urls = [u for u in sig.evidence_urls if u.startswith(("http://", "https://"))]
                if valid_urls:
                    st.markdown(" • ".join(f"[Source {i}]({u})" for i, u in enumerate(valid_urls, 1)))
                else:
                    st.caption("No direct URL linked (interpret as AI synthesis).")

    # --- Tab 4: Revenue Model ---
    with tabs[3]:
        st.markdown(
            f"#### Deterministic Revenue Scenarios {origin_badge_html('calculated_from_assumptions')}",
            unsafe_allow_html=True,
        )
        st.caption(active_revenue.disclaimer)
        st.plotly_chart(
            build_revenue_chart(active_revenue),
            width="stretch",
            key=f"{key_prefix}_rev_chart",
        )

        rev_rows = []
        for s in active_revenue.scenarios:
            rev_rows.append(
                {
                    "Scenario": s.scenario_name,
                    "Customers (Mo 12)": s.customers_month_12,
                    "MRR": fmt_money(s.mrr_usd),
                    "ARR": fmt_money(s.arr_usd),
                    "Monthly Cost": fmt_money(s.monthly_cost_usd),
                    "Monthly Profit": fmt_money(s.monthly_profit_usd),
                    "Annual Profit Est.": fmt_money(s.annual_profit_estimate_usd),
                    "Est. LTV": fmt_money(s.estimated_ltv_usd),
                    "Break-Even Cust.": fmt_int(s.break_even_customers),
                }
            )
        st.dataframe(pd.DataFrame(rev_rows), width="stretch", hide_index=True)

        for s in active_revenue.scenarios:
            if s.notes:
                st.warning(f"**{s.scenario_name} note:** {s.notes}")

        if allow_assumption_edit:
            st.markdown(
                f"##### Adjust Assumptions & Recalculate in Python {origin_badge_html('ai_estimate')}",
                unsafe_allow_html=True,
            )
            a = active_revenue.assumptions
            with st.form(key=f"{key_prefix}_rev_form"):
                c1, c2, c3, c4 = st.columns(4)
                new_price = c1.number_input("Monthly Price ($)", min_value=0.01, max_value=50000.0, value=float(a.monthly_price_usd), step=1.0)
                new_fixed = c2.number_input("Fixed Cost / mo ($)", min_value=0.0, max_value=1000000.0, value=float(a.monthly_fixed_cost_usd), step=10.0)
                new_var = c3.number_input("Var. Cost / Cust. ($)", min_value=0.0, max_value=50000.0, value=float(a.variable_cost_per_customer_usd), step=0.5)
                new_churn = c4.number_input("Monthly Churn (%)", min_value=0.0, max_value=50.0, value=float(a.monthly_churn_rate_pct), step=0.5)

                s1, s2, s3 = st.columns(3)
                new_cons = s1.number_input("Conservative Cust. (Mo 12)", min_value=0, max_value=1000000, value=int(a.conservative_customers_month_12), step=5)
                new_base = s2.number_input("Base Cust. (Mo 12)", min_value=0, max_value=1000000, value=int(a.base_customers_month_12), step=5)
                new_opt = s3.number_input("Optimistic Cust. (Mo 12)", min_value=0, max_value=1000000, value=int(a.optimistic_customers_month_12), step=10)

                b1, b2 = st.columns([1, 1])
                recalc = b1.form_submit_button("Recalculate Scenarios", type="primary", width="stretch")
                save_new = b2.form_submit_button("Save Adjusted Copy to History", width="stretch")

                if recalc or save_new:
                    try:
                        updated_assumptions = RevenueAssumptions(
                            monthly_price_usd=float(new_price),
                            monthly_fixed_cost_usd=float(new_fixed),
                            variable_cost_per_customer_usd=float(new_var),
                            conservative_customers_month_12=int(new_cons),
                            base_customers_month_12=int(new_base),
                            optimistic_customers_month_12=int(new_opt),
                            monthly_churn_rate_pct=float(new_churn),
                            rationale=a.rationale or "User-adjusted planning assumptions.",
                        )
                        updated_estimate = calculate_revenue_estimate(updated_assumptions)
                        st.session_state[override_key] = updated_estimate
                        if save_new:
                            new_copy = record.model_copy(deep=True)
                            new_copy.id = None
                            new_copy.created_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                            new_copy.revenue_estimate = updated_estimate
                            new_copy.ai_analysis.revenue_assumptions = updated_assumptions
                            new_id = db.save_research_run(new_copy, user_id=user_id)
                            st.success(f"Saved adjusted scenario snapshot as Run #{new_id} in Research History!")
                        else:
                            st.success("Recalculated using exact Python Decimal math! Downloads now use updated numbers.")
                        st.rerun()
                    except Exception as exc:  # noqa: BLE001
                        st.error(f"Could not recalculate: {exc}")

            if override_key in st.session_state:
                if st.button("Reset to Original Assumptions", key=f"{key_prefix}_reset_rev"):
                    del st.session_state[override_key]
                    st.rerun()

    # --- Tab 5: MVP, Risks & Experiments ---
    with tabs[4]:
        st.markdown(
            f"#### Action Plan & Risks {origin_badge_html('ai_estimate')}",
            unsafe_allow_html=True,
        )
        m1, m2, m3 = st.columns(3)
        with m1:
            st.markdown("##### Key Risks")
            if ai.key_risks:
                for item in ai.key_risks:
                    st.markdown(f"- {item}")
            else:
                st.caption("No risks listed.")
        with m2:
            st.markdown("##### Recommended MVP Features")
            if ai.recommended_mvp_features:
                for item in ai.recommended_mvp_features:
                    st.markdown(f"- {item}")
            else:
                st.caption("No MVP features listed.")
        with m3:
            st.markdown("##### Validation Experiments")
            if ai.validation_experiments:
                for item in ai.validation_experiments:
                    st.markdown(f"- {item}")
            else:
                st.caption("No validation experiments listed.")

    # --- Tab 6: Live Sources ---
    with tabs[5]:
        st.markdown(
            f"#### Source Fetch Status {origin_badge_html('real_source')}",
            unsafe_allow_html=True,
        )
        render_source_status_summary(record)

        st.markdown(
            f"#### Retrieved Evidence ({len(record.sources)} unique URLs) {origin_badge_html('real_source')}",
            unsafe_allow_html=True,
        )
        if not record.sources:
            st.warning("No live sources were retrieved during this run.")
        else:
            src_rows = [
                {
                    "Source": s.source_type.title(),
                    "Title": s.title,
                    "URL": s.url,
                    "Published": s.published_at or "Unknown",
                    "Retrieved (UTC)": s.retrieved_at,
                    "Snippet": s.snippet,
                }
                for s in record.sources
            ]
            st.dataframe(
                pd.DataFrame(src_rows),
                width="stretch",
                hide_index=True,
                column_config={
                    "URL": st.column_config.LinkColumn("Source Link", display_text="Open link"),
                },
            )
