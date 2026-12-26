"""Real live research collectors for the AI Startup Research & Validation Agent.

Shared helper utilities live here so every collector behaves consistently:
- Respectful User-Agent header for public APIs
- UTC retrieval timestamps
- URL normalization and duplicate removal
- Safe text cleanup and truncation
"""

from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from models import SourceEvidence

DEFAULT_USER_AGENT = (
    "AIStartupResearchAgent/1.0 (Educational Startup Research Tool; "
    "+https://github.com/local-learning-project)"
)


def utc_now_iso() -> str:
    """Return the current UTC timestamp in clean ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_snippet(text: str | None, max_length: int = 380) -> str:
    """Collapse extra whitespace and trim long snippets safely."""
    if not text:
        return ""
    collapsed = " ".join(str(text).split())
    if len(collapsed) <= max_length:
        return collapsed
    return collapsed[: max_length - 3].rstrip() + "..."


def normalize_url(url: str | None) -> str:
    """Normalize a URL for reliable duplicate detection."""
    if not url:
        return ""
    raw = url.strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
        scheme = parts.scheme.lower()
        netloc = parts.netloc.lower()
        path = parts.path.rstrip("/")
        # Ignore URL fragments (#section) when comparing duplicates.
        return urlunsplit((scheme, netloc, path, parts.query, ""))
    except Exception:  # noqa: BLE001
        return raw.lower().rstrip("/")


def deduplicate_sources(items: list[SourceEvidence]) -> list[SourceEvidence]:
    """Remove duplicate findings using normalized URL (or source + title fallback)."""
    seen_keys: set[str] = set()
    unique_items: list[SourceEvidence] = []

    for item in items:
        norm_url = normalize_url(item.url)
        if norm_url:
            key = f"url:{norm_url}"
        else:
            key = f"title:{item.source_type}:{' '.join(item.title.lower().split())}"

        if key in seen_keys:
            continue
        seen_keys.add(key)
        unique_items.append(item)

    return unique_items


def sanitize_query(query: str, max_length: int = 160) -> str:
    """Validate and clean a search query before sending it to an external API."""
    cleaned = " ".join((query or "").strip().split())
    if not cleaned:
        raise ValueError("Search query cannot be empty.")
    return cleaned[:max_length]
