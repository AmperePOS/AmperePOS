"""Generowanie minimalistycznych czarno-białych raportów X/Z oraz dowodów KP/KW."""
from __future__ import annotations
import html
from .db import DB
from .pricing import fmt
from .print_helper import open_for_print

_CSS = """
@page { size: A4; margin: 12mm; }
* { box-sizing: border-box; }
body { font-family: Arial, sans-serif; color: #000; background: #fff; font-size: 10pt; margin: 0; padding: 0; }
@media screen { body { padding: 12mm; max-width: 210mm; margin: 0 auto; } }
h1 { font-size: 16pt; margin: 0 0 6px; }
h2 { font-size: 10.5pt; margin: 16px 0 5px; text-transform: uppercase; }
.meta { font-size: 9.5pt; margin: 4px 0 12px; line-height: 1.45; color: #222; }
table { width: 100%; border-collapse: collapse; margin-top: 4px; font-size: 9.5pt; border: 1px solid #000; }
th, td { border-bottom: 1px solid #ccc; padding: 5px 7px; text-align: left; }
th { border-bottom: 1px solid #000; font-weight: 700; background: #f3f3f3; }
tr:last-child td { border-bottom: none; }
.r { text-align: right; }
.total-row td { border-top: 1px solid #000; font-weight: 700; font-size: 10pt; background: #f8f8f8; }
.signs { display: flex; justify-content: space-between; margin-top: 40px; }
.sign { width: 42%; border-top: 1px solid #000; padding-top: 4px; font-size: 8.5pt; text-align: center; }
"""


def build_shift_report_html(db: DB, shift_id: int, report_type: str = "X") -> str:
    """Buduje HTML raportu X (bieżącego) lub Z (zamknięcia zmiany)."""
    summary = db.shift_summary(shift_id)
    sh = summary["shift"]
    rtype = "Z" if report_type.upper() == "Z" else "X"
    seller = html.escape(db.get_setting("seller_name", "AmperePOS"))
    nip = html.escape(db.get_setting("seller_nip", ""))
    addr = html.escape(db.get_setting("seller_address", ""))

    title = f"RAPORT {rtype} - ZMIANA #{sh['id']}"
    subtitle = "Zestawienie zamknięcia zmiany kasowej" if rtype == "Z" else "Raport bieżący zmiany (bez zamykania)"

    ops_rows = ""
    for op in summary["ops"]:
        ord_txt = f"Zam. #{op['order_id']}" if op.get("order_id") else "-"
        sign = "+" if op["kind"] == "KP" else "-"
        ops_rows += (
            f"<tr><td>{html.escape(op['kind'])} #{op['id']}</td>"
            f"<td>{html.escape(op['ts'].replace('T', ' '))}</td>"
            f"<td>{html.escape(op['reason'] or '-')}</td>"
            f"<td>{html.escape(ord_txt)}</td>"
            f"<td>{html.escape(op['actor'] or '-')}</td>"
            f"<td class='r'>{sign}{fmt(int(op['amount'] or 0))}</td></tr>"
        )
    if not ops_rows:
        ops_rows = "<tr><td colspan='6'>Brak operacji KP/KW na tej zmianie.</td></tr>"

    close_block = ""
    if sh.get("status") == "closed":
        diff = int(sh.get("diff_cash") or 0)
        diff_label = "Zgodna" if diff == 0 else ("Nadwyżka" if diff > 0 else "Niedobór")
        close_block = f"""
        <h2>Rozliczenie szuflady (Raport Z)</h2>
        <table>
          <tr><td>Gotówka oczekiwana (wyliczona)</td><td class='r'>{fmt(int(sh['expected_cash'] or 0))}</td></tr>
          <tr><td>Gotówka policzona w szufladzie</td><td class='r'>{fmt(int(sh['counted_cash'] or 0))}</td></tr>
          <tr class='total-row'><td>Różnica ({diff_label})</td><td class='r'>{fmt(diff)}</td></tr>
        </table>
        """

    note_txt = f"<br><b>Uwagi:</b> {html.escape(sh['note'])}" if sh.get("note") else ""
    closed_meta = (
        f"<br><b>Zamknięto:</b> {html.escape(sh['closed_at'].replace('T', ' '))} ({html.escape(sh.get('closed_by') or '-')})"
        if sh.get("closed_at")
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>{_CSS}</style></head><body>
  <h1>{html.escape(title)}</h1>
  <div class="meta">
    <b>{seller}</b>{(' • NIP: ' + nip) if nip else ''}{(' • ' + addr) if addr else ''}<br>
    {html.escape(subtitle)}<br>
    <b>Otwarto:</b> {html.escape(sh['opened_at'].replace('T', ' '))} ({html.escape(sh.get('opened_by') or '-')})
    {closed_meta}{note_txt}
  </div>

  <h2>Podsumowanie sprzedaży</h2>
  <table>
    <tr><td>Liczba transakcji</td><td class='r'>{summary['sales_count']}</td></tr>
    <tr><td>Sprzedaż łącznie (brutto)</td><td class='r'>{fmt(summary['sales_total'])}</td></tr>
    <tr><td>Gotówka (w tym część gotówkowa z mieszanych)</td><td class='r'>{fmt(summary['cash_sales'])}</td></tr>
    <tr><td>Karta płatnicza</td><td class='r'>{fmt(summary['card_sales'])}</td></tr>
    <tr><td>BLIK</td><td class='r'>{fmt(summary['blik_sales'])}</td></tr>
    <tr><td>Płatności mieszane (całość)</td><td class='r'>{fmt(summary['mixed_sales'])}</td></tr>
  </table>

  <h2>Stan gotówki w szufladzie</h2>
  <table>
    <tr><td>Pogotowie kasowe (otwarcie)</td><td class='r'>+{fmt(int(sh['opening_float'] or 0))}</td></tr>
    <tr><td>Sprzedaż gotówkowa</td><td class='r'>+{fmt(summary['cash_sales'])}</td></tr>
    <tr><td>Wpłaty KP (w tym zaliczki)</td><td class='r'>+{fmt(summary['kp_total'])}</td></tr>
    <tr><td>Wypłaty KW</td><td class='r'>-{fmt(summary['kw_total'])}</td></tr>
    <tr><td>Zwroty</td><td class='r'>-{fmt(summary['returns_total'])}</td></tr>
    <tr><td>Korekty FV (rozliczane gotówką)</td><td class='r'>{fmt(summary['corr_cash_delta'])}</td></tr>
    <tr class='total-row'><td>Oczekiwany stan gotówki</td><td class='r'>{fmt(summary['expected_cash'])}</td></tr>
  </table>

  {close_block}

  <h2>Operacje kasowe (KP / KW)</h2>
  <table>
    <thead><tr><th>Dokument</th><th>Data</th><th>Tytułem / powód</th><th>Zamówienie</th><th>Wystawił</th><th class='r'>Kwota</th></tr></thead>
    <tbody>{ops_rows}</tbody>
  </table>

  <div class="signs">
    <div class="sign">Podpis kasjera</div>
    <div class="sign">Podpis menadżera / kontrolującego</div>
  </div>
</body></html>"""


def build_cash_op_html(db: DB, op_id: int) -> str:
    """Buduje HTML dowodu KP (wpłata) lub KW (wypłata)."""
    op = db.get_cash_op(op_id)
    if not op:
        raise ValueError("Nie znaleziono operacji kasowej.")
    seller = html.escape(db.get_setting("seller_name", "AmperePOS"))
    nip = html.escape(db.get_setting("seller_nip", ""))
    addr = html.escape(db.get_setting("seller_address", ""))
    kind_full = "Kasa Przyjmie (KP)" if op["kind"] == "KP" else "Kasa Wyda (KW)"
    ord_html = ""
    if op["order_id"]:
        order = db.get_order(int(op["order_id"]))
        cname = f" • {html.escape(order['customer_name'])}" if order and order["customer_name"] else ""
        ord_html = f"<br><b>Dotyczy zamówienia:</b> #{op['order_id']}{cname}"

    return f"""<!DOCTYPE html>
<html lang="pl"><head><meta charset="utf-8"><title>{op['kind']} #{op['id']}</title>
<style>{_CSS}</style></head><body>
  <h1>{html.escape(kind_full)} • Nr {op['id']}</h1>
  <div class="meta">
    <b>{seller}</b>{(' • NIP: ' + nip) if nip else ''}{(' • ' + addr) if addr else ''}<br>
    <b>Data:</b> {html.escape(op['ts'].replace('T', ' '))}<br>
    <b>Wystawił:</b> {html.escape(op['actor'] or '-')}{ord_html}
  </div>
  <table>
    <thead><tr><th>Tytułem / powód</th><th class='r'>Kwota (PLN)</th></tr></thead>
    <tbody>
      <tr class='total-row'><td>{html.escape(op['reason'] or '-')}</td><td class='r'>{fmt(int(op['amount'] or 0))}</td></tr>
    </tbody>
  </table>
  <div class="signs">
    <div class="sign">Podpis kasjera (wystawiającego)</div>
    <div class="sign">Podpis wpłacającego / odbierającego</div>
  </div>
</body></html>"""


def open_shift_report_print(db: DB, shift_id: int, report_type: str = "X") -> None:
    doc = build_shift_report_html(db, shift_id, report_type)
    open_for_print(f"raport_{report_type}_{shift_id}.html", doc, auto_print=True)


def open_cash_op_print(db: DB, op_id: int) -> None:
    op = db.get_cash_op(op_id)
    kind = op["kind"] if op else "KP"
    doc = build_cash_op_html(db, op_id)
    open_for_print(f"{kind}_{op_id}.html", doc, auto_print=True)
