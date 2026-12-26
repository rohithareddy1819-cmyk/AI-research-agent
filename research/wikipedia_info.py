"""Live background context collector using the free Wikipedia MediaWiki API.

No API key is required. Fetches concise factual summaries and industry
definitions so startup research starts with grounded background context.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import requests
from bs4 import BeautifulSoup

from config import get_request_timeout
from models import SourceEvidence
from research import (
    DEFAULT_USER_AGENT,
    clean_snippet,
    deduplicate_sources,
    sanitize_query,
    utc_now_iso,
)

WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"


def _strip_html(html_text: str) -> str:
    """Convert HTML snippet markup returned by Wikipedia into plain text."""
    if not html_text:
        return ""
    return BeautifulSoup(html_text, "html.parser").get_text(" ", strip=True)


def _fetch_hits(
    srsearch: str,
    limit: int,
    timeout: int,
    headers: dict[str, str],
) -> list[dict[str, Any]]:
    """Run a single MediaWiki search query and return raw search hit dicts."""
    params = {
        "action": "query",
        "list": "search",
        "srsearch": srsearch,
        "srlimit": limit,
        "format": "json",
        "utf8": 1,
    }
    response = requests.get(
        WIKIPEDIA_API_URL,
        params=params,
        headers=headers,
        timeout=timeout,
    )
    response.raise_for_status()
    payload: dict[str, Any] = response.json()
    return payload.get("query", {}).get("search", []) or []


def search_wikipedia(
    query: str,
    max_results: int = 4,
    timeout: int | None = None,
    polite_delay_seconds: float = 0.0,
) -> list[SourceEvidence]:
    """Search English Wikipedia for factual industry or concept background.

    Args:
        query: Topic or industry keywords (non-empty).
        max_results: Maximum articles to return (clamped 1..10).
        timeout: HTTP timeout in seconds.
        polite_delay_seconds: Optional pause before querying (rate limiting).

    Returns:
        Deduplicated list of real SourceEvidence items from Wikipedia.
    """
    cleaned_query = sanitize_query(query, max_length=120)
    safe_limit = max(1, min(10, int(max_results)))
    req_timeout = timeout if timeout is not None else get_request_timeout()

    if polite_delay_seconds > 0:
        time.sleep(polite_delay_seconds)

    retrieved_at = utc_now_iso()
    headers = {"User-Agent": DEFAULT_USER_AGENT}
    try:
        search_hits = _fetch_hits(cleaned_query, safe_limit, req_timeout, headers)

        # If an exact multi-word phrase matches no Wikipedia articles, try a broader
        # OR search across its meaningful keywords (still strictly real Wikipedia hits).
        if not search_hits:
            words = [w for w in cleaned_query.split() if len(w) >= 3]
            if len(words) >= 2:
                broad_query = " OR ".join(words[:4])
                search_hits = _fetch_hits(broad_query, safe_limit, req_timeout, headers)
    except requests.exceptions.Timeout as exc:
        raise RuntimeError(f"Wikipedia request timed out after {req_timeout}s.") from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"Wikipedia API error: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("Wikipedia returned invalid JSON data.") from exc
    findings: list[SourceEvidence] = []

    for hit in search_hits:
        title = clean_snippet(hit.get("title"), max_length=180)
        if not title:
            continue

        page_id = hit.get("pageid")
        slug = quote(title.replace(" ", "_"))
        article_url = f"https://en.wikipedia.org/wiki/{slug}"
        plain_snippet = clean_snippet(_strip_html(str(hit.get("snippet") or "")), max_length=380)

        findings.append(
            SourceEvidence(
                source_type="wikipedia",
                title=title,
                url=article_url,
                snippet=plain_snippet,
                query=cleaned_query,
                published_at=str(hit.get("timestamp") or "").strip(),
                retrieved_at=retrieved_at,
                metadata={"page_id": page_id, "wordcount": hit.get("wordcount")},
            )
        )

    return deduplicate_sources(findings)
