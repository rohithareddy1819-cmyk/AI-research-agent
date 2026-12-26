"""PDF and Excel report generators for AI Startup Research & Validation Agent.

Libraries used (in simple language):
- `fpdf2`: Draws text, colored headers, tables, and clickable links directly
  into a downloadable `.pdf` document. Uses a Unicode TrueType font (Segoe UI /
  Arial / DejaVu) so symbols like ₹, €, smart quotes, and em-dashes render cleanly.
- `openpyxl`: Builds real `.xlsx` Excel workbooks with multiple worksheets,
  styled headers, currency/number formatting, wrapped text, and clickable links.
- `io.BytesIO`: Holds the generated file in computer memory (RAM) so users can
  download straight from the browser without cluttering the disk with temp files.

Honesty rules:
- Reports strictly reflect the actual `ResearchRunRecord` passed in.
- Missing / optional data is labeled honestly (e.g. 'None provided', 'N/A').
- Unavailable LTV / break-even values (`None`) are displayed as 'N/A', never '0'.
- Real research sources are clearly separated from AI-generated estimates.
"""

from __future__ import annotations

import io
import re
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from models import ResearchRunRecord

# Color palette (modern slate + indigo accent)
PRIMARY_RGB = (30, 41, 59)       # #1E293B deep slate
ACCENT_RGB = (37, 99, 235)       # #2563EB indigo blue
MUTED_RGB = (100, 116, 139)      # #64748B cool gray
LIGHT_BG_RGB = (241, 245, 249)   # #F1F5F9 soft card bg
WARN_BG_RGB = (254, 243, 199)    # #FEF3C7 amber notice bg
WARN_TEXT_RGB = (146, 64, 14)    # #92400E dark amber
BORDER_RGB = (203, 213, 225)     # #CBD5E1 light border

EXCEL_HEADER_FILL = PatternFill("solid", fgColor="1E293B")
EXCEL_SECTION_FILL = PatternFill("solid", fgColor="E2E8F0")
EXCEL_ALT_FILL = PatternFill("solid", fgColor="F8FAFC")
EXCEL_WARN_FILL = PatternFill("solid", fgColor="FEF3C7")
EXCEL_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
EXCEL_BODY_FONT = Font(name="Calibri", size=10, color="0F172A")
EXCEL_BOLD_FONT = Font(name="Calibri", size=10, bold=True, color="0F172A")
EXCEL_LINK_FONT = Font(name="Calibri", size=10, color="2563EB", underline="single")
EXCEL_TITLE_FONT = Font(name="Calibri", size=15, bold=True, color="1E293B")
EXCEL_THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)

# Exact required worksheet names (checked by Phase 5 tests).
EXCEL_SHEET_NAMES = (
    "Overview",
    "Scorecard",
    "Competitors",
    "Demand Signals",
    "Revenue Scenarios",
    "Live Sources",
    "MVP & Experiments",
)

# Candidate Unicode TrueType font pairs (regular, bold) across Windows/Linux/macOS.
_FONT_CANDIDATES: tuple[tuple[Path, Path], ...] = (
    (Path(r"C:\Windows\Fonts\segoeui.ttf"), Path(r"C:\Windows\Fonts\segoeuib.ttf")),
    (Path(r"C:\Windows\Fonts\arial.ttf"), Path(r"C:\Windows\Fonts\arialbd.ttf")),
    (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")),
    (Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"), Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf")),
    (Path("/Library/Fonts/Arial Unicode.ttf"), Path("/Library/Fonts/Arial Unicode.ttf")),
)


def _find_unicode_font_pair() -> tuple[Path, Path] | None:
    """Locate a TTF regular/bold font pair that supports ₹, €, quotes, and dashes."""
    for regular, bold in _FONT_CANDIDATES:
        if regular.exists() and bold.exists():
            return regular, bold
    return None


def _fmt_money(value: float | None) -> str:
    """Format a dollar value cleanly, displaying None as 'N/A'."""
    if value is None:
        return "N/A"
    return f"${value:,.2f}"


def _fmt_int(value: int | None) -> str:
    """Format a whole number cleanly, displaying None as 'N/A'."""
    if value is None:
        return "N/A"
    return f"{value:,}"


def _clean_pdf_text(text: object, unicode_enabled: bool) -> str:
    """Prepare text safely for PDF rendering."""
    raw = str(text) if text is not None else ""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    if unicode_enabled:
        return raw
    # Fallback only if no Unicode TTF font exists on the machine.
    replacements = {
        "\u20b9": "INR ",
        "\u20ac": "EUR ",
        "\u2014": "--",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2026": "...",
    }
    for src, dst in replacements.items():
        raw = raw.replace(src, dst)
    return raw.encode("latin-1", "replace").decode("latin-1")


def _short_link_label(url: str, max_len: int = 78) -> str:
    """Trim only the visible URL text while keeping the clickable link target intact."""
    if len(url) <= max_len:
        return url
    return url[: max_len - 3] + "..."


def build_export_filename(record: ResearchRunRecord, extension: str) -> str:
    """Create a clean, filesystem-safe download filename for PDF or Excel exports."""
    ext = extension.lstrip(".").lower()
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", record.input_data.startup_idea.lower()).strip("-")
    slug = slug[:45] or "startup-research"
    date_part = record.created_at[:10] if len(record.created_at) >= 10 else "report"
    return f"{slug}-{date_part}.{ext}"


class _ResearchPDF(FPDF):
    """Branded executive PDF report layout with automatic header and footer."""

    def __init__(self, report_title: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.report_title = report_title
        self.set_auto_page_break(auto=True, margin=16)
        self.set_margins(left=14, top=14, right=14)

        font_pair = _find_unicode_font_pair()
        if font_pair is not None:
            reg_path, bold_path = font_pair
            self.add_font("AppFont", "", str(reg_path))
            self.add_font("AppFont", "B", str(bold_path))
            self.app_font = "AppFont"
            self.unicode_enabled = True
        else:
            self.app_font = "Helvetica"
            self.unicode_enabled = False

    def txt(self, value: object) -> str:
        return _clean_pdf_text(value, self.unicode_enabled)

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font(self.app_font, "B", 8)
        self.set_text_color(*MUTED_RGB)
        self.cell(
            0,
            6,
            self.txt(f"AI Startup Research & Validation Report  |  {self.report_title[:65]}"),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.set_draw_color(*BORDER_RGB)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(4)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font(self.app_font, "", 8)
        self.set_text_color(*MUTED_RGB)
        self.cell(
            0,
            6,
            self.txt(f"Page {self.page_no()}  |  Real sources & AI estimates are labeled separately"),
            align="C",
        )

    def section_heading(self, title: str, tag: str = "") -> None:
        self.ln(3)
        self.set_fill_color(*LIGHT_BG_RGB)
        self.set_text_color(*PRIMARY_RGB)
        self.set_font(self.app_font, "B", 11.5)
        label = f"  {title}" + (f"   [{tag}]" if tag else "")
        self.cell(
            self.epw,
            8,
            self.txt(label),
            fill=True,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        self.ln(2)

    def body_text(self, text: str, size: float = 9.5) -> None:
        self.set_font(self.app_font, "", size)
        self.set_text_color(*PRIMARY_RGB)
        self.set_x(self.l_margin)
        self.multi_cell(self.epw, 5.2, self.txt(text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(1)

    def bullet_list(self, items: list[str], empty_message: str = "None recorded.") -> None:
        if not items:
            self.body_text(empty_message, size=9)
            return
        self.set_font(self.app_font, "", 9.2)
        self.set_text_color(*PRIMARY_RGB)
        for item in items:
            self.set_x(self.l_margin + 2)
            self.multi_cell(
                self.epw - 2,
                5,
                self.txt(f"- {item}"),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
        self.ln(1)

    def link_line(self, url: str, prefix: str = "Source: ") -> None:
        if not url or not url.startswith(("http://", "https://")):
            return
        self.set_x(self.l_margin + 2)
        self.set_font(self.app_font, "", 8.2)
        self.set_text_color(*MUTED_RGB)
        prefix_w = self.get_string_width(self.txt(prefix))
        self.cell(prefix_w, 4.5, self.txt(prefix))
        self.set_text_color(*ACCENT_RGB)
        label = _short_link_label(url, 80)
        self.cell(
            self.epw - 2 - prefix_w,
            4.5,
            self.txt(label),
            link=url,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )


def generate_pdf_bytes(record: ResearchRunRecord) -> bytes:
    """Generate a branded, Unicode-safe executive PDF report in memory (no temp files)."""
    pdf = _ResearchPDF(record.input_data.startup_idea)
    pdf.add_page()

    inp = record.input_data
    ai = record.ai_analysis
    sc = ai.scorecard
    rev = record.revenue_estimate

    # --- Branded cover banner ---
    pdf.set_fill_color(*PRIMARY_RGB)
    pdf.rect(pdf.l_margin, pdf.t_margin, pdf.epw, 30, style="F")
    pdf.set_xy(pdf.l_margin + 5, pdf.t_margin + 4)
    pdf.set_font(pdf.app_font, "", 8.5)
    pdf.set_text_color(191, 219, 254)
    pdf.cell(pdf.epw - 10, 5, pdf.txt("AI STARTUP RESEARCH & VALIDATION AGENT  |  EXECUTIVE REPORT"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.set_x(pdf.l_margin + 5)
    pdf.set_font(pdf.app_font, "B", 15)
    pdf.set_text_color(255, 255, 255)
    pdf.multi_cell(pdf.epw - 10, 7, pdf.txt(inp.startup_idea), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_y(pdf.t_margin + 34)

    # --- Metadata strip ---
    pdf.set_font(pdf.app_font, "", 8.8)
    pdf.set_text_color(*MUTED_RGB)
    meta_line = (
        f"Generated (UTC): {record.created_at}   |   "
        f"Region: {inp.target_region}   |   "
        f"Model: {ai.model_used or 'N/A'}   |   "
        f"Live Sources: {len(record.sources)}"
    )
    pdf.multi_cell(pdf.epw, 5, pdf.txt(meta_line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(1)

    # --- Transparency banner ---
    pdf.set_fill_color(*WARN_BG_RGB)
    pdf.set_text_color(*WARN_TEXT_RGB)
    pdf.set_font(pdf.app_font, "", 8.3)
    pdf.set_x(pdf.l_margin)
    pdf.multi_cell(
        pdf.epw,
        4.8,
        pdf.txt(
            "Data Transparency Notice: Sections tagged [REAL SOURCES] come from live URLs fetched "
            "during research. Sections tagged [AI ESTIMATE] are generated by Gemini for analysis only. "
            "Sections tagged [CALCULATED MATH] are computed deterministically by Python Decimal formulas."
        ),
        fill=True,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)

    # --- Startup Overview ---
    pdf.section_heading("1. Startup Overview & Inputs", "USER INPUT + AI SUMMARY")
    overview_rows = [
        ("Target Audience", inp.target_audience),
        ("Pricing Model", f"{inp.pricing_model} (target: {_fmt_money(inp.estimated_monthly_price_usd)}/mo)"),
        ("Starting Budget", _fmt_money(inp.budget_usd)),
        ("Overall Score", f"{sc.overall_score:.1f} / 100  —  {sc.verdict}"),
        ("User Notes", inp.notes or "None provided."),
    ]
    for label, value in overview_rows:
        pdf.set_x(pdf.l_margin)
        pdf.set_font(pdf.app_font, "B", 9)
        pdf.set_text_color(*PRIMARY_RGB)
        pdf.cell(42, 5.2, pdf.txt(label + ":"))
        pdf.set_font(pdf.app_font, "", 9)
        pdf.multi_cell(pdf.epw - 42, 5.2, pdf.txt(value), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    pdf.ln(1)
    pdf.body_text(f"Executive Summary [AI ESTIMATE]: {ai.executive_summary}")
    pdf.body_text(f"Market Overview [REAL SOURCES + AI]: {ai.market_overview}")
    if ai.source_quality_note:
        pdf.set_font(pdf.app_font, "", 8.5)
        pdf.set_text_color(*MUTED_RGB)
        pdf.multi_cell(pdf.epw, 4.7, pdf.txt(f"Evidence Quality Note: {ai.source_quality_note}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # --- Scorecard ---
    pdf.section_heading("2. Validation Scorecard", "AI ESTIMATE + PYTHON WEIGHTED SCORE")
    dimensions = [
        ("Problem Urgency (22%)", sc.problem_urgency),
        ("Market Demand (22%)", sc.market_demand),
        ("Competitive Whitespace (14%)", sc.competitive_whitespace),
        ("Differentiation Strength (16%)", sc.differentiation_strength),
        ("Monetization Potential (16%)", sc.monetization_potential),
        ("Execution Feasibility (10%)", sc.execution_feasibility),
    ]
    for name, dim in dimensions:
        pdf.set_x(pdf.l_margin)
        pdf.set_fill_color(*LIGHT_BG_RGB)
        pdf.set_font(self_font := pdf.app_font, "B", 9)
        pdf.set_text_color(*PRIMARY_RGB)
        pdf.cell(pdf.epw - 22, 5.6, pdf.txt(f"  {name}"), fill=True)
        pdf.set_text_color(*ACCENT_RGB)
        pdf.cell(22, 5.6, pdf.txt(f"{dim.score} / 10  "), fill=True, align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font(self_font, "", 8.7)
        pdf.set_text_color(*PRIMARY_RGB)
        pdf.multi_cell(pdf.epw, 4.7, pdf.txt(f"  {dim.rationale}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if dim.key_evidence:
            pdf.set_text_color(*MUTED_RGB)
            pdf.set_font(self_font, "", 8.2)
            pdf.multi_cell(pdf.epw, 4.4, pdf.txt(f"  Evidence: {dim.key_evidence}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(0.8)
    pdf.body_text(f"Verdict Summary: {sc.summary}", size=9)

    # --- Competitors ---
    pdf.section_heading("3. Competitor Landscape", "REAL SOURCES + AI SYNTHESIS")
    if not ai.competitors:
        pdf.body_text("No competitors were grounded in the retrieved sources for this run.", size=9)
    for comp in ai.competitors:
        pdf.set_font(pdf.app_font, "B", 9.8)
        pdf.set_text_color(*PRIMARY_RGB)
        pdf.cell(pdf.epw, 5.5, pdf.txt(comp.name), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.body_text(comp.summary, size=8.9)
        details = []
        if comp.target_customer:
            details.append(f"Target: {comp.target_customer}")
        details.append(f"Pricing: {comp.pricing_notes}")
        pdf.body_text(" | ".join(details), size=8.5)
        if comp.strengths:
            pdf.body_text("Strengths: " + "; ".join(comp.strengths), size=8.5)
        if comp.weaknesses:
            pdf.body_text("Weaknesses: " + "; ".join(comp.weaknesses), size=8.5)
        if comp.differentiation_opportunity:
            pdf.body_text("Opportunity: " + comp.differentiation_opportunity, size=8.5)
        if comp.url:
            pdf.link_line(comp.url, prefix="Primary link: ")
        for u in comp.evidence_urls:
            if u != comp.url:
                pdf.link_line(u, prefix="Evidence: ")
        pdf.ln(1.5)

    # --- Demand Signals ---
    pdf.section_heading("4. Market Demand & Pain Points", "REAL SOURCES + AI SYNTHESIS")
    if not ai.demand_signals:
        pdf.body_text("No demand signals were extracted for this run.", size=9)
    for sig in ai.demand_signals:
        pdf.set_font(pdf.app_font, "B", 9.5)
        pdf.set_text_color(*PRIMARY_RGB)
        pdf.cell(pdf.epw, 5.3, pdf.txt(f"{sig.theme}  (Severity: {sig.severity}/5)"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.body_text(f"Pain point: {sig.pain_point}", size=8.9)
        pdf.body_text(f"Evidence summary: {sig.evidence_summary}", size=8.7)
        for u in sig.evidence_urls:
            pdf.link_line(u, prefix="Evidence: ")
        pdf.ln(1.2)

    # --- Revenue Scenarios ---
    pdf.section_heading("5. Revenue Scenarios (Month 12 Run-Rate)", "CALCULATED MATH")
    a = rev.assumptions
    pdf.body_text(
        f"Assumptions [AI ESTIMATE]: Price={_fmt_money(a.monthly_price_usd)}/mo | "
        f"Fixed Cost={_fmt_money(a.monthly_fixed_cost_usd)}/mo | "
        f"Variable Cost/Cust={_fmt_money(a.variable_cost_per_customer_usd)}/mo | "
        f"Monthly Churn={a.monthly_churn_rate_pct:.1f}%",
        size=8.6,
    )
    if a.rationale:
        pdf.body_text(f"Assumption rationale: {a.rationale}", size=8.3)

    col_widths = [28, 17, 25, 27, 25, 25, 21, 14]  # sums to 182mm (A4 210 - 28 margins)
    headers = ["Scenario", "Cust.", "MRR", "ARR", "Cost/mo", "Profit/mo", "LTV", "BE"]
    pdf.set_fill_color(*PRIMARY_RGB)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font(pdf.app_font, "B", 8.2)
    for w, h in zip(col_widths, headers):
        pdf.cell(w, 6.2, pdf.txt(h), fill=True, border=1, align="C")
    pdf.ln()

    pdf.set_font(pdf.app_font, "", 8.1)
    for idx, sc_row in enumerate(rev.scenarios):
        bg = LIGHT_BG_RGB if idx % 2 == 1 else (255, 255, 255)
        pdf.set_fill_color(*bg)
        pdf.set_text_color(*PRIMARY_RGB)
        row_vals = [
            sc_row.scenario_name,
            _fmt_int(sc_row.customers_month_12),
            _fmt_money(sc_row.mrr_usd),
            _fmt_money(sc_row.arr_usd),
            _fmt_money(sc_row.monthly_cost_usd),
            _fmt_money(sc_row.monthly_profit_usd),
            _fmt_money(sc_row.estimated_ltv_usd),
            _fmt_int(sc_row.break_even_customers),
        ]
        for col_idx, (w, val) in enumerate(zip(col_widths, row_vals)):
            align = "L" if col_idx == 0 else "R"
            pdf.cell(w, 5.8, pdf.txt(val), fill=True, border=1, align=align)
        pdf.ln()
        if sc_row.notes:
            pdf.set_font(pdf.app_font, "", 7.8)
            pdf.set_text_color(*WARN_TEXT_RGB)
            pdf.multi_cell(pdf.epw, 4.2, pdf.txt(f"  Note ({sc_row.scenario_name}): {sc_row.notes}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            pdf.set_font(pdf.app_font, "", 8.1)

    pdf.ln(1)
    pdf.set_font(pdf.app_font, "", 8.0)
    pdf.set_text_color(*MUTED_RGB)
    pdf.multi_cell(pdf.epw, 4.3, pdf.txt(f"Disclaimer: {rev.disclaimer}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # --- Risks, MVP Features, Validation Experiments ---
    pdf.section_heading("6. Key Risks", "AI ESTIMATE")
    pdf.bullet_list(ai.key_risks, "No risks listed.")

    pdf.section_heading("7. Recommended MVP Features", "AI ESTIMATE")
    pdf.bullet_list(ai.recommended_mvp_features, "No MVP features listed.")

    pdf.section_heading("8. Validation Experiments (Test Before Building)", "AI ESTIMATE")
    pdf.bullet_list(ai.validation_experiments, "No validation experiments listed.")

    # --- Live Sources Appendix ---
    pdf.section_heading("9. Retrieved Live Research Sources", "REAL SOURCES")
    if not record.sources:
        pdf.body_text("No live sources were retrieved during this run.", size=9)
    for idx, src in enumerate(record.sources, start=1):
        pdf.set_font(pdf.app_font, "B", 8.8)
        pdf.set_text_color(*PRIMARY_RGB)
        header_text = f"[{idx}] ({src.source_type.upper()}) {src.title}"
        pdf.multi_cell(pdf.epw, 4.8, pdf.txt(header_text), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        if src.snippet:
            pdf.set_font(pdf.app_font, "", 8.2)
            pdf.set_text_color(*MUTED_RGB)
            pdf.multi_cell(pdf.epw, 4.4, pdf.txt(src.snippet), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.link_line(src.url, prefix=f"Retrieved {src.retrieved_at}: ")
        pdf.ln(1)

    return bytes(pdf.output())


def _style_table_header(ws, row_idx: int, col_count: int) -> None:
    """Apply dark slate header styling across row_idx."""
    for col_idx in range(1, col_count + 1):
        cell = ws.cell(row=row_idx, column=col_idx)
        cell.fill = EXCEL_HEADER_FILL
        cell.font = EXCEL_HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        cell.border = EXCEL_THIN_BORDER
    ws.row_dimensions[row_idx].height = 24


def _set_hyperlink_cell(cell, url: str) -> None:
    """Attach a clickable hyperlink only for valid http(s) URLs."""
    if url and url.startswith(("http://", "https://")):
        cell.value = url
        cell.hyperlink = url
        cell.font = EXCEL_LINK_FONT
    else:
        cell.value = "N/A"
        cell.font = EXCEL_BODY_FONT


def _auto_fit_columns(ws, min_width: int = 12, max_width: int = 58) -> None:
    """Estimate readable column widths safely across populated rows."""
    for col_cells in ws.columns:
        col_idx = col_cells[0].column
        longest = 0
        for cell in col_cells:
            val = cell.value
            if val is None:
                continue
            text = str(val)
            # Only consider the longest single line for wrapped cells.
            line_max = max((len(line) for line in text.splitlines()), default=0)
            if line_max > longest:
                longest = line_max
        ws.column_dimensions[get_column_letter(col_idx)].width = max(
            min_width, min(max_width, longest + 3)
        )


def _apply_body_style(ws, start_row: int, end_row: int, col_count: int) -> None:
    for r in range(start_row, end_row + 1):
        fill = EXCEL_ALT_FILL if (r - start_row) % 2 == 1 else None
        for c in range(1, col_count + 1):
            cell = ws.cell(row=r, column=c)
            if cell.hyperlink is None:
                cell.font = EXCEL_BODY_FONT
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = EXCEL_THIN_BORDER
            if fill is not None:
                cell.fill = fill


def generate_excel_bytes(record: ResearchRunRecord) -> bytes:
    """Generate a professionally formatted 7-sheet Excel workbook in memory."""
    wb = Workbook()
    inp = record.input_data
    ai = record.ai_analysis
    sc = ai.scorecard
    rev = record.revenue_estimate

    # 1. Overview
    ws_ov = wb.active
    ws_ov.title = EXCEL_SHEET_NAMES[0]
    ws_ov.append(["AI Startup Research & Validation Report", ""])
    ws_ov.merge_cells("A1:B1")
    ws_ov["A1"].font = EXCEL_TITLE_FONT
    ws_ov.row_dimensions[1].height = 28

    ws_ov.append(["Field", "Value"])
    _style_table_header(ws_ov, 2, 2)

    overview_rows = [
        ("Created (UTC)", record.created_at),
        ("Startup Idea", inp.startup_idea),
        ("Target Audience", inp.target_audience),
        ("Target Region", inp.target_region),
        ("Pricing Model", inp.pricing_model),
        ("Target Monthly Price (USD)", inp.estimated_monthly_price_usd),
        ("Starting Budget (USD)", inp.budget_usd),
        ("User Notes", inp.notes or "None provided"),
        ("AI Model Used", ai.model_used or "N/A"),
        ("Live Sources Retrieved", len(record.sources)),
        ("Overall Validation Score (0-100)", sc.overall_score),
        ("Verdict [AI Estimate + Python Score]", sc.verdict),
        ("Executive Summary [AI Estimate]", ai.executive_summary),
        ("Market Overview [Real Sources + AI]", ai.market_overview),
        ("Evidence Quality Note", ai.source_quality_note or "None"),
        ("Financial Disclaimer", rev.disclaimer),
    ]
    for label, value in overview_rows:
        ws_ov.append([label, value])
    _apply_body_style(ws_ov, 3, ws_ov.max_row, 2)
    for r in range(3, ws_ov.max_row + 1):
        ws_ov.cell(row=r, column=1).font = EXCEL_BOLD_FONT
    ws_ov.cell(row=8, column=2).number_format = "$#,##0.00"
    ws_ov.cell(row=9, column=2).number_format = "$#,##0.00"
    ws_ov.cell(row=13, column=2).number_format = "0.0"
    ws_ov.column_dimensions["A"].width = 34
    ws_ov.column_dimensions["B"].width = 76
    ws_ov.freeze_panes = "A3"

    # 2. Scorecard
    ws_sc = wb.create_sheet(EXCEL_SHEET_NAMES[1])
    ws_sc.append(["Dimension", "Weight", "Score (1-10)", "Weighted Points (of 100)", "Rationale", "Key Evidence", "Data Origin"])
    _style_table_header(ws_sc, 1, 7)

    dims = [
        ("Problem Urgency", 0.22, sc.problem_urgency),
        ("Market Demand", 0.22, sc.market_demand),
        ("Competitive Whitespace", 0.14, sc.competitive_whitespace),
        ("Differentiation Strength", 0.16, sc.differentiation_strength),
        ("Monetization Potential", 0.16, sc.monetization_potential),
        ("Execution Feasibility", 0.10, sc.execution_feasibility),
    ]
    for name, weight, dim in dims:
        ws_sc.append([name, weight, dim.score, round(dim.score * weight * 10, 2), dim.rationale, dim.key_evidence or "Not specified", "ai_estimate"])
    ws_sc.append(["TOTAL / VERDICT", 1.0, "", sc.overall_score, sc.verdict, sc.summary, "calculated_from_assumptions"])
    _apply_body_style(ws_sc, 2, ws_sc.max_row, 7)
    for r in range(2, 8):
        ws_sc.cell(row=r, column=2).number_format = "0%"
        ws_sc.cell(row=r, column=3).number_format = "0"
        ws_sc.cell(row=r, column=4).number_format = "0.0"
    total_row = ws_sc.max_row
    for c in range(1, 8):
        ws_sc.cell(row=total_row, column=c).font = EXCEL_BOLD_FONT
        ws_sc.cell(row=total_row, column=c).fill = EXCEL_SECTION_FILL
    ws_sc.cell(row=total_row, column=2).number_format = "0%"
    ws_sc.cell(row=total_row, column=4).number_format = "0.0"
    ws_sc.freeze_panes = "A2"
    _auto_fit_columns(ws_sc)

    # 3. Competitors
    ws_comp = wb.create_sheet(EXCEL_SHEET_NAMES[2])
    ws_comp.append(["Name", "Primary URL", "Summary", "Target Customer", "Pricing Notes", "Strengths", "Weaknesses", "Differentiation Opportunity", "Evidence URLs", "Data Origin"])
    _style_table_header(ws_comp, 1, 10)
    if ai.competitors:
        for comp in ai.competitors:
            ws_comp.append([
                comp.name,
                "",
                comp.summary,
                comp.target_customer or "Not specified",
                comp.pricing_notes,
                "; ".join(comp.strengths) or "None listed",
                "; ".join(comp.weaknesses) or "None listed",
                comp.differentiation_opportunity or "Not specified",
                "\n".join(comp.evidence_urls) or "None",
                comp.data_origin,
            ])
            _set_hyperlink_cell(ws_comp.cell(row=ws_comp.max_row, column=2), comp.url)
        _apply_body_style(ws_comp, 2, ws_comp.max_row, 10)
    else:
        ws_comp.append(["No competitors retrieved", "N/A", "No grounded competitor entries for this run.", "", "", "", "", "", "", ""])
        _apply_body_style(ws_comp, 2, 2, 10)
    ws_comp.freeze_panes = "A2"
    _auto_fit_columns(ws_comp)

    # 4. Demand Signals
    ws_dem = wb.create_sheet(EXCEL_SHEET_NAMES[3])
    ws_dem.append(["Theme", "Pain Point", "Severity (1-5)", "Evidence Summary", "Primary Evidence URL", "All Evidence URLs", "Data Origin"])
    _style_table_header(ws_dem, 1, 7)
    if ai.demand_signals:
        for sig in ai.demand_signals:
            first_url = sig.evidence_urls[0] if sig.evidence_urls else ""
            ws_dem.append([
                sig.theme,
                sig.pain_point,
                sig.severity,
                sig.evidence_summary,
                "",
                "\n".join(sig.evidence_urls) or "None",
                sig.data_origin,
            ])
            _set_hyperlink_cell(ws_dem.cell(row=ws_dem.max_row, column=5), first_url)
            ws_dem.cell(row=ws_dem.max_row, column=3).number_format = "0"
        _apply_body_style(ws_dem, 2, ws_dem.max_row, 7)
    else:
        ws_dem.append(["No demand signals", "None extracted for this run.", "", "", "N/A", "", ""])
        _apply_body_style(ws_dem, 2, 2, 7)
    ws_dem.freeze_panes = "A2"
    _auto_fit_columns(ws_dem)

    # 5. Revenue Scenarios
    ws_rev = wb.create_sheet(EXCEL_SHEET_NAMES[4])
    ws_rev.append(["Scenario", "Customers (Mo 12)", "MRR (USD)", "ARR (USD)", "Monthly Cost (USD)", "Monthly Profit (USD)", "Annual Profit Est. (USD)", "Estimated LTV (USD)", "Break-Even Customers", "Notes", "Data Origin"])
    _style_table_header(ws_rev, 1, 11)
    for sc_row in rev.scenarios:
        ws_rev.append([
            sc_row.scenario_name,
            sc_row.customers_month_12,
            sc_row.mrr_usd,
            sc_row.arr_usd,
            sc_row.monthly_cost_usd,
            sc_row.monthly_profit_usd,
            sc_row.annual_profit_estimate_usd,
            sc_row.estimated_ltv_usd if sc_row.estimated_ltv_usd is not None else "N/A",
            sc_row.break_even_customers if sc_row.break_even_customers is not None else "N/A",
            sc_row.notes or "",
            sc_row.data_origin,
        ])
        r = ws_rev.max_row
        ws_rev.cell(row=r, column=2).number_format = "#,##0"
        for money_col in (3, 4, 5, 6, 7):
            ws_rev.cell(row=r, column=money_col).number_format = "$#,##0.00"
        if sc_row.estimated_ltv_usd is not None:
            ws_rev.cell(row=r, column=8).number_format = "$#,##0.00"
        if sc_row.break_even_customers is not None:
            ws_rev.cell(row=r, column=9).number_format = "#,##0"
    _apply_body_style(ws_rev, 2, ws_rev.max_row, 11)

    # Explicit assumptions block beneath scenarios
    a = rev.assumptions
    start_a = ws_rev.max_row + 2
    ws_rev.cell(row=start_a, column=1, value="Explicit Financial Assumptions [AI Estimate]").font = EXCEL_BOLD_FONT
    ws_rev.cell(row=start_a, column=1).fill = EXCEL_SECTION_FILL
    ws_rev.cell(row=start_a, column=2).fill = EXCEL_SECTION_FILL
    assumptions_rows = [
        ("Monthly Price (USD)", a.monthly_price_usd, "$#,##0.00"),
        ("Monthly Fixed Cost (USD)", a.monthly_fixed_cost_usd, "$#,##0.00"),
        ("Variable Cost / Customer (USD)", a.variable_cost_per_customer_usd, "$#,##0.00"),
        ("Monthly Churn Rate (%)", a.monthly_churn_rate_pct / 100.0, "0.0%"),
        ("Rationale", a.rationale or "Not provided", None),
        ("Disclaimer", rev.disclaimer, None),
    ]
    for offset, (label, val, num_fmt) in enumerate(assumptions_rows, start=1):
        rr = start_a + offset
        ws_rev.cell(row=rr, column=1, value=label).font = EXCEL_BOLD_FONT
        val_cell = ws_rev.cell(row=rr, column=2, value=val)
        val_cell.font = EXCEL_BODY_FONT
        val_cell.alignment = Alignment(wrap_text=True, vertical="top")
        if num_fmt:
            val_cell.number_format = num_fmt
        ws_rev.cell(row=rr, column=1).border = EXCEL_THIN_BORDER
        val_cell.border = EXCEL_THIN_BORDER
    ws_rev.freeze_panes = "A2"
    _auto_fit_columns(ws_rev)

    # 6. Live Sources
    ws_src = wb.create_sheet(EXCEL_SHEET_NAMES[5])
    ws_src.append(["#", "Source Type", "Title", "URL", "Snippet", "Published At", "Retrieved At (UTC)", "Data Origin"])
    _style_table_header(ws_src, 1, 8)
    if record.sources:
        for idx, src in enumerate(record.sources, start=1):
            ws_src.append([
                idx,
                src.source_type,
                src.title,
                "",
                src.snippet,
                src.published_at or "Unknown",
                src.retrieved_at,
                src.data_origin,
            ])
            _set_hyperlink_cell(ws_src.cell(row=ws_src.max_row, column=4), src.url)
        _apply_body_style(ws_src, 2, ws_src.max_row, 8)
    else:
        ws_src.append([0, "none", "No live sources retrieved during this run.", "N/A", "", "", "", "real_source"])
        _apply_body_style(ws_src, 2, 2, 8)
    ws_src.freeze_panes = "A2"
    _auto_fit_columns(ws_src)

    # 7. MVP & Experiments
    ws_mvp = wb.create_sheet(EXCEL_SHEET_NAMES[6])
    ws_mvp.append(["Category", "Item", "Data Origin"])
    _style_table_header(ws_mvp, 1, 3)
    rows_mvp: list[tuple[str, str]] = []
    for item in ai.key_risks:
        rows_mvp.append(("Key Risk", item))
    for item in ai.recommended_mvp_features:
        rows_mvp.append(("Recommended MVP Feature", item))
    for item in ai.validation_experiments:
        rows_mvp.append(("Validation Experiment", item))
    if rows_mvp:
        for cat, text in rows_mvp:
            ws_mvp.append([cat, text, "ai_estimate"])
        _apply_body_style(ws_mvp, 2, ws_mvp.max_row, 3)
    else:
        ws_mvp.append(["None", "No risks, MVP features, or experiments listed.", "ai_estimate"])
        _apply_body_style(ws_mvp, 2, 2, 3)
    ws_mvp.freeze_panes = "A2"
    _auto_fit_columns(ws_mvp)

    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
