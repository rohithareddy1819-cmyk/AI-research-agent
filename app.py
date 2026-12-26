"""Main Streamlit web interface for AI Startup Research & Validation Agent.

Run locally with:
    .\\.venv\\Scripts\\streamlit.exe run app.py

Architecture:
- `app.py` handles navigation, forms, session state, and progress feedback.
- `ui_components.py` handles reusable charts, cards, and report rendering.
- All real research, AI calls, Decimal math, SQLite storage, and PDF/Excel
  exports reuse the tested Phase 1–5 modules directly (zero duplication).
"""

from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st
from pydantic import ValidationError

import database as db
from ai_engine import AIEngineError, analyze_startup_research, discover_startup_ideas
from auth import AuthUser, render_sidebar_user_card, require_google_auth
from config import get_gemini_key_status, get_gemini_model
from models import (
    IdeaDiscoveryInput,
    ResearchInput,
    ResearchRunRecord,
    SourceType,
)
from research.collector import collect_all_research
from revenue import calculate_revenue_estimate
from ui_components import (
    esc,
    inject_custom_css,
    origin_badge_html,
    render_report_view,
)

PAGE_VALIDATE = "Validate a Startup Idea"
PAGE_DISCOVER = "Discover Startup Ideas"
PAGE_HISTORY = "Research History"
ALL_PAGES = (PAGE_VALIDATE, PAGE_DISCOVER, PAGE_HISTORY)

PRICING_OPTIONS = ("subscription", "one_time", "freemium", "marketplace", "usage_based", "ads")
SKILL_OPTIONS = ("beginner", "intermediate", "advanced")
VERDICT_FILTERS = (
    "All Verdicts",
    "Strong Opportunity",
    "Promising - Validate Further",
    "High Risk - Pivot Recommended",
    "Weak Signal",
)


def _init_session_state() -> None:
    """Initialize Streamlit session state keys once per browser session.

    Why session state?
    Streamlit re-runs `app.py` from top to bottom on every click. `st.session_state`
    acts like a short-term memory notepad so your current report, discovered ideas,
    selected page, and pre-filled form values survive every click without re-calling Gemini.
    """
    defaults: dict[str, object] = {
        "current_page": PAGE_VALIDATE,
        "auth_user_id": None,
        "active_run_record": None,
        "last_idea_output": None,
        "last_idea_request": None,
        "last_idea_session_id": None,
        "pending_prefill": None,
        "opened_history_run": None,
        "opened_idea_session": None,
        "pending_delete_run_id": None,
        "pending_delete_idea_id": None,
        # Widget-backed validation form defaults
        "val_idea": "",
        "val_audience": "",
        "val_region": "Global",
        "val_pricing_model": "subscription",
        "val_price": 19.0,
        "val_budget": 500.0,
        "val_notes": "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _apply_pending_prefill() -> None:
    """Safely push a selected Idea Discovery item into the validation form state.

    This runs BEFORE the validation form widgets are created so Streamlit never
    raises a state modification error.
    """
    prefill = st.session_state.get("pending_prefill")
    if not prefill:
        return

    st.session_state["val_idea"] = prefill["startup_idea"]
    st.session_state["val_audience"] = prefill["target_audience"]
    st.session_state["val_budget"] = float(prefill["budget_usd"])
    st.session_state["val_pricing_model"] = prefill.get("pricing_model", "subscription")
    st.session_state["val_notes"] = prefill["notes"]
    st.session_state["pending_prefill"] = None


def _send_idea_to_validation(
    title: str,
    one_liner: str,
    target_audience: str,
    problem_solved: str,
    monetization: str,
    first_mvp_step: str,
    budget_usd: float,
) -> None:
    """Store selected idea details and navigate straight to Page 1."""
    idea_text = f"{title}: {one_liner}" if one_liner else title
    idea_text = idea_text[:295]

    notes = (
        f"Imported from Idea Discovery.\n"
        f"Problem solved: {problem_solved}\n"
        f"Suggested monetization: {monetization}\n"
        f"First MVP step: {first_mvp_step}"
    )

    inferred_pricing = "subscription"
    lower_mon = (monetization or "").lower()
    if "one-time" in lower_mon or "one time" in lower_mon:
        inferred_pricing = "one_time"
    elif "freemium" in lower_mon:
        inferred_pricing = "freemium"
    elif "marketplace" in lower_mon or "commission" in lower_mon:
        inferred_pricing = "marketplace"
    elif "usage" in lower_mon or "pay-per" in lower_mon:
        inferred_pricing = "usage_based"
    elif "ad" in lower_mon and "add" not in lower_mon:
        inferred_pricing = "ads"

    st.session_state["pending_prefill"] = {
        "startup_idea": idea_text,
        "target_audience": target_audience[:195],
        "budget_usd": max(0.0, float(budget_usd)),
        "pricing_model": inferred_pricing,
        "notes": notes[:990],
    }
    st.session_state["current_page"] = PAGE_VALIDATE
    st.session_state["active_run_record"] = None
    st.rerun()


def _format_validation_errors(exc: ValidationError) -> str:
    """Convert Pydantic validation errors into friendly bullet-point hints."""
    lines = []
    for err in exc.errors():
        field = ".".join(str(p) for p in err.get("loc", ())).replace("_", " ").title()
        msg = err.get("msg", "Invalid value")
        lines.append(f"- **{field}:** {msg}")
    return "\n".join(lines)


def _sync_user_session(user: AuthUser) -> None:
    """Clear cached reports/ideas whenever a different Google user signs in."""
    prev_uid = st.session_state.get("auth_user_id")
    if prev_uid != user.user_id:
        for key in (
            "active_run_record",
            "last_idea_output",
            "last_idea_request",
            "last_idea_session_id",
            "pending_prefill",
            "opened_history_run",
            "opened_idea_session",
            "pending_delete_run_id",
            "pending_delete_idea_id",
            "active_run_adjusted_revenue",
        ):
            st.session_state[key] = None
        st.session_state["auth_user_id"] = user.user_id
        st.session_state["current_page"] = PAGE_VALIDATE
    db.upsert_user(
        user_id=user.user_id,
        email=user.email,
        name=user.name,
        picture=user.picture,
    )


def _render_sidebar(user: AuthUser) -> str:
    """Render branding, user profile, navigation buttons, and live API/DB status."""
    with st.sidebar:
        st.markdown('<div class="sidebar-brand">🚀 Startup Research Agent</div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="sidebar-sub">Real evidence • Gemini AI • Decimal math</div>',
            unsafe_allow_html=True,
        )

        # Signed-in Google account badge + Sign out button
        render_sidebar_user_card(user)
        st.divider()

        # Primary navigation buttons (replaces plain radio circles)
        st.markdown('<div class="sidebar-nav-label">Menu</div>', unsafe_allow_html=True)
        nav_items: tuple[tuple[str, str, str], ...] = (
            (PAGE_VALIDATE, ":material/fact_check:", "nav_btn_validate"),
            (PAGE_DISCOVER, ":material/lightbulb:", "nav_btn_discover"),
            (PAGE_HISTORY, ":material/history:", "nav_btn_history"),
        )
        current_page = st.session_state["current_page"]
        for page_name, icon_name, btn_key in nav_items:
            is_active = current_page == page_name
            if st.button(
                page_name,
                key=btn_key,
                icon=icon_name,
                type="primary" if is_active else "secondary",
                width="stretch",
            ):
                if not is_active:
                    st.session_state["current_page"] = page_name
                    st.rerun()

        st.divider()

        # Gemini API Status (NEVER displays key text!)
        st.markdown("**System Status**")
        key_status = get_gemini_key_status()
        model_name = get_gemini_model()
        if key_status["configured"]:
            st.success(f"Gemini API: Key Configured\n\nModel: `{model_name}`")
        else:
            st.error("Gemini API: Key Missing\n\nAdd `GEMINI_API_KEY` to `.env`.")

        # Database Status & Live Counts (scoped to signed-in user!)
        try:
            counts = db.count_records(user_id=user.user_id)
            st.caption("SQLite DB: Connected (`data/research_history.db`)")
            c1, c2 = st.columns(2)
            c1.metric("My Runs", counts["research_runs"])
            c2.metric("My Ideas", counts["idea_sessions"])
            st.caption(f"My indexed source URLs: **{counts['research_sources']}**")
        except Exception as exc:  # noqa: BLE001
            st.error(f"Database issue: {exc}")

        st.divider()
        st.markdown("**Data Origin Legend**")
        st.markdown(
            f"{origin_badge_html('real_source')} Live web/API URLs<br>"
            f"{origin_badge_html('ai_estimate')} Gemini analysis<br>"
            f"{origin_badge_html('calculated_from_assumptions')} Python Decimal math",
            unsafe_allow_html=True,
        )

    return st.session_state["current_page"]


def _page_validate_startup_idea(user: AuthUser) -> None:
    """Page 1: Full live research -> Gemini analysis -> Decimal math -> DB save -> export."""
    _apply_pending_prefill()

    st.markdown(
        """
        <div class="hero-card">
            <h1>Validate a Startup Idea</h1>
            <p>Gather live evidence from DuckDuckGo, Hacker News, GitHub, and Wikipedia — then synthesize
            competitors, demand signals, validation score, and transparent Decimal revenue projections.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if st.session_state.get("val_notes", "").startswith("Imported from Idea Discovery."):
        st.info("Idea details were pre-filled from **Discover Startup Ideas**. Review and click **Run Live Research & Validation**.")

    with st.form("validate_idea_form"):
        startup_idea = st.text_input(
            "Startup Idea *",
            key="val_idea",
            placeholder="e.g., AI invoice reminder assistant for freelancers",
            help="Describe the product and who it helps in one clear sentence (5–300 characters).",
        )

        col1, col2 = st.columns(2)
        target_audience = col1.text_input(
            "Target Audience *",
            key="val_audience",
            placeholder="e.g., Freelance designers and developers",
        )
        target_region = col2.text_input(
            "Target Region",
            key="val_region",
            placeholder="e.g., Global, India, US, Europe",
        )

        c3, c4, c5 = st.columns(3)
        pricing_model = c3.selectbox(
            "Pricing Model",
            options=PRICING_OPTIONS,
            key="val_pricing_model",
        )
        estimated_price = c4.number_input(
            "Target Monthly Price (USD) *",
            min_value=0.01,
            max_value=50000.0,
            key="val_price",
            step=1.0,
        )
        budget_usd = c5.number_input(
            "Starting Budget (USD)",
            min_value=0.0,
            max_value=10_000_000.0,
            key="val_budget",
            step=100.0,
        )

        notes = st.text_area(
            "Extra Notes (optional)",
            key="val_notes",
            height=90,
            placeholder="Constraints, unfair advantages, specific competitors, or goals...",
        )

        st.markdown("**Live Research Sources (free, no extra keys needed):**")
        sc1, sc2, sc3, sc4, sc5 = st.columns([1, 1, 1, 1, 1.2])
        use_ddg = sc1.checkbox("DuckDuckGo", value=True)
        use_hn = sc2.checkbox("Hacker News", value=True)
        use_gh = sc3.checkbox("GitHub", value=True)
        use_wiki = sc4.checkbox("Wikipedia", value=True)
        max_per_source = sc5.slider("Max per source", min_value=3, max_value=8, value=5)

        submitted = st.form_submit_button(
            "Run Live Research & Validation",
            type="primary",
            width="stretch",
        )

    if submitted:
        enabled_sources: list[SourceType] = []
        if use_ddg:
            enabled_sources.append("duckduckgo")
        if use_hn:
            enabled_sources.append("hackernews")
        if use_gh:
            enabled_sources.append("github")
        if use_wiki:
            enabled_sources.append("wikipedia")

        if not enabled_sources:
            st.error("Please select at least one live research source before running.")
            return

        if not get_gemini_key_status()["configured"]:
            st.error(
                "Gemini API key is not configured yet. Add `GEMINI_API_KEY=...` to your local `.env` file and restart the app."
            )
            return

        try:
            validated_input = ResearchInput(
                startup_idea=startup_idea,
                target_audience=target_audience,
                target_region=target_region,
                pricing_model=pricing_model,
                estimated_monthly_price_usd=float(estimated_price),
                budget_usd=float(budget_usd),
                notes=notes,
            )
        except ValidationError as exc:
            st.error("Please fix the following input issue(s):\n" + _format_validation_errors(exc))
            return

        # Clear any stale adjusted revenue override from a prior run.
        st.session_state.pop("active_run_adjusted_revenue", None)

        progress_bar = st.progress(0, text="Starting live research collectors...")
        with st.status("Running end-to-end startup research & validation...", expanded=True) as status_box:
            def on_progress(source_type: SourceType, idx: int, total: int, fetch_status) -> None:
                if fetch_status is None:
                    progress_bar.progress((idx - 1) / (total + 2), text=f"Querying {source_type.title()} ({idx}/{total})...")
                else:
                    if fetch_status.ok:
                        status_box.write(
                            f"**{source_type.title()}:** Retrieved {fetch_status.items_found} item(s) in {fetch_status.elapsed_seconds}s."
                        )
                    else:
                        status_box.write(
                            f"**{source_type.title()}:** Unavailable — {fetch_status.error_message}"
                        )
                    progress_bar.progress(idx / (total + 2), text=f"Finished {source_type.title()} ({idx}/{total})")

            sources, statuses = collect_all_research(
                validated_input,
                enabled_sources=tuple(enabled_sources),
                max_per_source=max_per_source,
                polite_delay_seconds=0.4,
                progress_callback=on_progress,
            )

            status_box.write(f"Collected **{len(sources)}** unique live source item(s). Sending evidence to Gemini for grounded analysis...")
            progress_bar.progress(0.78, text="Analyzing real evidence with Gemini AI...")

            try:
                ai_analysis = analyze_startup_research(validated_input, sources, statuses)
            except AIEngineError as exc:
                status_box.update(label="AI analysis could not complete", state="error")
                progress_bar.empty()
                st.error(str(exc))
                return

            progress_bar.progress(0.92, text="Calculating revenue scenarios with exact Python Decimal math...")
            revenue_estimate = calculate_revenue_estimate(ai_analysis.revenue_assumptions)

            record = ResearchRunRecord(
                input_data=validated_input,
                sources=sources,
                source_statuses=statuses,
                ai_analysis=ai_analysis,
                revenue_estimate=revenue_estimate,
            )

            try:
                saved_id = db.save_research_run(record, user_id=user.user_id)
                status_box.write(f"Saved complete report to SQLite Research History as **Run #{saved_id}**.")
            except Exception as exc:  # noqa: BLE001
                status_box.write(f"Warning: Report generated, but saving to SQLite failed: {exc}")

            progress_bar.progress(1.0, text="Research & validation complete!")
            status_box.update(label="Validation complete!", state="complete", expanded=False)

        st.session_state["active_run_record"] = record
        st.success("Research complete! Explore the report tabs below or download your PDF / Excel report.")

    # Always render from session state so button clicks & downloads NEVER re-run Gemini!
    active_record: ResearchRunRecord | None = st.session_state.get("active_run_record")
    if active_record is not None:
        st.divider()
        render_report_view(
            active_record,
            key_prefix="active_run",
            allow_assumption_edit=True,
            user_id=user.user_id,
        )
    else:
        st.markdown(
            """
            <div class="info-card">
                <strong>Ready when you are.</strong> Enter a startup idea above (or pick one from
                <em>Discover Startup Ideas</em>) and click <strong>Run Live Research &amp; Validation</strong>.
                Completed reports are saved automatically to your local SQLite history and can be exported to PDF or Excel.
            </div>
            """,
            unsafe_allow_html=True,
        )


def _page_discover_ideas(user: AuthUser) -> None:
    """Page 2: Gemini-powered Idea Discovery with SQLite save & 1-click transfer."""
    st.markdown(
        """
        <div class="hero-card">
            <h1>Discover Startup Ideas</h1>
            <p>Generate practical, beginner-friendly startup concepts tailored to your interests, skills,
            and budget — then send any idea straight into live validation with one click.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.form("discover_ideas_form"):
        c1, c2 = st.columns(2)
        industry = c1.text_input(
            "Industry or Interest *",
            placeholder="e.g., Freelance finance, study tools, local fitness studios",
        )
        audience = c2.text_input(
            "Target Audience *",
            value="Small businesses",
            placeholder="e.g., Independent designers, college students",
        )

        c3, c4, c5 = st.columns(3)
        skill_level = c3.selectbox("Builder Skill Level", options=SKILL_OPTIONS, index=0)
        budget = c4.number_input("Starting Budget (USD)", min_value=0.0, max_value=1_000_000.0, value=500.0, step=100.0)
        num_ideas = c5.slider("Number of Ideas", min_value=3, max_value=10, value=5)

        submitted = st.form_submit_button("Generate Startup Ideas", type="primary", width="stretch")

    if submitted:
        if not get_gemini_key_status()["configured"]:
            st.error("Gemini API key is missing. Add `GEMINI_API_KEY` to `.env` before generating ideas.")
            return

        try:
            req = IdeaDiscoveryInput(
                industry_or_interest=industry,
                target_audience=audience,
                skill_level=skill_level,
                budget_usd=float(budget),
                num_ideas=int(num_ideas),
            )
        except ValidationError as exc:
            st.error("Please fix the following input issue(s):\n" + _format_validation_errors(exc))
            return

        with st.spinner("Generating practical startup ideas with Gemini..."):
            try:
                output = discover_startup_ideas(req)
                session_id = db.save_idea_session(req, output, user_id=user.user_id)
                st.session_state["last_idea_request"] = req
                st.session_state["last_idea_output"] = output
                st.session_state["last_idea_session_id"] = session_id
                st.success(f"Generated {len(output.ideas)} ideas and saved as Idea Session #{session_id}!")
            except AIEngineError as exc:
                st.error(str(exc))
                return
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not save or complete idea discovery: {exc}")
                return

    last_output = st.session_state.get("last_idea_output")
    last_req = st.session_state.get("last_idea_request")
    if last_output is None or last_req is None:
        st.markdown(
            """
            <div class="info-card">
                <strong>No ideas generated in this session yet.</strong> Fill in an industry or interest above
                to brainstorm practical opportunities tailored to your budget and experience.
            </div>
            """,
            unsafe_allow_html=True,
        )
        return

    st.markdown(
        f"#### Brainstorm Summary {origin_badge_html('ai_estimate')}",
        unsafe_allow_html=True,
    )
    st.write(last_output.industry_summary)
    st.caption(
        "All generated ideas are AI-assisted starting points. Click **Validate This Idea →** on any card "
        "to test it against live web sources, Hacker News, GitHub, and Wikipedia."
    )

    for idx, idea in enumerate(last_output.ideas, start=1):
        with st.container(border=True):
            top_l, top_r = st.columns([3.4, 1.1])
            with top_l:
                st.markdown(f"### {idx}. {idea.title}")
                st.write(idea.one_liner)
            with top_r:
                st.caption(f"Difficulty: **{idea.difficulty}**")
                if st.button(
                    "Validate This Idea →",
                    key=f"discover_val_btn_{idx}",
                    type="primary",
                    width="stretch",
                ):
                    _send_idea_to_validation(
                        title=idea.title,
                        one_liner=idea.one_liner,
                        target_audience=idea.target_audience,
                        problem_solved=idea.problem_solved,
                        monetization=idea.suggested_monetization,
                        first_mvp_step=idea.first_mvp_step,
                        budget_usd=last_req.budget_usd,
                    )

            d1, d2 = st.columns(2)
            with d1:
                st.markdown(f"**Target audience:** {idea.target_audience}")
                st.markdown(f"**Problem solved:** {idea.problem_solved}")
                st.markdown(f"**Why now:** {idea.why_now}")
            with d2:
                st.markdown(f"**Suggested monetization:** {idea.suggested_monetization}")
                st.markdown(f"**First MVP step (this week):** {idea.first_mvp_step}")


def _page_research_history(user: AuthUser) -> None:
    """Page 3: Search, filter, reopen reports/downloads, and safely delete history."""
    st.markdown(
        """
        <div class="hero-card">
            <h1>Research History</h1>
            <p>Browse every saved startup validation and idea brainstorm stored locally in SQLite.
            Search, reopen complete reports, download PDF/Excel anytime, or delete safely with confirmation.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    tab_runs, tab_ideas = st.tabs(["Saved Research Runs", "Saved Idea Sessions"])

    # Offer one-time import if pre-auth local records exist.
    legacy_counts = db.count_legacy_records()
    if legacy_counts["research_runs"] > 0 or legacy_counts["idea_sessions"] > 0:
        st.info(
            f"Found **{legacy_counts['research_runs']}** research run(s) and "
            f"**{legacy_counts['idea_sessions']}** idea session(s) created before Google Sign-In was enabled."
        )
        if st.button("Claim Previous Local Records into My Account", key="btn_claim_legacy"):
            claimed = db.claim_legacy_records(user.user_id)
            st.success(
                f"Moved {claimed['research_runs']} research run(s) and "
                f"{claimed['idea_sessions']} idea session(s) into your private account!"
            )
            st.rerun()

    # --- Tab 1: Saved Research Runs ---
    with tab_runs:
        f1, f2, f3 = st.columns([2, 1.2, 1.2])
        query = f1.text_input("Search by idea, audience, or region", placeholder="e.g., invoice, freelancers, India")
        verdict_choice = f2.selectbox("Verdict filter", options=VERDICT_FILTERS)
        min_score = f3.slider("Minimum score", min_value=0, max_value=100, value=0, step=5)

        verdict_arg = None if verdict_choice == "All Verdicts" else verdict_choice
        runs = db.search_research_runs(
            query=query,
            verdict=verdict_arg,
            min_score=float(min_score),
            limit=100,
            user_id=user.user_id,
        )

        if not runs:
            st.markdown(
                """
                <div class="info-card">
                    <strong>No matching research runs found.</strong> Run your first validation on the
                    <em>Validate a Startup Idea</em> page, or clear your search filters above.
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("Go to Validate a Startup Idea →", key="hist_empty_goto_val"):
                st.session_state["current_page"] = PAGE_VALIDATE
                st.rerun()
        else:
            st.caption(f"Showing **{len(runs)}** saved research run(s).")
            for row in runs:
                rid = int(row["id"])
                with st.container(border=True):
                    c1, c2, c3, c4 = st.columns([3.0, 1.0, 0.9, 0.9])
                    with c1:
                        st.markdown(f"**#{rid} — {esc(row['startup_idea'])}**", unsafe_allow_html=True)
                        st.caption(
                            f"Audience: {row['target_audience']}  •  Region: {row['target_region']}  •  "
                            f"Sources: {row['source_count']}  •  UTC: `{row['created_at']}`"
                        )
                    with c2:
                        st.markdown(f"**{float(row['overall_score']):.1f} / 100**")
                        st.caption(str(row["verdict"]))
                    with c3:
                        if st.button("Open Report", key=f"open_run_{rid}", width="stretch"):
                            loaded = db.load_research_run(rid, user_id=user.user_id)
                            if loaded is None:
                                st.error(f"Run #{rid} could not be found (it may have been deleted).")
                            else:
                                st.session_state["opened_history_run"] = loaded
                                st.session_state.pop(f"history_run_{rid}_adjusted_revenue", None)
                                st.rerun()
                    with c4:
                        if st.button("Delete", key=f"ask_del_run_{rid}", width="stretch"):
                            st.session_state["pending_delete_run_id"] = rid
                            st.rerun()

                    # Two-step safe delete confirmation
                    if st.session_state.get("pending_delete_run_id") == rid:
                        st.warning(f"Confirm permanent deletion of **Run #{rid}** and all its saved source URLs?")
                        dc1, dc2, _ = st.columns([1, 1, 2])
                        if dc1.button("Confirm Delete", key=f"confirm_del_run_{rid}", type="primary", width="stretch"):
                            deleted = db.delete_research_run(rid, confirm=True, user_id=user.user_id)
                            st.session_state["pending_delete_run_id"] = None
                            opened = st.session_state.get("opened_history_run")
                            if opened is not None and opened.id == rid:
                                st.session_state["opened_history_run"] = None
                            if deleted:
                                st.success(f"Deleted Run #{rid}.")
                            else:
                                st.info(f"Run #{rid} was already removed.")
                            st.rerun()
                        if dc2.button("Cancel", key=f"cancel_del_run_{rid}", width="stretch"):
                            st.session_state["pending_delete_run_id"] = None
                            st.rerun()

        opened_run: ResearchRunRecord | None = st.session_state.get("opened_history_run")
        if opened_run is not None:
            st.divider()
            h1, h2 = st.columns([4, 1])
            h1.markdown(f"### Opened Report — Run #{opened_run.id}")
            if h2.button("Close Report", key="close_opened_run", width="stretch"):
                st.session_state["opened_history_run"] = None
                st.rerun()
            render_report_view(
                opened_run,
                key_prefix=f"history_run_{opened_run.id}",
                allow_assumption_edit=True,
                user_id=user.user_id,
            )

    # --- Tab 2: Saved Idea Sessions ---
    with tab_ideas:
        sessions = db.list_idea_sessions(limit=100, user_id=user.user_id)
        if not sessions:
            st.markdown(
                """
                <div class="info-card">
                    <strong>No saved idea discovery sessions yet.</strong> Visit <em>Discover Startup Ideas</em>
                    to generate and automatically save your first brainstorm session.
                </div>
                """,
                unsafe_allow_html=True,
            )
            if st.button("Go to Discover Startup Ideas →", key="hist_empty_goto_ideas"):
                st.session_state["current_page"] = PAGE_DISCOVER
                st.rerun()
        else:
            st.caption(f"Showing **{len(sessions)}** saved idea session(s).")
            for sess in sessions:
                sid = int(sess["id"])
                with st.container(border=True):
                    ic1, ic2, ic3 = st.columns([3.4, 0.9, 0.9])
                    with ic1:
                        st.markdown(f"**Session #{sid} — {esc(sess['industry_or_interest'])}**", unsafe_allow_html=True)
                        st.caption(
                            f"Audience: {sess['target_audience']}  •  Skill: {sess['skill_level']}  •  "
                            f"Budget: ${float(sess['budget_usd']):,.0f}  •  Ideas: {sess['idea_count']}  •  "
                            f"UTC: `{sess['created_at']}`"
                        )
                    with ic2:
                        if st.button("View Ideas", key=f"open_idea_sess_{sid}", width="stretch"):
                            loaded_sess = db.load_idea_session(sid, user_id=user.user_id)
                            if loaded_sess is None:
                                st.error(f"Session #{sid} was not found.")
                            else:
                                st.session_state["opened_idea_session"] = loaded_sess
                                st.rerun()
                    with ic3:
                        if st.button("Delete", key=f"ask_del_idea_{sid}", width="stretch"):
                            st.session_state["pending_delete_idea_id"] = sid
                            st.rerun()

                    if st.session_state.get("pending_delete_idea_id") == sid:
                        st.warning(f"Confirm permanent deletion of **Idea Session #{sid}**?")
                        dc1, dc2, _ = st.columns([1, 1, 2])
                        if dc1.button("Confirm Delete", key=f"confirm_del_idea_{sid}", type="primary", width="stretch"):
                            deleted = db.delete_idea_session(sid, confirm=True, user_id=user.user_id)
                            st.session_state["pending_delete_idea_id"] = None
                            opened_s = st.session_state.get("opened_idea_session")
                            if opened_s is not None and opened_s["id"] == sid:
                                st.session_state["opened_idea_session"] = None
                            if deleted:
                                st.success(f"Deleted Idea Session #{sid}.")
                            st.rerun()
                        if dc2.button("Cancel", key=f"cancel_del_idea_{sid}", width="stretch"):
                            st.session_state["pending_delete_idea_id"] = None
                            st.rerun()

            opened_sess = st.session_state.get("opened_idea_session")
            if opened_sess is not None:
                st.divider()
                req = opened_sess["request"]
                out = opened_sess["output"]
                sh1, sh2 = st.columns([4, 1])
                sh1.markdown(f"### Idea Session #{opened_sess['id']} — {req.industry_or_interest}")
                if sh2.button("Close Ideas", key="close_opened_idea_sess", width="stretch"):
                    st.session_state["opened_idea_session"] = None
                    st.rerun()

                st.write(out.industry_summary)
                for idx, idea in enumerate(out.ideas, start=1):
                    with st.container(border=True):
                        tl, tr = st.columns([3.4, 1.1])
                        with tl:
                            st.markdown(f"**{idx}. {idea.title}** — {idea.one_liner}")
                            st.caption(
                                f"Problem: {idea.problem_solved} | Monetization: {idea.suggested_monetization} | "
                                f"Difficulty: {idea.difficulty}"
                            )
                        with tr:
                            if st.button(
                                "Validate This Idea →",
                                key=f"hist_idea_val_{opened_sess['id']}_{idx}",
                                type="primary",
                                width="stretch",
                            ):
                                _send_idea_to_validation(
                                    title=idea.title,
                                    one_liner=idea.one_liner,
                                    target_audience=idea.target_audience,
                                    problem_solved=idea.problem_solved,
                                    monetization=idea.suggested_monetization,
                                    first_mvp_step=idea.first_mvp_step,
                                    budget_usd=req.budget_usd,
                                )


def main() -> None:
    st.set_page_config(
        page_title="AI Startup Research & Validation Agent",
        page_icon="🚀",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    inject_custom_css()
    _init_session_state()

    # Ensure database schema exists & migrates safely without overwriting data.
    try:
        db.init_db()
    except Exception as exc:  # noqa: BLE001
        st.error(
            f"Could not initialize the local SQLite database (`data/research_history.db`): {exc}. "
            "Check that the folder is writable and the file is not locked by another program."
        )
        st.stop()

    # Enforce Google Sign-In before rendering ANY page or user data.
    user = require_google_auth()
    _sync_user_session(user)

    page = _render_sidebar(user)
    if page == PAGE_VALIDATE:
        _page_validate_startup_idea(user)
    elif page == PAGE_DISCOVER:
        _page_discover_ideas(user)
    else:
        _page_research_history(user)


if __name__ == "__main__":
    main()
