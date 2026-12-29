"""Emulator drukarki paragonów (tekst termiczny + HTML A4/PDF + kod kreskowy)."""
from __future__ import annotations
import hashlib
import html
from pathlib import Path
from .db import DB
from .pricing import fmt
from .print_helper import open_for_print

VAT_LETTER = {23: "A", 8: "B", 5: "C", 0: "D"}


def barcode_svg(code: str, height: int = 72, bar_w: float = 2.0) -> str:
    """Generuje prawdziwy, skanowalny kod QR (inline SVG) dla druku A4/PDF."""
    import qrcode
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=1, border=1)
    qr.add_data((code or "0000").strip())
    qr.make(fit=True)
    mat = qr.get_matrix()
    n = len(mat)
    rects = []
    for y, row in enumerate(mat):
        for x, cell in enumerate(row):
            if cell:
                rects.append(f'<rect x="{x}" y="{y}" width="1" height="1" fill="#000"/>')
    size = max(56, int(height))
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" '
        f'viewBox="0 0 {n} {n}" shape-rendering="crispEdges">'
        f'<rect width="{n}" height="{n}" fill="#fff"/>{"".join(rects)}</svg>'
    )


def barcode_pixmap_bytes(code: str, width: int = 140, height: int = 140) -> bytes:
    """Generuje prawdziwy, skanowalny kod QR PNG (do QPixmap w emulatorze Qt)."""
    import io
    import qrcode
    size = max(90, min(int(width), int(height)) if width and height else 120)
    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=4, border=2)
    qr.add_data((code or "0000").strip())
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white").convert("RGB").resize((size, size))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _lr(left: str, right: str, width: int = 40) -> str:
    if len(left) + 1 + len(right) <= width:
        return f"{left}{' ' * (width - len(left) - len(right))}{right}"
    lines = _wrap(left, width)
    last = lines[-1]
    if len(last) + 1 + len(right) <= width:
        lines[-1] = f"{last}{' ' * (width - len(last) - len(right))}{right}"
    else:
        lines.append(right.rjust(width))
    return "\n".join(lines)


def _wrap(text: str, width: int = 40) -> list[str]:
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        if len(cur) + 1 + len(w) <= width:
            cur += " " + w
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def build_receipt_text(db: DB, sale_id: int, width: int = 40) -> str:
    sale = db.get_sale(sale_id)
    if not sale:
        raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
    items = db.sale_items(sale_id)
    doc_no = (sale["doc_number"] if "doc_number" in sale.keys() and sale["doc_number"] else f"PAR #{sale_id:04d}")
    ts = str(sale["ts"] or "").replace("T", " ")[:19]
    sep = "-" * width
    dsep = "=" * width

    out: list[str] = []
    out.append(db.get_setting("seller_name", "AmperePOS").center(width))
    addr = db.get_setting("seller_address", "")
    if addr:
        for ln in _wrap(addr, width):
            out.append(ln.center(width))
    nip = db.get_setting("seller_nip", "")
    if nip:
        out.append(f"NIP: {nip}".center(width))
    out.append(sep)
    out.append("PARAGON / DOWÓD SPRZEDAŻY".center(width))
    out.append(_lr(doc_no, ts, width))
    if sale["customer_name"]:
        out.append(f"Klient: {sale['customer_name']}"[:width])
    out.append(sep)

    vat_buckets: dict[int, int] = {}
    for it in items:
        letter = VAT_LETTER.get(int(it["vat"] or 23), "A")
        for ln in _wrap(str(it["name"]), width):
            out.append(ln)
        qty_price = f"  {it['qty']} x {fmt(it['price'])}"
        right = f"{fmt(it['final'])} {letter}"
        out.append(_lr(qty_price, right, width))
        if it["discount"]:
            out.append(f"  Rabat: {it['discount']}")
        sn = (it["serial_number"] if "serial_number" in it.keys() else "") or ""
        if sn:
            for ln in _wrap(f"  S/N: {sn}", width):
                out.append(ln)
        rate = int(it["vat"] or 23)
        vat_buckets[rate] = vat_buckets.get(rate, 0) + int(it["final"] or 0)

    out.append(sep)
    for rate in sorted(vat_buckets.keys(), reverse=True):
        gross = vat_buckets[rate]
        vat_val = round(gross * rate / (100 + rate)) if rate else 0
        letter = VAT_LETTER.get(rate, "A")
        out.append(_lr(f"PTU {letter} ({rate}%): {fmt(gross)}", f"VAT: {fmt(vat_val)}", width))

    if sale["savings"]:
        out.append(_lr("Oszczędność:", f"-{fmt(sale['savings'])}", width))
    if sale["cart_discount"]:
        out.append(_lr("Rabat całość:", str(sale["cart_discount"]), width))
    out.append(dsep)
    out.append(_lr("SUMA PLN:", fmt(sale["total"]), width))
    out.append(dsep)

    change = max(0, int(sale["paid"] or 0) - int(sale["total"] or 0))
    method_str = str(sale["method"] or "")
    if method_str.startswith("mieszana (") and method_str.endswith(")"):
        out.append(_lr("Płatność (mieszana):", fmt(sale["paid"]), width))
        detail = method_str[len("mieszana ("):-1]
        for ln in _wrap(detail, width - 2):
            out.append(f"  {ln}")
    else:
        out.append(_lr(f"Płatność ({method_str}):", fmt(sale["paid"]), width))
    out.append(_lr("Reszta:", fmt(change), width))
    if sale["points_earned"] or sale["points_used"]:
        out.append(_lr("Punkty lojalnościowe:", f"+{sale['points_earned']} / -{sale['points_used']}", width))

    out.append(sep)
    out.append("Dziękujemy za zakupy!".center(width))
    out.append("Prosimy zachować paragon do reklamacji.".center(width))
    out.append("")
    out.append(doc_no.center(width))
    return "\n".join(out)


def build_receipt_html(db: DB, sale_id: int) -> str:
    txt = build_receipt_text(db, sale_id, width=40)
    sale = db.get_sale(sale_id)
    doc_no = (sale["doc_number"] if sale and "doc_number" in sale.keys() and sale["doc_number"] else f"PAR #{sale_id:04d}")
    svg = barcode_svg(doc_no, height=38, bar_w=1.8)
    return f"""<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>Paragon {html.escape(doc_no)}</title>
<style>
@page {{ size: A4; margin: 10mm; }}
body {{
  font-family: "Consolas", "Courier New", monospace;
  background: #fff;
  color: #000;
  margin: 0;
  padding: 0;
}}
.sheet {{
  width: 68mm;
  margin: 0;
  border: 0.5pt solid #000;
  padding: 4mm 3.5mm;
  box-sizing: border-box;
}}
pre {{
  margin: 0;
  font-size: 7.8pt;
  line-height: 1.28;
  white-space: pre-wrap;
  word-break: break-word;
}}
.barcode {{
  text-align: center;
  margin-top: 6px;
  padding-top: 5px;
  border-top: 0.5pt dashed #000;
}}
.barcode svg {{
  max-width: 100%;
  height: auto;
}}
.code-lbl {{
  font-size: 7.5pt;
  font-weight: 700;
  letter-spacing: 0.8px;
  margin-top: 2px;
}}
</style>
</head>
<body>
<div class="sheet">
  <pre>{html.escape(txt)}</pre>
  <div class="barcode">
    {svg}
    <div class="code-lbl">{html.escape(doc_no)}</div>
  </div>
</div>
</body>
</html>"""


def open_receipt_for_print(db: DB, sale_id: int) -> Path:
    sale = db.get_sale(sale_id)
    if not sale:
        raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
    doc_no = (sale["doc_number"] if "doc_number" in sale.keys() and sale["doc_number"] else f"PAR_{sale_id:04d}")
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in doc_no)
    return open_for_print(f"paragon_{safe}.html", build_receipt_html(db, sale_id), auto_print=True)
