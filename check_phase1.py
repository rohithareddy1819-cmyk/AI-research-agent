"""Phase 1 Verification Script.

Checks that:
1. Python version is compatible (3.10+).
2. All required packages are installed and importable.
3. Pydantic validation models accept valid data and reject invalid data.
4. Secure environment configuration works without exposing secret values.
5. Gemini API key works with a tiny live test call (when configured).
"""

from __future__ import annotations

import importlib
import sys
from pydantic import ValidationError

REQUIRED_PACKAGES = [
    ("streamlit", "streamlit"),
    ("plotly", "plotly"),
    ("google.genai", "google-genai"),
    ("pydantic", "pydantic"),
    ("dotenv", "python-dotenv"),
    ("requests", "requests"),
    ("ddgs", "ddgs"),
    ("bs4", "beautifulsoup4"),
    ("pandas", "pandas"),
    ("openpyxl", "openpyxl"),
    ("fpdf", "fpdf2"),
]


def check_python_version() -> bool:
    major, minor = sys.version_info[:2]
    ok = (major, minor) >= (3, 10)
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] Python version: {sys.version.split()[0]} (requires 3.10+)")
    return ok


def check_packages() -> bool:
    all_ok = True
    print("\n--- Checking Python Packages ---")
    for import_name, pip_name in REQUIRED_PACKAGES:
        try:
            module = importlib.import_module(import_name)
            version = getattr(module, "__version__", "installed")
            print(f"[PASS] {pip_name} ({version})")
        except Exception as exc:  # noqa: BLE001
            all_ok = False
            print(f"[FAIL] {pip_name} could not be imported: {exc}")
    return all_ok


def check_models() -> bool:
    print("\n--- Checking Data Validation Models (models.py) ---")
    try:
        from models import IdeaDiscoveryInput, ResearchInput

        valid = ResearchInput(
            startup_idea="AI invoice reminder assistant for freelancers",
            target_audience="Independent designers and developers",
            target_region="Global",
            pricing_model="subscription",
            estimated_monthly_price_usd=19.0,
            budget_usd=500.0,
        )
        print(f"[PASS] Valid ResearchInput accepted: '{valid.startup_idea}'")

        discovery = IdeaDiscoveryInput(
            industry_or_interest="Personal finance automation",
            target_audience="Freelancers",
            num_ideas=5,
        )
        print(f"[PASS] Valid IdeaDiscoveryInput accepted ({discovery.num_ideas} ideas)")

        # Negative test: blank idea & negative price must be rejected.
        rejected_blank = False
        try:
            ResearchInput(
                startup_idea="   ",
                target_audience="Freelancers",
                estimated_monthly_price_usd=-10,
            )
        except ValidationError:
            rejected_blank = True

        if rejected_blank:
            print("[PASS] Invalid ResearchInput (blank idea / negative price) properly rejected")
            return True

        print("[FAIL] Invalid ResearchInput was NOT rejected")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Model check error: {exc}")
        return False


def check_gemini_config_and_connection() -> bool:
    print("\n--- Checking Gemini API Configuration ---")
    from config import get_gemini_api_key, get_gemini_key_status, get_gemini_model

    status = get_gemini_key_status()
    print(f"       .env file present: {status['env_file_exists']}")
    print(f"       Configured model : {get_gemini_model()}")

    if not status["configured"]:
        print("[ACTION NEEDED] GEMINI_API_KEY is not configured yet.")
        print("                Copy .env.example to .env and paste your real key.")
        return False

    print(
        f"[PASS] Key detected in {status['source_variable']} "
        f"(length: {status['key_length']} characters; value hidden for safety)"
    )

    # Test real connectivity to Gemini API.
    print("       Testing live connection to Gemini API...")
    try:
        from google import genai

        client = genai.Client(api_key=get_gemini_api_key())
        response = client.models.generate_content(
            model=get_gemini_model(),
            contents="Reply with the single word OK.",
        )
        reply = (response.text or "").strip()
        if reply:
            print(f"[PASS] Gemini API responded successfully: '{reply[:40]}'")
            return True
        print("[FAIL] Gemini API returned an empty response.")
        return False
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Gemini API call failed: {exc}")
        print("       Check that your key is valid, active, and has quota available.")
        return False


def main() -> int:
    print("=== AI Startup Research & Validation Agent: Phase 1 Check ===\n")
    py_ok = check_python_version()
    pkg_ok = check_packages()
    mod_ok = check_models()
    gemini_ok = check_gemini_config_and_connection()

    print("\n=== Summary ===")
    print(f"Python & Environment : {'OK' if py_ok else 'FAILED'}")
    print(f"Packages             : {'OK' if pkg_ok else 'FAILED'}")
    print(f"Validation Models    : {'OK' if mod_ok else 'FAILED'}")
    print(f"Gemini API Live Test : {'OK' if gemini_ok else 'WAITING FOR KEY / FIX'}")

    if py_ok and pkg_ok and mod_ok and gemini_ok:
        print("\nAll Phase 1 checks passed! Ready for Phase 2.")
        return 0
    if py_ok and pkg_ok and mod_ok and not gemini_ok:
        print("\nFoundation is ready! Once GEMINI_API_KEY is added, re-run this script.")
        return 2
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
