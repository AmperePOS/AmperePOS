"""Generowanie czarno-białych etykiet cenowych na półkę (A4) oraz dokumentów przyjęcia PZ."""
from __future__ import annotations
import html
from .db import DB
from .pricing import fmt
from .print_helper import open_for_print


def build_shelf_labels_html(products) -> str:
    """Minimalistyczne etykiety cenowe na półkę A4 (3x7 = 70mm x 42.4mm, zero przerw pod cięcie)."""
    cards = []
    for r in products:
        name = html.escape(str(r["name"] or "")[:44])
        cat = html.escape(str(r["category"] or ""))
        code = html.escape(str(r["ean"] or r["sku"] or r["id"]).strip())
        vat = int(r["vat"] or 23)
        price = fmt(int(r["price"] or 0))
        cards.append(
            f'<div class="label">'
            f'<div class="top"><span class="cat">{cat or "OFERTA"}</span><span class="vat">VAT {vat}%</span></div>'
            f'<div class="name">{name}</div>'
            f'<div class="price">{price}</div>'
            f'<div class="code">{code}</div>'
            f'</div>'
        )
    return (
        '<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8">'
        '<title>Etykiety cenowe na półkę (A4)</title><style>'
        '@page{size:A4;margin:0}*{box-sizing:border-box;border-radius:0}'
        'html,body{margin:0;padding:0;background:#fff;color:#000;font-family:Arial,sans-serif}'
        '.grid{display:grid;grid-template-columns:repeat(3,70mm);grid-auto-rows:42.4mm;gap:0;width:210mm}'
        '.label{border-right:0.25pt solid #000;border-bottom:0.25pt solid #000;padding:3mm 3.5mm;'
        'display:flex;flex-direction:column;justify-content:space-between;overflow:hidden;break-inside:avoid}'
        '.top{display:flex;justify-content:space-between;font-size:6.5pt;text-transform:uppercase;border-bottom:0.5pt solid #000;padding-bottom:1mm}'
        '.name{font-size:8.5pt;font-weight:700;line-height:1.15;margin:1.5mm 0}'
        '.price{font-size:20pt;font-weight:900;text-align:right;letter-spacing:-0.5px}'
        '.code{font-size:6.5pt;font-family:monospace;border-top:0.25pt solid #999;padding-top:1mm}'
        '</style></head><body><div class="grid">' + "".join(cards) + '</div></body></html>'
    )


def open_shelf_labels_print(products) -> None:
    doc = build_shelf_labels_html(products)
    open_for_print("etykiety_polkowe_A4.html", doc, auto_print=True)


def build_pz_html(db: DB, pz_id: int) -> str:
    pz = db.get_pz(pz_id)
    if not pz:
        raise ValueError("Nie znaleziono dokumentu PZ.")
    items = db.pz_items(pz_id)
    seller = html.escape(db.get_setting("seller_name", "AmperePOS"))
    nip = html.escape(db.get_setting("seller_nip", ""))
    addr = html.escape(db.get_setting("seller_address", ""))

    rows_html = ""
    for i, it in enumerate(items, 1):
        rows_html += (
            f"<tr><td>{i}</td><td>{html.escape(it['product_name'])}</td>"
            f"<td class='r'>{it['qty']}</td>"
            f"<td class='r'>{fmt(int(it['unit_cost'] or 0))}</td>"
            f"<td class='r'>{fmt(int(it['line_cost'] or 0))}</td></tr>"
        )

    inv_txt = f"<br><b>Faktura / ref. dostawcy:</b> {html.escape(pz['invoice_ref'])}" if pz["invoice_ref"] else ""
    note_txt = f"<br><b>Uwagi:</b> {html.escape(pz['note'])}" if pz["note"] else ""

    return f"""<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"><title>{html.escape(pz['number'])}</title><style>
@page {{ size: A4; margin: 12mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: Arial, sans-serif; color: #000; background: #fff; font-size: 10pt; margin: 0; }}
@media screen {{ body {{ padding: 12mm; max-width: 210mm; margin: 0 auto; }} }}
h1 {{ font-size: 16pt; margin: 0 0 6px; }}
.meta {{ font-size: 9.5pt; margin: 4px 0 14px; line-height: 1.45; color: #222; }}
table {{ width: 100%; border-collapse: collapse; font-size: 9.5pt; border: 1px solid #000; }}
th, td {{ border-bottom: 1px solid #ccc; padding: 5px 7px; text-align: left; }}
th {{ border-bottom: 1px solid #000; font-weight: 700; background: #f3f3f3; }}
tr:last-child td {{ border-bottom: none; }}
.r {{ text-align: right; }}
.tot td {{ border-top: 1px solid #000; font-weight: 700; font-size: 10pt; background: #f8f8f8; }}
.signs {{ display: flex; justify-content: space-between; margin-top: 40px; }}
.sign {{ width: 42%; border-top: 1px solid #000; padding-top: 4px; font-size: 8.5pt; text-align: center; }}
</style></head><body>
  <h1>PRZYJĘCIE ZEWNĘTRZNE • {html.escape(pz['number'])}</h1>
  <div class="meta">
    <b>Odbiorca:</b> {seller}{(' • NIP: ' + nip) if nip else ''}{(' • ' + addr) if addr else ''}<br>
    <b>Dostawca:</b> {html.escape(pz['supplier'] or '-')}<br>
    <b>Data przyjęcia:</b> {html.escape(pz['ts'].replace('T', ' '))}<br>
    <b>Przyjął:</b> {html.escape(pz['actor'] or '-')}{inv_txt}{note_txt}
  </div>
  <table>
    <thead><tr><th>Lp</th><th>Produkt</th><th class='r'>Ilość</th><th class='r'>Cena zakupu</th><th class='r'>Wartość</th></tr></thead>
    <tbody>
      {rows_html}
      <tr class='tot'><td colspan='4'>RAZEM WARTOŚĆ PRZYJĘCIA</td><td class='r'>{fmt(int(pz['total_cost'] or 0))}</td></tr>
    </tbody>
  </table>
  <div class="signs">
    <div class="sign">Wydał (dostawca)</div>
    <div class="sign">Przyjął na magazyn</div>
  </div>
</body></html>"""


def open_pz_print(db: DB, pz_id: int) -> None:
    pz = db.get_pz(pz_id)
    fname = (pz["number"].replace("/", "_") if pz else f"PZ_{pz_id}") + ".html"
    open_for_print(fname, build_pz_html(db, pz_id), auto_print=True)
