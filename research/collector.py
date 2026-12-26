"""Orchestrator that runs all free live research collectors safely.

Design guarantees:
- One failing or slow source NEVER stops the remaining collectors.
- Every collector returns structured SourceEvidence items tagged 'real_source'.
- Unavailable sources are reported clearly via SourceFetchStatus (never faked).
- Duplicates across queries/sources are automatically removed.
- Polite pauses between requests avoid hammering public APIs.
"""

from __future__ import annotations

import time
from collections.abc import Callable

from models import ResearchInput, SourceEvidence, SourceFetchStatus, SourceType
from research import deduplicate_sources
from research.github_search import search_github
from research.hackernews import search_hackernews
from research.web_search import search_web, search_web_news
from research.wikipedia_info import search_wikipedia

# Optional UI hook signature: (source_type, step_index, total_steps, status_or_none)
ProgressCallback = Callable[[SourceType, int, int, SourceFetchStatus | None], None]


_STOPWORDS = {
    "a", "an", "the", "for", "and", "or", "to", "of", "in", "on", "with", "by", "from", "that", "this",
}


def _compact_keywords(text: str, max_words: int = 4) -> str:
    """Drop tiny filler words so strict APIs (HN, GitHub, Wikipedia) match better."""
    words = [w.strip(",.;:!?()[]{}") for w in text.split()]
    meaningful = [w for w in words if w and w.lower() not in _STOPWORDS and len(w) >= 2]
    chosen = meaningful[:max_words] if meaningful else words[:max_words]
    return " ".join(chosen)


def build_research_queries(research_input: ResearchInput) -> dict[str, str]:
    """Turn a user's validated ResearchInput into clean, source-specific queries."""
    idea = research_input.startup_idea.strip()
    audience = research_input.target_audience.strip()

    # Keep queries concise so public APIs return sharper, higher-recall results.
    short_idea = " ".join(idea.split()[:8])
    return {
        "duckduckgo_web": f"{short_idea} software alternatives competitors",
        "duckduckgo_news": f"{_compact_keywords(idea, 4)} startup market",
        "hackernews": _compact_keywords(idea, 3),
        "github": _compact_keywords(idea, 3),
        "wikipedia": _compact_keywords(idea, 3),
        "audience_context": audience,
    }


def _run_web_bundle(web_query: str, news_query: str, max_results: int) -> list[SourceEvidence]:
    """Fetch DuckDuckGo web results and supplement with recent news when available."""
    combined: list[SourceEvidence] = []
    errors: list[str] = []

    try:
        combined.extend(search_web(web_query, max_results=max_results))
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))

    try:
        combined.extend(
            search_web_news(
                news_query,
                max_results=max(2, max_results // 2),
                polite_delay_seconds=0.6,
            )
        )
    except Exception as exc:  # noqa: BLE001
        errors.append(str(exc))

    unique = deduplicate_sources(combined)
    if not unique and errors:
        raise RuntimeError(" | ".join(errors))
    return unique


def collect_all_research(
    research_input: ResearchInput,
    enabled_sources: tuple[SourceType, ...] = (
        "duckduckgo",
        "hackernews",
        "github",
        "wikipedia",
    ),
    max_per_source: int = 6,
    polite_delay_seconds: float = 0.5,
    progress_callback: ProgressCallback | None = None,
) -> tuple[list[SourceEvidence], list[SourceFetchStatus]]:
    """Run enabled live collectors and return (deduplicated_sources, statuses)."""
    queries = build_research_queries(research_input)
    all_sources: list[SourceEvidence] = []
    statuses: list[SourceFetchStatus] = []
    total = len(enabled_sources)

    runners: dict[SourceType, Callable[[], list[SourceEvidence]]] = {
        "duckduckgo": lambda: _run_web_bundle(
            queries["duckduckgo_web"],
            queries["duckduckgo_news"],
            max_results=max_per_source,
        ),
        "hackernews": lambda: search_hackernews(
            queries["hackernews"],
            max_results=max_per_source,
            polite_delay_seconds=polite_delay_seconds,
        ),
        "github": lambda: search_github(
            queries["github"],
            max_results=max_per_source,
            polite_delay_seconds=polite_delay_seconds,
        ),
        "wikipedia": lambda: search_wikipedia(
            queries["wikipedia"],
            max_results=min(4, max_per_source),
            polite_delay_seconds=polite_delay_seconds,
        ),
    }

    for idx, source_type in enumerate(enabled_sources, start=1):
        if progress_callback:
            progress_callback(source_type, idx, total, None)

        started = time.perf_counter()
        try:
            items = runners[source_type]()
            elapsed = round(time.perf_counter() - started, 2)
            all_sources.extend(items)
            status = SourceFetchStatus(
                source_type=source_type,
                ok=True,
                items_found=len(items),
                error_message="" if items else "Connected successfully, but 0 matching items were found.",
                elapsed_seconds=elapsed,
            )
        except Exception as exc:  # noqa: BLE001
            elapsed = round(time.perf_counter() - started, 2)
            status = SourceFetchStatus(
                source_type=source_type,
                ok=False,
                items_found=0,
                error_message=str(exc),
                elapsed_seconds=elapsed,
            )

        statuses.append(status)
        if progress_callback:
            progress_callback(source_type, idx, total, status)

    return deduplicate_sources(all_sources), statuses
