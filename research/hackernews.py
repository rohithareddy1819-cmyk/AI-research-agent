"""Live Hacker News discussion collector using the free Algolia HN Search API.

No API key is required. Fetches real startup/developer stories and discussions,
which are especially useful for discovering real pain points, launch feedback,
and early-adopter opinions.
"""

from __future__ import annotations

import time
from typing import Any

import requests

from config import get_request_timeout
from models import SourceEvidence
from research import (
    DEFAULT_USER_AGENT,
    clean_snippet,
    deduplicate_sources,
    sanitize_query,
    utc_now_iso,
)

HN_API_URL = "https://hn.algolia.com/api/v1/search"


def search_hackernews(
    query: str,
    max_results: int = 8,
    timeout: int | None = None,
    polite_delay_seconds: float = 0.0,
) -> list[SourceEvidence]:
    """Search Hacker News stories via Algolia's free public API.

    Args:
        query: Search phrase (non-empty).
        max_results: Maximum stories to return (clamped 1..15).
        timeout: HTTP timeout in seconds.
        polite_delay_seconds: Optional pause before querying (rate limiting).

    Returns:
        Deduplicated list of real SourceEvidence items from Hacker News.
    """
    cleaned_query = sanitize_query(query)
    safe_limit = max(1, min(15, int(max_results)))
    req_timeout = timeout if timeout is not None else get_request_timeout()

    if polite_delay_seconds > 0:
        time.sleep(polite_delay_seconds)

    retrieved_at = utc_now_iso()
    headers = {"User-Agent": DEFAULT_USER_AGENT}
    params = {
        "query": cleaned_query,
        "tags": "story",
        "hitsPerPage": safe_limit,
    }

    try:
        response = requests.get(
            HN_API_URL,
            params=params,
            headers=headers,
            timeout=req_timeout,
        )
        response.raise_for_status()
        payload: dict[str, Any] = response.json()
    except requests.exceptions.Timeout as exc:
        raise RuntimeError(f"Hacker News request timed out after {req_timeout}s.") from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"Hacker News API error: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("Hacker News returned invalid JSON data.") from exc

    hits = payload.get("hits") or []
    findings: list[SourceEvidence] = []

    for hit in hits:
        object_id = str(hit.get("objectID") or "").strip()
        title = clean_snippet(hit.get("title"), max_length=180)
        if not title:
            continue

        hn_discussion_url = (
            f"https://news.ycombinator.com/item?id={object_id}" if object_id else ""
        )
        external_url = str(hit.get("url") or "").strip()
        # Prefer the HN discussion link so users can inspect comments/pain points,
        # while storing the linked article URL in metadata.
        primary_url = hn_discussion_url or external_url

        points = int(hit.get("points") or 0)
        num_comments = int(hit.get("num_comments") or 0)
        author = str(hit.get("author") or "unknown")
        story_text = clean_snippet(hit.get("story_text"), max_length=260)

        snippet_parts = [f"HN story by {author} ({points} points, {num_comments} comments)."]
        if story_text:
            snippet_parts.append(story_text)
        elif external_url:
            snippet_parts.append(f"Linked page: {external_url}")

        findings.append(
            SourceEvidence(
                source_type="hackernews",
                title=title,
                url=primary_url,
                snippet=clean_snippet(" ".join(snippet_parts), max_length=380),
                query=cleaned_query,
                published_at=str(hit.get("created_at") or "").strip(),
                retrieved_at=retrieved_at,
                metadata={
                    "object_id": object_id,
                    "points": points,
                    "num_comments": num_comments,
                    "author": author,
                    "external_url": external_url,
                },
            )
        )

    return deduplicate_sources(findings)
