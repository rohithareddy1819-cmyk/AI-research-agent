"""Live web and news search collector using DuckDuckGo (`ddgs` library).

No API key is required. Fetches real competitor websites, market articles,
and recent startup/industry news while filtering out ad/tracking links and
broken relative redirect URLs.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import urlsplit

from ddgs import DDGS

from config import get_request_timeout
from models import SourceEvidence
from research import clean_snippet, deduplicate_sources, sanitize_query, utc_now_iso

# Ad/redirect URL patterns to skip so only real destination links are kept.
_SKIP_URL_SUBSTRINGS = (
    "bing.com/aclick",
    "duckduckgo.com/y.js",
    "/aclick?",
    "googleadservices.com",
)


def _is_usable_url(url: str) -> bool:
    """Return True only for direct http(s) URLs that are not ad/tracking links."""
    if not url:
        return False
    lowered = url.lower()
    if any(pattern in lowered for pattern in _SKIP_URL_SUBSTRINGS):
        return False
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.netloc)
    except Exception:  # noqa: BLE001
        return False


def search_web(
    query: str,
    max_results: int = 8,
    timeout: int | None = None,
    region: str = "us-en",
    polite_delay_seconds: float = 0.0,
) -> list[SourceEvidence]:
    """Run a live DuckDuckGo web search and return clean SourceEvidence items.

    Args:
        query: Search phrase (non-empty).
        max_results: Maximum number of clean organic results to return (1..15).
        timeout: Request timeout in seconds (uses config default when omitted).
        region: DuckDuckGo region code ('us-en' returns direct HTTPS URLs reliably).
        polite_delay_seconds: Optional pause before querying (rate limiting).

    Returns:
        Deduplicated list of real SourceEvidence results with usable URLs.
    """
    cleaned_query = sanitize_query(query)
    safe_limit = max(1, min(15, int(max_results)))
    fetch_limit = min(20, safe_limit + 5)
    req_timeout = timeout if timeout is not None else get_request_timeout()

    if polite_delay_seconds > 0:
        time.sleep(polite_delay_seconds)

    retrieved_at = utc_now_iso()

    findings: list[SourceEvidence] = []
    seen_any_raw = False

    # ddgs rotates across free backends; some intermittently return relative
    # redirect stubs (/go/v1/...). Retry once politely if no usable URLs appear.
    for attempt in range(2):
        if attempt > 0:
            time.sleep(0.8)
        try:
            with DDGS(timeout=req_timeout) as client:
                raw_results: list[dict[str, Any]] = list(
                    client.text(cleaned_query, region=region, max_results=fetch_limit)
                )
        except Exception as exc:  # noqa: BLE001
            if attempt == 1 and not findings:
                raise RuntimeError(f"DuckDuckGo web search failed: {exc}") from exc
            continue

        if raw_results:
            seen_any_raw = True

        for row in raw_results:
            url = str(row.get("href") or row.get("url") or "").strip()
            title = clean_snippet(row.get("title"), max_length=180)
            snippet = clean_snippet(row.get("body") or row.get("snippet"), max_length=380)

            if not title or not _is_usable_url(url):
                continue

            findings.append(
                SourceEvidence(
                    source_type="duckduckgo",
                    title=title,
                    url=url,
                    snippet=snippet,
                    query=cleaned_query,
                    published_at=str(row.get("date") or "").strip(),
                    retrieved_at=retrieved_at,
                    metadata={"engine": "duckduckgo", "kind": "web", "region": region},
                )
            )
            if len(findings) >= safe_limit:
                break

        if findings:
            break

    if not findings and seen_any_raw:
        raise RuntimeError(
            "DuckDuckGo returned only ad or unresolvable redirect links on this attempt."
        )

    return deduplicate_sources(findings)


def search_web_news(
    query: str,
    max_results: int = 5,
    timeout: int | None = None,
    region: str = "us-en",
    polite_delay_seconds: float = 0.5,
) -> list[SourceEvidence]:
    """Run a live DuckDuckGo news search for recent industry activity."""
    cleaned_query = sanitize_query(query)
    safe_limit = max(1, min(10, int(max_results)))
    req_timeout = timeout if timeout is not None else get_request_timeout()

    if polite_delay_seconds > 0:
        time.sleep(polite_delay_seconds)

    retrieved_at = utc_now_iso()

    try:
        with DDGS(timeout=req_timeout) as client:
            raw_results: list[dict[str, Any]] = list(
                client.news(cleaned_query, region=region, max_results=safe_limit + 3)
            )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"DuckDuckGo news search failed: {exc}") from exc

    findings: list[SourceEvidence] = []
    for row in raw_results:
        url = str(row.get("url") or row.get("href") or "").strip()
        title = clean_snippet(row.get("title"), max_length=180)
        snippet = clean_snippet(row.get("body") or row.get("snippet"), max_length=380)

        if not title or not _is_usable_url(url):
            continue

        findings.append(
            SourceEvidence(
                source_type="duckduckgo",
                title=title,
                url=url,
                snippet=snippet,
                query=cleaned_query,
                published_at=str(row.get("date") or "").strip(),
                retrieved_at=retrieved_at,
                metadata={
                    "engine": "duckduckgo",
                    "kind": "news",
                    "source_name": str(row.get("source") or "").strip(),
                    "region": region,
                },
            )
        )
        if len(findings) >= safe_limit:
            break

    return deduplicate_sources(findings)
