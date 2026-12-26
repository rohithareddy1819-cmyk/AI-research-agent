"""Live open-source competitor collector using the GitHub Public Search API.

No API key is required for light usage (unauthenticated search has a modest
rate limit). Shows existing open-source tools, star counts, programming
languages, and last update dates so founders can spot free alternatives.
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

GITHUB_SEARCH_URL = "https://api.github.com/search/repositories"


def search_github(
    query: str,
    max_results: int = 6,
    timeout: int | None = None,
    polite_delay_seconds: float = 0.0,
) -> list[SourceEvidence]:
    """Search GitHub repositories related to a startup idea or problem.

    Args:
        query: Search keywords (non-empty).
        max_results: Maximum repositories to return (clamped 1..15).
        timeout: HTTP timeout in seconds.
        polite_delay_seconds: Optional pause before querying (rate limiting).

    Returns:
        Deduplicated list of real SourceEvidence items from GitHub.
    """
    cleaned_query = sanitize_query(query, max_length=120)
    safe_limit = max(1, min(15, int(max_results)))
    req_timeout = timeout if timeout is not None else get_request_timeout()

    if polite_delay_seconds > 0:
        time.sleep(polite_delay_seconds)

    retrieved_at = utc_now_iso()
    headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    params = {
        "q": cleaned_query,
        "sort": "stars",
        "order": "desc",
        "per_page": safe_limit,
    }

    try:
        response = requests.get(
            GITHUB_SEARCH_URL,
            params=params,
            headers=headers,
            timeout=req_timeout,
        )
        if response.status_code in (403, 429):
            remaining = response.headers.get("X-RateLimit-Remaining", "0")
            if remaining == "0" or response.status_code == 429:
                raise RuntimeError(
                    "GitHub API rate limit reached for unauthenticated requests. "
                    "Wait a minute and try again."
                )
        response.raise_for_status()
        payload: dict[str, Any] = response.json()
    except requests.exceptions.Timeout as exc:
        raise RuntimeError(f"GitHub request timed out after {req_timeout}s.") from exc
    except requests.exceptions.RequestException as exc:
        raise RuntimeError(f"GitHub API error: {exc}") from exc
    except ValueError as exc:
        raise RuntimeError("GitHub returned invalid JSON data.") from exc

    items = payload.get("items") or []
    findings: list[SourceEvidence] = []

    for repo in items:
        full_name = str(repo.get("full_name") or "").strip()
        html_url = str(repo.get("html_url") or "").strip()
        if not full_name or not html_url:
            continue

        stars = int(repo.get("stargazers_count") or 0)
        forks = int(repo.get("forks_count") or 0)
        language = str(repo.get("language") or "Not specified")
        description = clean_snippet(repo.get("description"), max_length=240)
        license_info = repo.get("license") or {}
        license_name = str(license_info.get("spdx_id") or license_info.get("name") or "Unknown")

        snippet = (
            f"GitHub repo ({stars:,} stars, {forks:,} forks, {language}, license: {license_name}). "
            f"{description or 'No description provided.'}"
        )

        findings.append(
            SourceEvidence(
                source_type="github",
                title=full_name,
                url=html_url,
                snippet=clean_snippet(snippet, max_length=380),
                query=cleaned_query,
                published_at=str(repo.get("pushed_at") or repo.get("updated_at") or "").strip(),
                retrieved_at=retrieved_at,
                metadata={
                    "stars": stars,
                    "forks": forks,
                    "language": language,
                    "license": license_name,
                    "open_issues": int(repo.get("open_issues_count") or 0),
                },
            )
        )

    return deduplicate_sources(findings)
