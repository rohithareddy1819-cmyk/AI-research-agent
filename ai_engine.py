"""Gemini AI analysis engine with strict Pydantic validation and URL grounding.

Key safety & honesty guarantees:
1. API keys are loaded strictly through `config.py` and never logged/exposed.
2. Gemini returns structured JSON validated locally by Pydantic models.
3. Every competitor/demand URL is checked against the REAL Phase 2 sources.
   Any URL not present in the collected Phase 2 evidence is removed automatically.
4. Financial calculations NEVER happen inside Gemini — Gemini only proposes
   explicit assumptions, and `revenue.py` computes every dollar with Decimal math.
5. Overall validation score (0-100) and verdict are computed deterministically
   in Python from the 6 dimension scores.
6. Explicit uncertainty notes are added whenever source evidence is thin.
"""

from __future__ import annotations

import json
import time
from typing import TypeVar

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from config import get_gemini_api_key, get_gemini_model
from models import (
    AIAnalysisOutput,
    IdeaDiscoveryInput,
    IdeaDiscoveryOutput,
    ResearchInput,
    SourceEvidence,
    SourceFetchStatus,
)
from research import normalize_url
from revenue import calculate_weighted_validation_score

TModel = TypeVar("TModel", bound=BaseModel)


class AIEngineError(RuntimeError):
    """Friendly, safe error raised when Gemini analysis cannot complete."""


def _sanitize_error_message(message: str, api_key: str) -> str:
    """Ensure an API key never leaks inside an error message."""
    cleaned = message or "Unknown AI engine error."
    if api_key and api_key in cleaned:
        cleaned = cleaned.replace(api_key, "[REDACTED_KEY]")
    return cleaned


def _friendly_api_error(exc: Exception, api_key: str, model_name: str) -> str:
    """Translate raw SDK/HTTP errors into clear beginner-friendly explanations."""
    raw = _sanitize_error_message(str(exc), api_key)
    lower = raw.lower()

    if "429" in lower or "resource_exhausted" in lower or "quota" in lower or "rate limit" in lower:
        return (
            "Gemini API rate limit or free-tier quota reached. "
            "Wait 30-60 seconds and try again."
        )
    if "503" in lower or "unavailable" in lower or "high demand" in lower:
        return (
            "Gemini API is temporarily busy (503 high demand on Google's servers). "
            "Wait a few seconds and retry."
        )
    if "401" in lower or "api_key_invalid" in lower or "invalid api key" in lower:
        return (
            "Gemini API key appears invalid. Double-check GEMINI_API_KEY inside your local .env file."
        )
    if "403" in lower or "permission" in lower or "forbidden" in lower:
        return (
            "Gemini API request was denied (403 Forbidden). Verify your key is active "
            "and allowed to call the Gemini API."
        )
    if "404" in lower or "not_found" in lower:
        return (
            f"Gemini model '{model_name}' was not found or is unavailable for your key. "
            "Check GEMINI_MODEL in config.py or .env."
        )
    if "timeout" in lower or "timed out" in lower or "connection" in lower:
        return "Could not reach Gemini API due to a network issue or timeout. Please retry."
    return f"Gemini API error: {raw[:300]}"


def _extract_json_text(raw_text: str) -> str:
    """Extract a clean JSON object string, stripping optional markdown code fences."""
    text = (raw_text or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def _call_gemini_for_model(
    prompt: str,
    target_model: type[TModel],
    max_retries: int = 2,
    temperature: float = 0.2,
    _client: genai.Client | None = None,
) -> tuple[TModel, str]:
    """Send a prompt to Gemini, enforce JSON output, and validate via Pydantic."""
    api_key = get_gemini_api_key()
    model_name = get_gemini_model()

    if not api_key and _client is None:
        raise AIEngineError(
            "GEMINI_API_KEY is missing. Add your key to the local .env file before running AI analysis."
        )

    client = _client if _client is not None else genai.Client(api_key=api_key)
    last_error = ""

    for attempt in range(max_retries + 1):
        try:
            config = types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=temperature,
            )
            prompt_to_send = prompt
            if attempt > 0 and last_error:
                prompt_to_send = (
                    f"{prompt}\n\n"
                    f"IMPORTANT RETRY NOTE: Your previous reply failed validation ({last_error}). "
                    "Return ONLY a valid JSON object that strictly matches the required keys and types."
                )

            response = client.models.generate_content(
                model=model_name,
                contents=prompt_to_send,
                config=config,
            )
            raw_text = (response.text or "").strip()
            if not raw_text:
                raise ValueError("Gemini returned an empty response.")

            json_text = _extract_json_text(raw_text)
            # Parse JSON explicitly first so malformed syntax produces a clear error.
            parsed_dict = json.loads(json_text)
            validated = target_model.model_validate(parsed_dict)
            return validated, model_name

        except (json.JSONDecodeError, ValidationError, ValueError) as exc:
            last_error = f"Invalid structured JSON: {exc}"
            if attempt < max_retries:
                time.sleep(0.8 * (attempt + 1))
                continue
            raise AIEngineError(
                f"Gemini response did not match the required format after {max_retries + 1} attempts: "
                f"{str(exc)[:300]}"
            ) from exc

        except Exception as exc:  # noqa: BLE001
            friendly = _friendly_api_error(exc, api_key, model_name)
            last_error = friendly
            raw_lower = str(exc).lower()
            is_retryable = any(
                token in raw_lower
                for token in ("429", "500", "502", "503", "504", "timeout", "temporarily", "unavailable")
            )
            if is_retryable and attempt < max_retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise AIEngineError(friendly) from exc

    raise AIEngineError(last_error or "Gemini analysis failed unexpectedly.")


def _format_sources_for_prompt(sources: list[SourceEvidence]) -> str:
    """Format real Phase 2 sources clearly for grounded Gemini prompting."""
    if not sources:
        return "NO LIVE SOURCES WERE RETRIEVED."

    lines: list[str] = []
    for idx, src in enumerate(sources[:30], start=1):
        pub = f" | published: {src.published_at}" if src.published_at else ""
        lines.append(
            f"[S{idx}] source={src.source_type} | title={src.title} | url={src.url}{pub}\n"
            f"     snippet={src.snippet}"
        )
    return "\n".join(lines)


def _filter_grounded_urls(
    analysis: AIAnalysisOutput,
    collected_sources: list[SourceEvidence],
) -> int:
    """Remove any URL in Gemini's output that was NOT in the collected Phase 2 sources.

    Returns the number of unverified URLs removed.
    """
    allowed_map: dict[str, str] = {}
    for src in collected_sources:
        norm = normalize_url(src.url)
        if norm:
            allowed_map[norm] = src.url

    removed_count = 0

    for comp in analysis.competitors:
        if comp.url:
            norm = normalize_url(comp.url)
            if norm in allowed_map:
                comp.url = allowed_map[norm]
            else:
                comp.url = ""
                removed_count += 1

        clean_ev: list[str] = []
        for u in comp.evidence_urls:
            norm = normalize_url(u)
            if norm in allowed_map:
                canonical = allowed_map[norm]
                if canonical not in clean_ev:
                    clean_ev.append(canonical)
            else:
                removed_count += 1
        comp.evidence_urls = clean_ev

    for sig in analysis.demand_signals:
        clean_ev = []
        for u in sig.evidence_urls:
            norm = normalize_url(u)
            if norm in allowed_map:
                canonical = allowed_map[norm]
                if canonical not in clean_ev:
                    clean_ev.append(canonical)
            else:
                removed_count += 1
        sig.evidence_urls = clean_ev

    return removed_count


def _build_source_quality_note(
    sources: list[SourceEvidence],
    statuses: list[SourceFetchStatus] | None,
    existing_note: str,
    removed_urls: int,
) -> str:
    """Append transparent honesty/uncertainty notes about evidence coverage."""
    notes: list[str] = []
    if existing_note.strip():
        notes.append(existing_note.strip())

    notes.append(f"Grounded in {len(sources)} unique live source item(s) collected in Phase 2.")

    if len(sources) == 0:
        notes.append(
            "HIGH UNCERTAINTY: No live sources were retrieved. Treat all conclusions as "
            "preliminary AI brainstorming requiring manual verification."
        )
    elif len(sources) < 5:
        notes.append(
            "MODERATE/HIGH UNCERTAINTY: Fewer than 5 live sources were retrieved. "
            "Gather additional customer interviews and competitor pages before investing."
        )

    if statuses:
        failed = [s.source_type for s in statuses if not s.ok]
        if failed:
            notes.append(f"Unavailable sources during this run: {', '.join(failed)}.")

    if removed_urls > 0:
        notes.append(
            f"Grounding guard removed {removed_urls} unverified URL(s) not present in retrieved sources."
        )

    return " ".join(notes)


def _normalize_revenue_assumptions(analysis: AIAnalysisOutput, user_input: ResearchInput) -> None:
    """Keep Gemini's suggested assumption inputs sane before passing to revenue.py."""
    a = analysis.revenue_assumptions
    if a.monthly_price_usd <= 0:
        a.monthly_price_usd = user_input.estimated_monthly_price_usd

    ordered = sorted(
        [
            max(0, int(a.conservative_customers_month_12)),
            max(0, int(a.base_customers_month_12)),
            max(0, int(a.optimistic_customers_month_12)),
        ]
    )
    a.conservative_customers_month_12 = ordered[0]
    a.base_customers_month_12 = ordered[1]
    a.optimistic_customers_month_12 = ordered[2]


def analyze_startup_research(
    research_input: ResearchInput,
    sources: list[SourceEvidence],
    statuses: list[SourceFetchStatus] | None = None,
    max_retries: int = 2,
    _client: genai.Client | None = None,
) -> AIAnalysisOutput:
    """Analyze real Phase 2 research findings with Gemini and validate strictly."""
    formatted_sources = _format_sources_for_prompt(sources)

    prompt = f"""
You are a rigorous senior startup analyst mentoring a first-time founder.
Analyze the startup idea below using ONLY the REAL RETRIEVED SOURCES provided.

STRICT HONESTY RULES:
- NEVER invent, guess, or fabricate URLs, competitors, pricing, funding numbers, or market size statistics.
- Every URL placed in `url` or `evidence_urls` MUST be copied verbatim from the retrieved sources below.
- If pricing or revenue details are NOT in the retrieved sources, write "Not publicly verified in retrieved sources".
- Clearly distinguish verified facts from AI interpretations and assumptions.
- If evidence is sparse, state the uncertainty explicitly.
- Do NOT calculate MRR, ARR, profit, LTV, or break-even numbers. Only propose transparent input assumptions inside `revenue_assumptions` — Python Decimal code will compute all financial math.

USER STARTUP INPUT:
- Startup idea: {research_input.startup_idea}
- Target audience: {research_input.target_audience}
- Target region: {research_input.target_region}
- Pricing model: {research_input.pricing_model}
- User's target monthly price (USD): {research_input.estimated_monthly_price_usd}
- Starting budget (USD): {research_input.budget_usd}
- Extra notes: {research_input.notes or 'None'}

REAL RETRIEVED SOURCES:
{formatted_sources}

Return ONLY a valid JSON object with this EXACT structure (no markdown fences, no commentary):
{{
  "executive_summary": "2-4 sentence honest assessment separating real signals from unknowns.",
  "market_overview": "Summary of what the retrieved sources show about the market and where gaps remain.",
  "competitors": [
    {{
      "name": "Actual product/repo/company name visible in the sources",
      "url": "Exact URL from retrieved sources or empty string",
      "summary": "What the source actually says it does",
      "target_customer": "Who it appears to serve",
      "pricing_notes": "Pricing only if stated in source, otherwise 'Not publicly verified in retrieved sources'",
      "strengths": ["Grounded strength"],
      "weaknesses": ["Grounded limitation or gap"],
      "differentiation_opportunity": "How a new startup could differentiate",
      "evidence_urls": ["Exact URL(s) from retrieved sources"],
      "data_origin": "real_source_plus_ai"
    }}
  ],
  "demand_signals": [
    {{
      "theme": "Short theme title",
      "pain_point": "Customer problem evidenced or strongly suggested",
      "evidence_summary": "Explain what came from sources vs AI interpretation",
      "evidence_urls": ["Exact URL(s) from retrieved sources"],
      "severity": 3,
      "data_origin": "real_source_plus_ai"
    }}
  ],
  "scorecard": {{
    "problem_urgency": {{"score": 6, "rationale": "Why", "key_evidence": "Source or uncertainty"}},
    "market_demand": {{"score": 6, "rationale": "Why", "key_evidence": "Source or uncertainty"}},
    "competitive_whitespace": {{"score": 5, "rationale": "Higher = more room to compete", "key_evidence": "Source or uncertainty"}},
    "differentiation_strength": {{"score": 6, "rationale": "Why", "key_evidence": "Source or uncertainty"}},
    "monetization_potential": {{"score": 6, "rationale": "Why", "key_evidence": "Source or uncertainty"}},
    "execution_feasibility": {{"score": 7, "rationale": "Considering budget & beginner scope", "key_evidence": "Source or uncertainty"}},
    "overall_score": 60.0,
    "verdict": "Promising - Validate Further",
    "summary": "Plain-English verdict explanation noting uncertainty where evidence is limited.",
    "data_origin": "ai_estimate"
  }},
  "key_risks": ["Concrete risk 1", "Concrete risk 2"],
  "recommended_mvp_features": ["Small testable MVP feature 1", "Feature 2"],
  "validation_experiments": ["Low-cost experiment 1 to verify demand before building", "Experiment 2"],
  "revenue_assumptions": {{
    "monthly_price_usd": {research_input.estimated_monthly_price_usd},
    "monthly_fixed_cost_usd": 120.0,
    "variable_cost_per_customer_usd": 2.5,
    "conservative_customers_month_12": 15,
    "base_customers_month_12": 60,
    "optimistic_customers_month_12": 150,
    "monthly_churn_rate_pct": 5.0,
    "rationale": "Explain clearly that these are planning assumptions based on budget and category, not verified forecasts.",
    "data_origin": "ai_estimate"
  }},
  "source_quality_note": "Brief honest note on how strong or limited the retrieved evidence is."
}}

Ensure scores are integers 1 to 10, severity is integer 1 to 5, and conservative <= base <= optimistic customer counts.
Provide 2 to 6 competitors (ONLY ones supported by the retrieved sources — fewer is better than inventing!) and 2 to 5 demand signals.
""".strip()

    analysis, model_name = _call_gemini_for_model(
        prompt=prompt,
        target_model=AIAnalysisOutput,
        max_retries=max_retries,
        temperature=0.2,
        _client=_client,
    )

    # Anti-hallucination URL check against REAL Phase 2 retrieved URLs.
    removed_urls = _filter_grounded_urls(analysis, sources)

    # Deterministically recompute overall_score and verdict in Python Decimal math.
    sc = analysis.scorecard
    computed_score, computed_verdict = calculate_weighted_validation_score(
        problem_urgency=sc.problem_urgency.score,
        market_demand=sc.market_demand.score,
        competitive_whitespace=sc.competitive_whitespace.score,
        differentiation_strength=sc.differentiation_strength.score,
        monetization_potential=sc.monetization_potential.score,
        execution_feasibility=sc.execution_feasibility.score,
    )
    sc.overall_score = computed_score
    sc.verdict = computed_verdict

    # Ensure assumption numbers are ordered and sane for revenue.py.
    _normalize_revenue_assumptions(analysis, research_input)

    # Record honest provenance and uncertainty details.
    analysis.model_used = model_name
    analysis.source_quality_note = _build_source_quality_note(
        sources=sources,
        statuses=statuses,
        existing_note=analysis.source_quality_note,
        removed_urls=removed_urls,
    )

    return analysis


def discover_startup_ideas(
    request: IdeaDiscoveryInput,
    max_retries: int = 2,
    _client: genai.Client | None = None,
) -> IdeaDiscoveryOutput:
    """Generate practical, beginner-aware startup ideas tailored to user constraints."""
    prompt = f"""
You are a practical startup mentor helping a founder discover realistic business ideas.

USER PROFILE:
- Industry or interest: {request.industry_or_interest}
- Target audience: {request.target_audience}
- Technical/builder skill level: {request.skill_level}
- Starting budget (USD): {request.budget_usd}
- Number of ideas requested: {request.num_ideas}

RULES:
- Suggest PRACTICAL, small-scope opportunities a founder can realistically test and build within their skill level and budget.
- Focus on clear, specific customer pain points — avoid vague hype or buzzwords.
- Do NOT fabricate market size statistics or fake revenue numbers.
- Every idea must clearly be an AI-generated starting point that should be validated with real research.

Return ONLY a valid JSON object matching this EXACT structure:
{{
  "industry_summary": "2-3 sentence plain-English overview of practical opportunity themes (labeled as AI brainstorm, not verified statistics).",
  "ideas": [
    {{
      "title": "Short product name or concept title",
      "one_liner": "One clear sentence explaining what it does and for whom",
      "target_audience": "Specific customer segment",
      "problem_solved": "Concrete pain point this addresses",
      "suggested_monetization": "Realistic pricing approach (e.g., monthly subscription, one-time tool, etc.)",
      "first_mvp_step": "Smallest concrete action to test demand this week",
      "difficulty": "Low",
      "why_now": "Why this problem matters right now without fabricating statistics",
      "data_origin": "ai_estimate"
    }}
  ],
  "data_origin": "ai_estimate"
}}

Include exactly {request.num_ideas} ideas. Allowed values for "difficulty": "Low", "Medium", or "High".
""".strip()

    output, _ = _call_gemini_for_model(
        prompt=prompt,
        target_model=IdeaDiscoveryOutput,
        max_retries=max_retries,
        temperature=0.5,
        _client=_client,
    )
    return output
