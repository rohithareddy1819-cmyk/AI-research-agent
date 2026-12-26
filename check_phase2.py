"""Phase 2 Verification Script: Live Research Collectors & Integration Tests.

Verifies:
1. Each live collector returns real SourceEvidence objects (title, url, snippet,
   retrieved_at, data_origin='real_source').
2. URL deduplication removes exact/fragment duplicates.
3. Failure isolation: when one source fails, the other sources still run cleanly
   and no fake data is invented.
4. Full orchestrator integration (`collect_all_research`) succeeds end-to-end.
"""

from __future__ import annotations

from unittest.mock import patch

from models import ResearchInput, SourceEvidence
from research import deduplicate_sources
from research.collector import collect_all_research
from research.github_search import search_github
from research.hackernews import search_hackernews
from research.web_search import search_web
from research.wikipedia_info import search_wikipedia


def _validate_evidence_list(items: list[SourceEvidence], expected_source: str) -> tuple[bool, str]:
    for item in items:
        if item.source_type != expected_source:
            return False, f"Expected source_type={expected_source}, got {item.source_type}"
        if item.data_origin != "real_source":
            return False, f"Expected data_origin='real_source', got {item.data_origin}"
        if not item.title or not item.url.startswith(("http://", "https://")):
            return False, f"Invalid title or URL: title={item.title!r}, url={item.url!r}"
        if not item.retrieved_at:
            return False, "Missing retrieved_at timestamp."
    return True, "ok"


def test_individual_collectors() -> dict[str, bool]:
    print("--- 1. Individual Live Collector Tests ---")
    results: dict[str, bool] = {}

    tests = [
        ("duckduckgo", lambda: search_web("AI invoice reminder software", max_results=3)),
        ("hackernews", lambda: search_hackernews("invoice automation", max_results=3)),
        ("github", lambda: search_github("invoice reminder", max_results=3)),
        ("wikipedia", lambda: search_wikipedia("invoice automation", max_results=3)),
    ]

    for name, fn in tests:
        try:
            items = fn()
            ok, msg = _validate_evidence_list(items, name)
            if ok and items:
                print(f"[PASS] {name:<10} -> {len(items)} live items (sample: {items[0].url[:65]})")
                results[name] = True
            elif ok and not items:
                print(f"[WARN] {name:<10} -> Connected but returned 0 items.")
                results[name] = False
            else:
                print(f"[FAIL] {name:<10} -> Validation failed: {msg}")
                results[name] = False
        except Exception as exc:  # noqa: BLE001
            print(f"[FAIL] {name:<10} -> {exc}")
            results[name] = False

    return results


def test_deduplication() -> bool:
    print("\n--- 2. Deduplication Test ---")
    sample = [
        SourceEvidence(source_type="duckduckgo", title="Example A", url="https://example.com/app/"),
        SourceEvidence(source_type="duckduckgo", title="Example A dup", url="https://example.com/app#pricing"),
        SourceEvidence(source_type="github", title="owner/repo", url="https://github.com/owner/repo"),
    ]
    deduped = deduplicate_sources(sample)
    if len(deduped) == 2:
        print("[PASS] Duplicate URL with trailing slash / #fragment removed (3 -> 2 items).")
        return True
    print(f"[FAIL] Expected 2 unique items, got {len(deduped)}.")
    return False


def test_failure_isolation() -> bool:
    print("\n--- 3. Failure Isolation Test (simulated GitHub outage) ---")
    sample_input = ResearchInput(
        startup_idea="AI invoice reminder tool for freelancers",
        target_audience="Independent freelancers",
    )
    fake_hn = [
        SourceEvidence(
            source_type="hackernews",
            title="Test HN Discussion",
            url="https://news.ycombinator.com/item?id=1",
            snippet="Real discussion placeholder for unit test only.",
        )
    ]

    with (
        patch("research.collector._run_web_bundle", return_value=[]),
        patch("research.collector.search_hackernews", return_value=fake_hn),
        patch("research.collector.search_github", side_effect=RuntimeError("Simulated 503 outage")),
        patch("research.collector.search_wikipedia", return_value=[]),
    ):
        sources, statuses = collect_all_research(sample_input, polite_delay_seconds=0.0)

    status_map = {s.source_type: s for s in statuses}
    github_failed_cleanly = (
        not status_map["github"].ok
        and "Simulated 503 outage" in status_map["github"].error_message
        and status_map["github"].items_found == 0
    )
    hn_still_succeeded = status_map["hackernews"].ok and len(sources) == 1
    no_fake_github_items = all(s.source_type != "github" for s in sources)

    if github_failed_cleanly and hn_still_succeeded and no_fake_github_items:
        print("[PASS] Simulated failure stayed isolated; Hacker News still succeeded; no fake data added.")
        return True

    print("[FAIL] Failure isolation check did not pass.")
    return False


def test_full_integration() -> bool:
    print("\n--- 4. Full Integration Test (`collect_all_research`) ---")
    sample_input = ResearchInput(
        startup_idea="AI invoice reminder assistant for freelancers",
        target_audience="Freelance designers and developers",
        target_region="Global",
        pricing_model="subscription",
        estimated_monthly_price_usd=19.0,
        budget_usd=500.0,
    )

    progress_log: list[str] = []

    def on_progress(source_type: str, idx: int, total: int, status) -> None:
        if status is not None:
            flag = "OK" if status.ok else "UNAVAILABLE"
            progress_log.append(f"[{idx}/{total}] {source_type}: {flag} ({status.items_found} items, {status.elapsed_seconds}s)")

    sources, statuses = collect_all_research(
        sample_input,
        max_per_source=4,
        polite_delay_seconds=0.4,
        progress_callback=on_progress,
    )

    for line in progress_log:
        print("      ", line)

    ok_sources = sum(1 for s in statuses if s.ok and s.items_found > 0)
    urls_unique = len({s.url for s in sources if s.url}) == len([s for s in sources if s.url])
    all_tagged_real = all(s.data_origin == "real_source" and bool(s.retrieved_at) for s in sources)

    print(f"       Total unique real sources collected: {len(sources)}")
    print(f"       Active sources returning data      : {ok_sources}/{len(statuses)}")

    if ok_sources >= 3 and urls_unique and all_tagged_real:
        print("[PASS] Integration test succeeded with live, unique, timestamped sources.")
        return True

    print("[FAIL] Integration test did not meet minimum live source criteria (>=3 sources).")
    return False


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Phase 2 Check ===\n")
    indiv = test_individual_collectors()
    dedup_ok = test_deduplication()
    isolation_ok = test_failure_isolation()
    integration_ok = test_full_integration()

    indiv_passed = sum(1 for ok in indiv.values() if ok)
    print("\n=== Phase 2 Summary ===")
    print(f"Individual Collectors : {indiv_passed}/4 passed live checks")
    print(f"Deduplication         : {'OK' if dedup_ok else 'FAILED'}")
    print(f"Failure Isolation     : {'OK' if isolation_ok else 'FAILED'}")
    print(f"Full Integration      : {'OK' if integration_ok else 'FAILED'}")

    if dedup_ok and isolation_ok and integration_ok and indiv_passed >= 3:
        print("\nPhase 2 passed! Ready for Phase 3 (Gemini AI Analysis & Revenue Math).")
        return 0
    print("\nPhase 2 needs attention before moving to Phase 3.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
