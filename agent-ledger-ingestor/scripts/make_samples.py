"""Render the two sample documents used by demo.py. Needs Pillow.

The PNGs are committed, so you only need this to change them. The demo keys
its scripted perception on each file's SHA-256, so it keeps working after a
re-render.
"""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent.parent / "samples"

PARIS_RECEIPT = [
    "BRASSERIE DU CANAL",
    "12 Quai de Valmy, 75010 Paris",
    "TVA FR40123456789",
    "",
    "Ticket 004817      14/10/2026 20:41",
    "--------------------------------",
    "2 x Menu du jour   24,00   48,00",
    "1 x Eau minerale    4,50    4,50",
    "2 x Cafe            2,80    5,60",
    "--------------------------------",
    "TOTAL TTC                 58,10 EUR",
    "dont TVA 10%               5,28",
    "Total HT                  52,82",
    "",
    "CB **** 4417          58,10 EUR",
    "Merci de votre visite",
]

SAAS_INVOICE = [
    "NORTHWIND ANALYTICS INC.",
    "500 Congress Ave, Austin, TX 78701",
    "",
    "INVOICE  NWA-2026-10-3391",
    "Invoice date: 2026-10-28",
    "Bill to: Example Corp, Accounts Payable",
    "",
    "Description                Qty   Unit      Amount",
    "-------------------------------------------------",
    "Team plan, annual seat      12   375.00   4,500.00",
    "-------------------------------------------------",
    "Subtotal                               4,500.00",
    "Sales tax (TX 8.25%)                     371.25",
    "TOTAL DUE (USD)                        4,871.25",
    "",
    "Terms: Net 30",
]


def render(lines: list[str], path: Path, width: int = 720) -> None:
    font = ImageFont.load_default(size=22)
    line_h = 32
    img = Image.new("L", (width, 60 + line_h * len(lines)), color=250)
    draw = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        draw.text((30, 30 + i * line_h), line, fill=20, font=font)
    img.save(path, format="PNG", optimize=True)
    print(f"wrote {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    render(PARIS_RECEIPT, OUT / "receipt_paris_dinner.png")
    render(SAAS_INVOICE, OUT / "invoice_saas_annual.png")
