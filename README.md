# AI Startup Research & Validation Agent

A beginner-friendly, end-to-end automation tool built with **Python**, **Streamlit**, **Google Gemini**, **SQLite**, and free live research sources. It helps founders discover startup ideas, gather real competitor and market-demand evidence, calculate transparent revenue scenarios, save research history locally, and export downloadable **PDF** and **Excel** reports.

---

## Features

- **Validate a Startup Idea**
  - Pulls live evidence from **DuckDuckGo** (web + news), **Hacker News**, **GitHub**, and **Wikipedia** — no extra search API keys needed.
  - Synthesizes grounded competitors, customer pain points, risks, MVP features, and validation experiments via **Gemini**.
  - Runs an **anti-hallucination URL grounding guard** that strips any URL not present in the real retrieved sources.
  - Scores every idea across 6 weighted dimensions using deterministic Python `Decimal` math.
  - Models **Conservative**, **Base**, and **Optimistic** Month 12 revenue scenarios with live interactive assumption editing.
- **Discover Startup Ideas**
  - Generates practical, budget- and skill-aware startup concepts tailored to your interests and target audience.
  - Saves every brainstorm session to SQLite.
  - Includes a one-click **Validate This Idea →** button that pre-fills the validation form automatically.
- **Research History**
  - Search and filter saved runs by keyword, verdict, and minimum score.
  - Reopen any saved run with full interactive charts and live PDF/Excel downloads.
  - Protects against accidental deletion with a **two-step confirm delete** workflow.
- **Downloadable Reports**
  - **Executive PDF** (`fpdf2`) with Unicode support (`₹`, `€`, smart quotes, em-dashes) and clickable source URLs.
  - **7-Sheet Excel Workbook** (`openpyxl`) with styled headers, currency/number formatting, wrapped text, and clickable links.
- **Honest Data Provenance**
  - Every item is clearly tagged as **`REAL SOURCE`**, **`REAL SOURCE + AI`**, **`AI ESTIMATE`**, or **`CALCULATED MATH`**.

---

## Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| Language | Python 3.12+ | Core automation & backend logic |
| Web UI | Streamlit + Plotly | Beginner-friendly interactive browser interface & charts |
| AI Analysis | Google Gemini API (`google-genai`) | Idea generation & grounded research synthesis |
| Validation | Pydantic v2 | Validates user inputs and AI JSON responses |
| Live Research | `ddgs`, Hacker News API, GitHub API, Wikipedia API | Free real-world evidence collection |
| Financial Math | Python `Decimal` | Exact, deterministic revenue/profit/LTV/break-even math |
| Database | SQLite (`sqlite3`) | Local single-file database for saved history |
| Reports | `fpdf2` + `openpyxl` + `pandas` | In-memory PDF and 7-sheet Excel exports |
| Secrets | `python-dotenv` | Loads `GEMINI_API_KEY` safely from `.env` |

---

## Architecture & Workflow

```text
User Input (Streamlit UI)
  → Input Validation (Pydantic in models.py)
  → Live Research Collectors (research/collector.py)
      • DuckDuckGo (web + news)
      • Hacker News Algolia API
      • GitHub Public Search API
      • Wikipedia MediaWiki API
  → Grounded Gemini Analysis (ai_engine.py)
      • Strict JSON validated by Pydantic
      • Unverified URLs stripped automatically
      • Weighted 0–100 score recomputed in Python
  → Deterministic Revenue Math (revenue.py using Decimal)
  → Local SQLite Storage (database.py -> data/research_history.db)
  → Interactive Dashboard + Plotly Charts (app.py + ui_components.py)
  → Downloadable PDF & 7-Sheet Excel Reports (reports.py)
```

---

## Project Folder Structure

```text
AI-Startup-Research-Agent/
├── app.py                   # Main Streamlit web app (3 pages + sidebar)
├── ui_components.py         # Reusable charts, badges, and report viewer
├── config.py                # Safe .env loading & key-status helpers
├── models.py                # Pydantic validation schemas & data-origin tags
├── ai_engine.py             # Gemini integration, retries, URL grounding guard
├── revenue.py               # Exact Python Decimal financial calculations
├── database.py              # SQLite storage, search, and safe two-step delete
├── reports.py               # In-memory PDF & 7-sheet Excel generators
├── research/
│   ├── __init__.py          # Shared URL cleanup, deduplication, timestamps
│   ├── web_search.py        # DuckDuckGo web & news collector
│   ├── hackernews.py        # Hacker News Algolia API collector
│   ├── github_search.py     # GitHub open-source repo collector
│   ├── wikipedia_info.py    # Wikipedia background context collector
│   └── collector.py         # Safe orchestrator with failure isolation
├── .streamlit/
│   └── config.toml          # Clean modern Streamlit light theme
├── data/
│   └── research_history.db  # Created automatically (ignored by Git)
├── .env.example             # Safe template for your private .env file
├── .gitignore               # Protects .env, .venv/, and local DB files
├── requirements.txt         # Python dependency list
└── check_phase1.py ... check_phase7.py   # Phase verification suites
```

---

## Windows Installation & Setup

### 1. Create and Activate a Virtual Environment
Open PowerShell inside the project folder (`AI-Startup-Research-Agent`):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

*(You can also run commands directly using `.\.venv\Scripts\python.exe` without activating.)*

### 2. Install Dependencies

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### 3. Configure Your Gemini API Key
1. Go to [Google AI Studio API Keys](https://aistudio.google.com/apikey) and sign in.
2. Click **Create API key** (free tier available for learning/testing).
3. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
4. Open `.env` in VS Code or Notepad and paste your real key (no quotes or extra spaces):
   ```text
   GEMINI_API_KEY=your_real_key_here
   GEMINI_MODEL=gemini-3.5-flash-lite
   ```
5. Save the file. **Never share `.env` or commit it to Git.**

---

## How to Run the Application

```powershell
.\.venv\Scripts\streamlit.exe run app.py
```

Open the local URL displayed in PowerShell (usually `http://localhost:8501`).

---

## How to Generate PDF & Excel Reports

1. Run a startup validation on **Validate a Startup Idea** (or open a past run on **Research History**).
2. *(Optional)* Adjust pricing, costs, churn, or customer counts in the **Revenue Model** tab and click **Recalculate Scenarios**.
3. Click **Download PDF Report** or **Download Excel Report** at the top of the report view.
   - Files are generated directly in RAM (`io.BytesIO`) — no clutter left on disk.
   - The Excel workbook contains 7 worksheets: `Overview`, `Scorecard`, `Competitors`, `Demand Signals`, `Revenue Scenarios`, `Live Sources`, and `MVP & Experiments`.

---

## How to Run Tests

Each test script checks one part of the project safely (database & UI tests use isolated temporary databases so your real history is never polluted):

```powershell
.\.venv\Scripts\python.exe check_phase1.py   # Environment, packages, models, Gemini key
.\.venv\Scripts\python.exe check_phase2.py   # Live collectors, deduplication, isolation
.\.venv\Scripts\python.exe check_phase3.py   # Decimal math, AI grounding, live E2E
.\.venv\Scripts\python.exe check_phase4.py   # SQLite CRUD, search, SQL safety (temp DB)
.\.venv\Scripts\python.exe check_phase5.py   # Unicode PDF & 7-sheet Excel exports
.\.venv\Scripts\python.exe check_phase6.py   # Automated Streamlit 3-page UI tests
.\.venv\Scripts\python.exe check_phase7.py   # Final security, errors & live E2E audit
```

---

## How the Database Works

Your history lives locally in **`data/research_history.db`** (SQLite).
- **`research_runs`** — Stores summary columns (for fast search/filter) plus the complete nested `ResearchRunRecord` JSON.
- **`research_sources`** — Stores every retrieved URL and retrieval timestamp linked by foreign key (`ON DELETE CASCADE`).
- **`idea_discovery_sessions`** — Stores saved brainstorm prompts and generated ideas.
- Initializing the app uses `CREATE TABLE IF NOT EXISTS`, so existing history is never wiped.

---

## Troubleshooting Guide

| Problem | Cause | Fix |
|---|---|---|
| `GEMINI_API_KEY is missing` | `.env` not created or still has placeholder text | Copy `.env.example` to `.env` and paste your real key |
| `404 NOT_FOUND` on Gemini model | Older model retired for your account | Set `GEMINI_MODEL=gemini-3.5-flash-lite` in `.env` |
| `429 rate limit / quota reached` | Free-tier request limit hit | Wait 30–60 seconds and try again |
| DuckDuckGo returns 0 items | Intermittent throttling on free rotating engines | Retry shortly or rely on HN/GitHub/Wikipedia results |
| GitHub API rate limit | Unauthenticated public search limit reached | Wait a minute and re-run |
| Streamlit won't open in browser | Using the wrong Python interpreter | Always run `.\.venv\Scripts\streamlit.exe run app.py` |
| Unicode `₹`/`€` looks blank in PDF | Missing TrueType font (non-Windows minimal Linux) | Install `fonts-dejavu` or `fonts-noto` |

---

## Security Best Practices

- Keep `.env` private — `.gitignore` already excludes `.env`, `.venv/`, `data/*.db*`, and `exports/`.
- Never paste API keys into chats, screenshots, GitHub issues, or source code.
- If a key is ever accidentally exposed, **revoke it immediately** in Google AI Studio and create a new one.
- Keep `confirm=True` safeguards intact for database deletions.
- Review real source URLs directly before making business or financial decisions.

---

## Known Limitations

- **Free search variability:** DuckDuckGo's free `ddgs` wrapper occasionally throttles or returns wrapped redirect URLs (filtered out automatically for safety).
- **Qualitative market data:** Free sources excel at competitor discovery and developer/founder discussions, but rarely include verified revenue, private pricing, or TAM statistics.
- **Revenue math is scenario-based:** Month 12 projections calculate run-rate figures from explicit planning assumptions — they are **not** guaranteed forecasts.
- **Single-user local app:** SQLite and `.env` are ideal for personal learning on your computer. Hosting publicly for multiple users would require user authentication, a hosted database (e.g., PostgreSQL), and server-side secret management.
