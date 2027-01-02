"""Generowanie protokołów dla klienta (reklamacji i zwrotu towaru) do HTML (do druku / PDF)."""
from __future__ import annotations
import html
from pathlib import Path
from .db import DB
from .pricing import fmt
from .print_helper import open_for_print


def _protocol_shell(title: str, doc_no: str, accent_color: str, body_html: str) -> str:
    esc = html.escape
    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>{esc(title)} {esc(doc_no)}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; border-radius: 0; }}
  html, body {{ margin: 0; padding: 0; background: #fff; color: #000; font-family: Arial, sans-serif; font-size: 11px; line-height: 1.4; }}
  .sheet {{ display: flex; flex-direction: column; min-height: 271mm; padding: 0; }}
  @media screen {{ body {{ padding: 12mm; }} .sheet {{ max-width: 186mm; margin: 0 auto; }} }}
  .head {{ padding-bottom: 4px; margin-bottom: 14px; }}
  h1 {{ margin: 0 0 3px; color: #000; font-size: 18px; font-weight: 700; }}
  h2 {{ margin: 16px 0 5px; font-size: 11px; font-weight: 700; color: #000; text-transform: uppercase; }}
  .meta {{ color: #222; font-size: 11px; }}
  .parties {{ display: flex; gap: 14px; margin-bottom: 14px; }}
  .party {{ flex: 1; border: 1px solid #000; padding: 9px 12px; margin: 0; font-size: 11px; }}
  .party h3 {{ margin: 0 0 5px; font-size: 10px; font-weight: 700; color: #000; text-transform: uppercase; }}
  .box {{ border: 1px solid #ccc; padding: 8px 10px; font-size: 11px; white-space: pre-wrap; margin-bottom: 12px; color: #000; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; border: 1px solid #000; }}
  th, td {{ border-bottom: 1px solid #ccc; padding: 6px 8px; text-align: left; font-size: 11px; color: #000; }}
  thead th {{ border-bottom: 1px solid #000; background: #f3f3f3; font-weight: 700; }}
  tbody th {{ background: #f8f8f8; font-weight: 700; border-right: 1px solid #ccc; }}
  tr:last-child td, tr:last-child th {{ border-bottom: none; }}
  .r {{ text-align: right; }}
  .bottom {{ margin-top: auto; padding-top: 28px; break-inside: avoid; }}
  .signs {{ display: flex; gap: 48px; }}
  .sign {{ flex: 1; border-top: 1px solid #000; padding-top: 4px; text-align: center; font-size: 10px; color: #000; }}
  .foot {{ margin-top: 16px; font-size: 9.5px; color: #444; }}
</style>
</head>
<body>
<div class="sheet">
{body_html}
<div class="bottom">
  <div class="signs">
    <div class="sign">Podpis klienta / zgłaszającego</div>
    <div class="sign">Podpis i pieczęć sprzedawcy</div>
  </div>
  <div class="foot">Dokument wygenerowany przez AmperePOS (wzór do druku).</div>
</div>
</div>
</body>
</html>
"""


def build_claim_protocol_html(db: DB, claim_id: int) -> str:
    c = db.c.execute("SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone()
    if not c:
        raise ValueError(f"Nie znaleziono reklamacji #{claim_id}")
    esc = html.escape
    year = str(c["ts"])[:4]
    doc_no = f"REK/{year}/{c['id']:04d}"
    res_map = {
        "zwrot": "Zwrot pieniędzy",
        "wymiana": "Wymiana towaru",
        "naprawa": "Naprawa / serwis",
    }
    res_lbl = res_map.get(c["resolution"], c["resolution"])
    stock_note = (
        "Wydano nową sztukę ze stanu (uszkodzona nie wróciła na magazyn)"
        if c["resolution"] == "wymiana"
        else ("Towar sprawny - zwrócono na magazyn" if c["return_to_stock"] else "Towar uszkodzony / wadliwy - NIE wrócił na magazyn")
    )
    refund_row = (
        f"<tr><th>Kwota zwrotu</th><td><b>{fmt(c['refund_amount'])}</b></td></tr>"
        if c["resolution"] == "zwrot" and c["refund_amount"]
        else ""
    )
    sale_ref = "Brak powiązania z dokumentem"
    if c["sale_id"]:
        srow = db.get_sale(c["sale_id"])
        if srow and "doc_number" in srow.keys() and srow["doc_number"]:
            sale_dt = str(srow["ts"] or "")[:10]
            sale_ref = f"{srow['doc_number']} (sprzedaż z dnia {sale_dt})"
        else:
            sale_ref = f"Paragon / Faktura #{c['sale_id']}"
    desc = (c["note"] or "").strip() or "(brak dodatkowego opisu usterki)"

    body = f"""
<div class="head">
  <h1>Protokół reklamacyjny {esc(doc_no)}</h1>
  <div class="meta">Data przyjęcia: {esc(c['ts'].replace('T', ' '))} | Dokument: {esc(sale_ref)} | Status: <b>{esc(c['status'])}</b></div>
</div>
<div class="parties">
  <div class="party">
    <h3>Sprzedawca</h3>
    <b>{esc(db.get_setting('seller_name'))}</b><br>
    {esc(db.get_setting('seller_address'))}<br>
    NIP: {esc(db.get_setting('seller_nip'))}
  </div>
  <div class="party">
    <h3>Klient / Zgłaszający</h3>
    <b>{esc(c['customer_name'] or '-')}</b><br>
    Tel.: {esc(c['phone'] or '-')}
  </div>
</div>
<h2>Reklamowany produkt</h2>
<table>
  <thead><tr><th>Nazwa towaru</th><th class="r">Ilość</th><th>Stan towaru</th></tr></thead>
  <tbody><tr><td>{esc(c['product_name'])}</td><td class="r">{c['qty']} szt.</td><td>{'Uszkodzony / wadliwy' if c['damaged'] else 'Sprawny / kompletny'}</td></tr></tbody>
</table>
<h2>Szczegóły zgłoszenia i żądanie klienta</h2>
<table>
  <tbody>
    <tr><th style="width:220px">Powód reklamacji</th><td>{esc(c['reason'] or '-')}</td></tr>
    <tr><th>Wybrane rozwiązanie</th><td><b>{esc(res_lbl)}</b></td></tr>
    {refund_row}
    <tr><th>Magazyn</th><td>{esc(stock_note)}</td></tr>
  </tbody>
</table>
<h2>Opis usterki / uwagi</h2>
<div class="box">{esc(desc)}</div>
"""
    return _protocol_shell("Protokół reklamacyjny", doc_no, "#9f1239", body)


def build_return_protocol_html(db: DB, sale_id: int) -> str:
    sale = db.get_sale(sale_id)
    if not sale:
        raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
    ret = db.c.execute("SELECT * FROM returns WHERE sale_id=? ORDER BY id DESC LIMIT 1", (sale_id,)).fetchone()
    if not ret:
        raise ValueError(f"Dla dokumentu #{sale_id} nie zarejestrowano zwrotu.")
    items = db.sale_items(sale_id)
    esc = html.escape
    year = str(ret["ts"])[:4]
    doc_no = f"ZW/{year}/{ret['id']:04d}"
    is_firm = bool((sale["customer_nip"] or "").strip())
    orig_doc = f"FV/{str(sale['ts'])[:4]}/{sale_id:04d}" if is_firm else f"PAR #{sale_id:04d}"

    def _ret_name(it) -> str:
        sn = (it["serial_number"] if "serial_number" in it.keys() else "") or ""
        if sn:
            return f"{esc(it['name'])}<br><small style='font-size:7.5pt'>S/N: {esc(sn)}</small>"
        return esc(it["name"])

    rows = "\n".join(
        f"<tr><td>{i}</td><td>{_ret_name(it)}</td><td class='r'>{it['qty']} szt.</td>"
        f"<td class='r'>{fmt(it['price'])}</td><td class='r'><b>{fmt(it['final'])}</b></td></tr>"
        for i, it in enumerate(items, 1)
    )
    buyer_nip = f"<br>NIP: {esc(sale['customer_nip'])}" if sale["customer_nip"] else ""
    buyer_addr = f"<br>{esc(sale['customer_address'])}" if sale["customer_address"] else ""

    body = f"""
<div class="head">
  <h1>Protokół zwrotu towaru {esc(doc_no)}</h1>
  <div class="meta">Data zwrotu: {esc(ret['ts'].replace('T', ' '))} | Do dokumentu: {esc(orig_doc)} (sprzedaż z {esc(sale['ts'][:10])})</div>
</div>
<div class="parties">
  <div class="party">
    <h3>Sprzedawca</h3>
    <b>{esc(db.get_setting('seller_name'))}</b><br>
    {esc(db.get_setting('seller_address'))}<br>
    NIP: {esc(db.get_setting('seller_nip'))}
  </div>
  <div class="party">
    <h3>Klient</h3>
    <b>{esc(sale['customer_name'] or 'Klient detaliczny')}</b>{buyer_addr}{buyer_nip}
  </div>
</div>
<h2>Zwracane towary</h2>
<table>
  <thead><tr><th>Lp</th><th>Nazwa towaru</th><th class="r">Ilość</th><th class="r">Cena jedn.</th><th class="r">Wartość brutto</th></tr></thead>
  <tbody>{rows}</tbody>
</table>
<table>
  <tbody>
    <tr><th style="width:220px">Powód zwrotu</th><td>{esc(ret['reason'] or '-')}</td></tr>
    <tr><th>Łączna kwota do zwrotu</th><td><b>{fmt(ret['refund_total'])}</b> (metoda pierwotna: {esc(sale['method'])})</td></tr>
  </tbody>
</table>
"""
    return _protocol_shell("Protokół zwrotu towaru", doc_no, "#0f766e", body)


def save_claim_protocol_dialog(db: DB, claim_id: int, parent=None) -> Path | None:
    """Otwiera protokół reklamacji bezpośrednio w oknie drukowania / zapisu jako PDF."""
    return open_for_print(f"protokol_reklamacji_{claim_id:04d}.html", build_claim_protocol_html(db, claim_id), auto_print=True)


def save_return_protocol_dialog(db: DB, sale_id: int, parent=None) -> Path | None:
    """Otwiera protokół zwrotu bezpośrednio w oknie drukowania / zapisu jako PDF."""
    return open_for_print(f"protokol_zwrotu_{sale_id:04d}.html", build_return_protocol_html(db, sale_id), auto_print=True)
