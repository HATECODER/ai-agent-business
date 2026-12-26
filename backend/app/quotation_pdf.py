"""A quotation as a one-file PDF, in English and Bangla.

Bangla needs letter shaping (joined and reordered glyphs). ReportLab does that through
uharfbuzz when a font is registered as ``shapable``; the font is bundled (SIL OFL 1.1).
"""

from __future__ import annotations

from functools import cache
from html import escape
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from backend.app.business_date import BUSINESS_TIMEZONE
from backend.app.business_profile import BusinessProfile
from backend.app.quotations import Quotation, taka

_FONTS = Path(__file__).parent / "assets" / "fonts"
_GREEN, _LINE, _GREY = colors.HexColor("#13795a"), colors.HexColor("#d5deda"), colors.HexColor("#55625c")


@cache
def _register_fonts() -> None:
    for name, file in (("Noto", "NotoSansBengali-Regular.ttf"), ("NotoBold", "NotoSansBengali-Bold.ttf")):
        pdfmetrics.registerFont(TTFont(name, str(_FONTS / file), shapable=True))


def _style(name: str, **changes) -> ParagraphStyle:
    return ParagraphStyle(name, **{"fontName": "Noto", "fontSize": 9.5, "leading": 14, "shaping": 1, **changes})


def quotation_pdf(quote: Quotation, profile: BusinessProfile | None) -> bytes:
    """Shows only the last 4 digits of the buyer's phone. Every value is escaped text."""
    _register_fonts()
    body, right = _style("body"), _style("right", alignment=TA_RIGHT)
    head = _style("head", fontName="NotoBold", textColor=colors.white)
    head_right = _style("head_right", parent=head, fontName="NotoBold", textColor=colors.white, alignment=TA_RIGHT)
    bold_right = _style("bold_right", fontName="NotoBold", alignment=TA_RIGHT)
    small = _style("small", fontSize=8.5, leading=12, textColor=_GREY)

    def cell(value: object, style: ParagraphStyle = body) -> Paragraph:
        return Paragraph(escape(str(value)), style)

    shop = profile.shop_name if profile else "Quotation"
    phone = f" (phone ending {quote.phone_last4})" if quote.phone_last4 else ""
    story = [
        cell(shop, _style("shop", fontName="NotoBold", fontSize=17, leading=24, textColor=_GREEN)),
        *([cell(profile.contact_info, small)] if profile and profile.contact_info else []),
        Spacer(1, 6 * mm),
        cell(f"Quotation · কোটেশন {quote.quote_key}", _style("title", fontName="NotoBold", fontSize=13, leading=19)),
        cell(f"For · প্রাপক: {quote.customer_name}{phone}"),
        cell(f"Date · তারিখ: {quote.created_at.astimezone(BUSINESS_TIMEZONE).date().isoformat()}"),
        cell(f"Valid until · মেয়াদ: {quote.valid_until.isoformat()}"),
        Spacer(1, 5 * mm),
    ]
    rows = [[cell("Product · পণ্য", head), cell("Qty · পরিমাণ", head_right), cell("Price · দাম (BDT)", head_right),
             cell("Total · মোট (BDT)", head_right)]]
    rows += [[cell(f"{line.product} ({line.sku})"), cell(line.quantity, right), cell(taka(line.unit_price_minor), right),
              cell(taka(line.line_total_minor), right)] for line in quote.lines]
    sums = [("Subtotal · উপমোট", taka(quote.subtotal_minor))]
    if quote.discount_minor:
        sums.append(("Discount · ছাড়", f"-{taka(quote.discount_minor)}"))
    rows += [["", "", cell(label, right), cell(value, right)] for label, value in sums]
    rows.append(["", "", cell("Total · সর্বমোট", bold_right), cell(f"BDT {taka(quote.total_minor)}", bold_right)])
    last_item = len(quote.lines)
    story.append(Table(rows, colWidths=[78 * mm, 26 * mm, 34 * mm, 36 * mm], repeatRows=1, style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), _GREEN), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 1), (-1, last_item), 0.5, _LINE), ("LINEABOVE", (2, -1), (-1, -1), 0.8, _GREEN),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)])))
    story.append(Spacer(1, 6 * mm))
    for label, value in (("Note · নোট", quote.note),
                         ("Delivery · ডেলিভারি", profile.delivery_info if profile else ""),
                         ("Payment · পেমেন্ট", profile.payment_methods if profile else "")):
        if value:
            story.append(cell(f"{label}: {value}"))
    story += [Spacer(1, 4 * mm), cell("Prices hold until the date above. Stock is not reserved until the order is "
                                      "confirmed. · উপরের তারিখ পর্যন্ত এই দাম থাকবে।", small)]
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4, title=f"Quotation {quote.quote_key}", author=shop,
                      leftMargin=18 * mm, rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=16 * mm).build(story)
    return buffer.getvalue()
