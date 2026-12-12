"""Coordinate-based PDF form generator using ReportLab and pypdf.

Supports both:
1. Overlaying answers onto an administrator-uploaded official CCRO PDF template
   at exact configured (page, x, y, width, font_size) coordinates.
2. Generating a clearly labeled Sample Request Form PDF when official templates
   are not yet uploaded.
"""

import hashlib
from io import BytesIO
from pathlib import Path
from typing import Any

from pypdf import PdfReader, PdfWriter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LEGAL, LETTER
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

from app.config import Settings
from app.models import FormField, RequestSession


PAGE_SIZES = {
    "LETTER": LETTER,
    "LEGAL": LEGAL,
    "A4": A4,
}

MAROON = colors.HexColor("#800000")
CHARCOAL = colors.HexColor("#222222")
MUTED = colors.HexColor("#555555")
CREAM = colors.HexColor("#FFF9F0")
BORDER = colors.HexColor("#CCCCCC")
WARN_BG = colors.HexColor("#FFF3CD")
WARN_BORDER = colors.HexColor("#8A5300")


def _draw_wrapped_text(
    c: canvas.Canvas,
    text: str,
    x: float,
    y: float,
    max_width: float,
    font_name: str,
    font_size: float,
    align: str = "left",
    max_lines: int = 3,
) -> None:
    """Draw text wrapped cleanly within max_width so adjacent fields never overlap."""
    c.setFont(font_name, font_size)
    lines = simpleSplit(text or "", font_name, font_size, max(40.0, max_width))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        if len(lines[-1]) > 3:
            lines[-1] = lines[-1][:-3] + "..."

    line_height = font_size * 1.25
    for idx, line in enumerate(lines):
        curr_y = y - idx * line_height
        if align == "right":
            c.drawRightString(x + max_width, curr_y, line)
        elif align == "center":
            c.drawCentredString(x + max_width / 2.0, curr_y, line)
        else:
            c.drawString(x, curr_y, line)


def _build_overlay_pdf(
    page_sizes: list[tuple[float, float]],
    fields: list[FormField],
    answers_by_field_id: dict[int, str],
) -> BytesIO:
    """Build a transparent overlay PDF matching each page's dimensions."""
    buf = BytesIO()
    c = canvas.Canvas(buf)

    fields_by_page: dict[int, list[FormField]] = {}
    for field in fields:
        layout = field.pdf_layout or {}
        page_num = int(layout.get("page", 1))
        fields_by_page.setdefault(page_num, []).append(field)

    for page_idx, (pw, ph) in enumerate(page_sizes, start=1):
        c.setPageSize((pw, ph))
        c.setFillColor(CHARCOAL)
        for field in fields_by_page.get(page_idx, []):
            layout: dict[str, Any] = field.pdf_layout or {}
            x = float(layout.get("x", 180))
            y = float(layout.get("y", 600))
            width = float(layout.get("width", 350))
            font_size = float(layout.get("font_size", 10.5))
            align = str(layout.get("align", "left"))
            val = answers_by_field_id.get(field.id, "")
            if val:
                _draw_wrapped_text(
                    c,
                    val,
                    x=x,
                    y=y,
                    max_width=width,
                    font_name="Helvetica-Bold",
                    font_size=font_size,
                    align=align,
                )
        c.showPage()

    c.save()
    buf.seek(0)
    return buf


def _generate_sample_layout_pdf(
    output_path: Path,
    session: RequestSession,
    fields: list[FormField],
    answers_by_field_id: dict[int, str],
) -> None:
    """Generate a structured, clearly labeled Sample Request Form PDF."""
    page_size = PAGE_SIZES.get(session.template.paper_size.upper(), LETTER)
    pw, ph = page_size
    c = canvas.Canvas(str(output_path), pagesize=page_size)
    c.setTitle(f"GabAI Request Form - {session.reference_code}")

    def draw_header(page_num: int) -> None:
        # Top Maroon Header Bar
        c.setFillColor(MAROON)
        c.rect(0, ph - 74, pw, 74, fill=1, stroke=0)

        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 14)
        c.drawString(42, ph - 32, "CITY CIVIL REGISTRAR'S OFFICE - SANTO TOMAS CITY, BATANGAS")
        c.setFont("Helvetica", 10)
        c.drawString(42, ph - 50, "GabAI Assisted Civil Registry Request Form (Typed Print-Ready Copy)")
        c.drawRightString(pw - 42, ph - 50, f"Page {page_num}")

        # Sample Template Notice Banner
        if session.template.is_sample_template:
            c.setFillColor(WARN_BG)
            c.setStrokeColor(WARN_BORDER)
            c.rect(42, ph - 106, pw - 84, 24, fill=1, stroke=1)
            c.setFillColor(WARN_BORDER)
            c.setFont("Helvetica-Bold", 8.5)
            c.drawCentredString(
                pw / 2.0,
                ph - 97,
                "SAMPLE FORM TEMPLATE FOR TESTING ONLY — REPLACE WITH OFFICIAL CCRO FORM IN ADMIN SETTINGS",
            )

        # Reference metadata box
        meta_y = ph - 144
        c.setFillColor(CREAM)
        c.setStrokeColor(BORDER)
        c.rect(42, meta_y, pw - 84, 30, fill=1, stroke=1)

        c.setFillColor(CHARCOAL)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(52, meta_y + 11, f"Reference No.: {session.reference_code}")
        doc_name = session.template.document_type.name_en if session.template.document_type else session.template.name
        c.drawString(220, meta_y + 11, f"Form: {doc_name}")
        c.setFont("Helvetica", 9)
        c.drawRightString(pw - 52, meta_y + 11, f"Generated: {session.updated_at.strftime('%Y-%m-%d %H:%M UTC')}")

    def draw_footer() -> None:
        c.setStrokeColor(MAROON)
        c.line(42, 92, pw - 42, 92)
        c.setFillColor(CHARCOAL)
        c.setFont("Helvetica-Bold", 9)
        c.drawString(42, 76, "FOR CITY CIVIL REGISTRAR STAFF VERIFICATION ONLY:")
        c.setFont("Helvetica", 8.5)
        c.drawString(42, 62, "Verified by (Staff Signature & Name): ____________________________________   Date: ______________")
        c.setFillColor(MUTED)
        c.setFont("Helvetica-Oblique", 8)
        c.drawString(
            42,
            40,
            "Reminder: GabAI prepares your typed request form only. Staff must manually review and verify this printed form and supporting IDs.",
        )

    page_num = 1
    draw_header(page_num)

    # Place fields cleanly using configured y-coordinates when on page 1, or paginate gracefully
    curr_y = ph - 172
    row_min_y = 115

    for field in fields:
        layout = field.pdf_layout or {}
        ans_text = answers_by_field_id.get(field.id, "").strip() or "— (Not Provided / Hindi Nilagyan) —"
        label = field.label_en if session.language == "en" else field.label_fil
        font_size = float(layout.get("font_size", 10.5))
        width = float(layout.get("width", pw - 275))

        wrapped_lines = simpleSplit(ans_text, "Helvetica-Bold", font_size, max(120.0, width))
        row_height = max(32.0, 14.0 + len(wrapped_lines[:3]) * (font_size * 1.28))

        if curr_y - row_height < row_min_y:
            draw_footer()
            c.showPage()
            page_num += 1
            draw_header(page_num)
            curr_y = ph - 172

        # Row container
        c.setStrokeColor(BORDER)
        c.setFillColor(colors.white)
        c.rect(42, curr_y - row_height + 10, pw - 84, row_height, fill=1, stroke=1)

        label_x = float(layout.get("label_x", 52))
        val_x = float(layout.get("x", 235))

        c.setFillColor(MUTED)
        _draw_wrapped_text(
            c,
            f"{label}:",
            x=label_x,
            y=curr_y - 4,
            max_width=max(100.0, val_x - label_x - 12),
            font_name="Helvetica-Bold",
            font_size=9.0,
            max_lines=2,
        )

        c.setFillColor(CHARCOAL)
        _draw_wrapped_text(
            c,
            ans_text,
            x=val_x,
            y=curr_y - 4,
            max_width=width,
            font_name="Helvetica-Bold",
            font_size=font_size,
            align=str(layout.get("align", "left")),
            max_lines=3,
        )

        curr_y -= row_height + 6

    draw_footer()
    c.save()


def generate_request_pdf(session: RequestSession, settings: Settings) -> tuple[Path, str, str, bool]:
    """Generate a PDF for the given request session and return (path, file_name, sha256, is_sample)."""
    fields = sorted([f for f in session.template.fields if f.is_active], key=lambda f: (f.sort_order, f.id))
    answers_by_field_id = {
        ans.field_id: (ans.normalized_value or ans.answer_value or "").strip()
        for ans in session.answers
    }

    safe_ref = "".join(ch for ch in session.reference_code if ch.isalnum() or ch in ("-", "_"))
    file_name = f"GabAI_{safe_ref}.pdf"
    output_path = settings.generated_dir_path / file_name

    official_path = Path(session.template.official_pdf_path) if session.template.official_pdf_path else None
    used_sample = True

    if official_path and official_path.is_file():
        reader = PdfReader(str(official_path))
        page_sizes = [(float(p.mediabox.width), float(p.mediabox.height)) for p in reader.pages]
        overlay_buf = _build_overlay_pdf(page_sizes, fields, answers_by_field_id)
        overlay_reader = PdfReader(overlay_buf)

        writer = PdfWriter(clone_from=reader)
        for idx, base_page in enumerate(writer.pages):
            if idx < len(overlay_reader.pages):
                base_page.merge_page(overlay_reader.pages[idx])

        with open(output_path, "wb") as f_out:
            writer.write(f_out)
        used_sample = bool(session.template.is_sample_template)
    else:
        _generate_sample_layout_pdf(output_path, session, fields, answers_by_field_id)
        used_sample = True

    sha256 = hashlib.sha256(output_path.read_bytes()).hexdigest()
    return output_path, file_name, sha256, used_sample
