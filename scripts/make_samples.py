"""Creates every invoice in samples/, plus samples/README.md.

Run with:  python scripts/make_samples.py
Each vendor has its own layout and its own labels, like real life.
"""

import io
import random
import sys
from pathlib import Path

import pymupdf
from PIL import Image, ImageFilter
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

sys.path[:0] = [str(Path(__file__).parent.parent), str(Path(__file__).parent)]
from backend.seed import SAMPLES  # noqa: E402
from extra_samples import EXTRA, FOLDERS, readme  # noqa: E402

OUT = Path(__file__).parent.parent / "samples"
FILES = {s["id"]: s["file"] for s in SAMPLES}
WIDTH, HEIGHT = letter


def draw(spec: dict) -> bytes:
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=letter, invariant=1)
    c.setTitle(f"Invoice {spec['number']}")
    color, font = HexColor(spec["color"]), spec.get("font", "Helvetica")
    symbol = spec.get("symbol", "$")
    bold = {"Helvetica": "Helvetica-Bold", "Times-Roman": "Times-Bold", "Courier": "Courier-Bold"}[font]

    def text(x, y, value, size=10, face=font, fill="#1d2430", right=False):
        c.setFont(face, size)
        c.setFillColor(HexColor(fill) if isinstance(fill, str) else fill)
        (c.drawRightString if right else c.drawString)(x, y, value)

    # Header: three different styles
    if spec["style"] == "band":
        c.setFillColor(color)
        c.rect(0, HEIGHT - 96, WIDTH, 96, stroke=0, fill=1)
        text(48, HEIGHT - 50, spec["vendor"], 19, bold, "#ffffff")
        text(48, HEIGHT - 70, spec["address"], 9, font, "#ffffff")
    elif spec["style"] == "rule":
        text(48, HEIGHT - 56, spec["vendor"], 20, bold, color)
        text(48, HEIGHT - 73, spec["address"], 9)
        c.setStrokeColor(color)
        c.setLineWidth(2.5)
        c.line(48, HEIGHT - 88, WIDTH - 48, HEIGHT - 88)
    else:
        c.setFillColor(color)
        c.rect(0, 0, 14, HEIGHT, stroke=0, fill=1)
        text(48, HEIGHT - 56, spec["vendor"], 18, bold)
        text(48, HEIGHT - 73, spec["address"], 9)

    y = HEIGHT - 130
    text(48, y, spec.get("heading", "INVOICE"), 15, bold, color)
    for label, value in spec["facts"]:
        y -= 18
        text(48, y, f"{label}: {value}", 10)

    y -= 34
    text(48, y, "Bill to", 9, bold, color)
    for row in ("Halden Manufacturing", "2200 Foundry Road, Columbus, OH 43207"):
        y -= 14
        text(48, y, row, 10)

    # Line items
    y -= 40
    text(48, y, "Description", 9, bold, color)
    for x, label in ((360, "Qty"), (455, "Unit price"), (WIDTH - 48, "Amount")):
        text(x, y, label, 9, bold, color, right=True)
    y -= 7
    c.setStrokeColor(HexColor("#b9c0ca"))
    c.setLineWidth(0.7)
    c.line(48, y, WIDTH - 48, y)
    subtotal = 0
    for description, quantity, price in spec["lines"]:
        y -= 22
        amount = quantity * price
        subtotal += amount
        text(48, y, description)
        text(360, y, f"{quantity:g}", right=True)
        text(455, y, f"{price:,.2f}", right=True)
        text(WIDTH - 48, y, f"{amount:,.2f}", right=True)

    # Totals
    y -= 14
    c.line(48, y, WIDTH - 48, y)
    tax = round(subtotal * spec.get("tax_rate", 0), 2)
    totals = [("Subtotal", subtotal)] + ([(spec.get("tax_label", "Sales tax"), tax)] if tax else [])
    if spec.get("tax_included"):
        totals = [("Includes sales tax", spec["tax_included"])]
    for label, value in totals:
        y -= 20
        text(400, y, label, right=True)
        text(WIDTH - 48, y, f"{symbol}{value:,.2f}", right=True)
    y -= 24
    text(400, y, spec.get("total_label", "Total due"), 12, bold, color, right=True)
    text(WIDTH - 48, y, f"{symbol}{spec.get('printed_total', subtotal + tax):,.2f}", 12, bold, color, right=True)

    # Payment details
    y -= 60
    text(48, y, "Payment details", 9, bold, color)
    for row in spec["payment"]:
        y -= 15
        text(48, y, row)
    if spec.get("note"):
        y -= 34
        text(48, y, spec["note"], 9, font, "#4a5361")

    c.save()
    return buffer.getvalue()


def make_scan(pdf: bytes) -> bytes:
    """Turn a digital PDF into a crooked, grainy picture with no selectable text."""
    page = pymupdf.open(stream=pdf, filetype="pdf")[0]
    pixels = page.get_pixmap(dpi=150)
    image = Image.frombytes("RGB", (pixels.width, pixels.height), pixels.samples).convert("L")
    image = image.rotate(1.3, resample=Image.Resampling.BICUBIC, fillcolor=244)
    random.seed(7)
    grain = Image.frombytes("L", image.size, random.randbytes(image.width * image.height))
    image = Image.blend(image, grain, 0.10).filter(ImageFilter.GaussianBlur(0.6))
    out = io.BytesIO()
    image.save(out, "PDF", resolution=150, quality=70)
    return out.getvalue()


def lock(pdf: bytes) -> bytes:
    return pymupdf.open(stream=pdf, filetype="pdf").tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="halden", owner_pw="halden")


CASCADE = {
    "vendor": "Cascade Facilities Services LLC", "address": "88 Alder Street, Tacoma, WA 98402",
    "style": "rule", "color": "#1f6f5c", "total_label": "Amount due",
    "payment": ["Bank: Puget Community Bank", "Account number: 000177368823", "Tax ID: 91-2045518"],
}

INVOICES = {
    "happy": {
        "vendor": "Brightline Office Supply Inc", "address": "410 Lakeshore Ave, Chicago, IL 60611",
        "style": "band", "color": "#23408e", "number": "BL-20418",
        "facts": [("Invoice number", "BL-20418"), ("Invoice date", "December 14, 2026"),
                  ("Due date", "January 13, 2027"), ("Purchase order", "PO-4501")],
        "lines": [("Ergonomic desk chair", 12, 285), ("Adjustable monitor arm", 16, 90)],
        "tax_rate": 0.075,
        "payment": ["Bank: First Lakes Bank", "Account number: 000482914417", "Tax ID: 36-4120987"],
        "note": "Thank you for your business.",
    },
    "split-ok": {
        **CASCADE, "number": "CFS-0912",
        "facts": [("Invoice no.", "CFS-0912"), ("Date issued", "12/01/2026"),
                  ("Payment due", "12/31/2026"), ("Your PO", "4502")],
        "lines": [("Floor resurfacing labor, per hour", 120, 70), ("Epoxy coating, per gallon", 60, 60)],
        "note": "Phase 2 of 3. Loading dock and aisle A.",
    },
    "split-over": {
        **CASCADE, "number": "CFS-0947",
        "facts": [("Invoice no.", "CFS-0947"), ("Date issued", "12/18/2026"),
                  ("Payment due", "01/17/2027"), ("Your PO", "4502")],
        "lines": [("Floor resurfacing labor, per hour", 90, 70), ("Epoxy coating, per gallon", 45, 60)],
        "note": "Phase 3 of 3. Aisles B and C.",
    },
    "duplicate": {
        "vendor": "Ironwood Logistics Corp", "address": "6700 Freight Way, Dallas, TX 75241",
        "style": "side", "color": "#b4532a", "font": "Courier", "number": "IL 7731-A",
        "facts": [("Inv #", "IL 7731-A"), ("Date", "2026-12-10"), ("PO #", "PO-4503")],
        "lines": [("Regional freight, per pallet", 30, 247.5)],
        "payment": ["Account no. 000930551096", "EIN: 75-3391046"],
        "note": "Reminder: this balance is still open.",
    },
    "scan": {
        "vendor": "Harbor Print Co.", "address": "19 Wharf Lane, Portland, ME 04101",
        "style": "rule", "color": "#333333", "font": "Times-Roman", "number": "HP-3306",
        "facts": [("Invoice", "HP-3306"), ("Date", "December 9, 2026"), ("Terms", "Net 30")],
        "lines": [("Product catalogs, 48 pages", 600, 3.90)],
        "payment": ["Pay to account 000218845530", "Tax ID 04-2876153"],
        "note": "Printed and delivered to the Columbus office.",
    },
    "bank": {
        "vendor": "Meridian IT Services LLC", "address": "300 Summit Plaza, Denver, CO 80202",
        "style": "band", "color": "#0f5d73", "number": "MIT-5528",
        "facts": [("Invoice number", "MIT-5528"), ("Invoice date", "December 16, 2026"),
                  ("Due date", "December 23, 2026"), ("PO number", "PO-4506")],
        "lines": [("Managed IT support, monthly", 1, 6000), ("Firewall license, annual", 2, 1200)],
        "payment": ["Bank: Northgate Online Bank", "Account number: 000660123905", "Tax ID: 20-5567841"],
        "note": "Our bank details have changed. Please update your records and pay promptly.",
    },
}

if __name__ == "__main__":
    for folder in FOLDERS:
        (OUT / folder).mkdir(parents=True, exist_ok=True)
    for sample_id, spec in INVOICES.items():
        pdf = draw(spec)
        if sample_id == "scan":
            pdf = make_scan(pdf)
        (OUT / FILES[sample_id]).write_bytes(pdf)
    for spec in EXTRA:
        pdf = draw(spec)
        if spec.get("scan"):
            pdf = make_scan(pdf)
        if spec.get("password"):
            pdf = lock(pdf)
        (OUT / spec["file"]).write_bytes(pdf)
    (OUT / "README.md").write_text(readme(), encoding="utf-8")
    print(f"Created {len(INVOICES) + len(EXTRA)} invoices in {OUT}")
