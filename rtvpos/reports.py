"""Generowanie raportów sprzedaży (dzienny, tygodniowy, miesięczny, pełny) do pliku HTML (do druku / PDF)."""
from __future__ import annotations
import html
import re
from datetime import datetime, timedelta
from pathlib import Path
from .db import DB
from .pricing import fmt
from .print_helper import open_for_print

PERIODS = {
    "Dzienny (dziś)": "daily",
    "Tygodniowy (7 dni)": "weekly",
    "Miesięczny (bieżący)": "monthly",
    "Pełny (cała historia)": "all",
}


def period_range(kind: str) -> tuple[str, str, str]:
    """Zwraca (tytuł, data_od_iso, data_do_iso) - zakres włącznie."""
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    if kind == "daily":
        return f"Raport dzienny ({today})", today, today
    if kind == "weekly":
        start = (now - timedelta(days=6)).strftime("%Y-%m-%d")
        return f"Raport tygodniowy ({start} – {today})", start, today
    if kind == "monthly":
        start = now.strftime("%Y-%m-01")
        return f"Raport miesięczny ({now.strftime('%Y-%m')})", start, today
    return "Raport pełny (cała historia)", "0000-01-01", "9999-12-31"


def build_report_html(db: DB, kind: str) -> str:
    title, start, end = period_range(kind)
    esc = html.escape
    where = "substr(ts,1,10) BETWEEN ? AND ?"
    params = (start, end)

    s = db.c.execute(
        f"SELECT COUNT(*) n, COALESCE(SUM(total),0) t, COALESCE(SUM(savings),0) d, "
        f"COALESCE(SUM(points_earned),0) pe, COALESCE(SUM(points_used),0) pu "
        f"FROM sales WHERE {where}",
        params,
    ).fetchone()

    corrs = db.c.execute(
        f"SELECT c.*, s.method AS sale_method FROM invoice_corrections c "
        f"LEFT JOIN sales s ON s.id=c.sale_id WHERE {where.replace('ts', 'c.ts')} ORDER BY c.id ASC",
        params,
    ).fetchall()
    corr_sale_ids = {c["sale_id"] for c in corrs}

    # Zwroty samodzielne (bez podwójnego liczenia z invoice_corrections dla tej samej sprzedaży)
    raw_returns = db.c.execute(
        f"SELECT r.*, s.method AS sale_method FROM returns r "
        f"LEFT JOIN sales s ON s.id=r.sale_id WHERE {where.replace('ts', 'r.ts')} ORDER BY r.id ASC",
        params,
    ).fetchall()
    standalone_returns = [r for r in raw_returns if r["sale_id"] not in corr_sale_ids]

    corr_delta_total = sum(c["delta_gross"] for c in corrs)
    returns_total = sum(r["refund_total"] for r in standalone_returns)
    net_turnover = s["t"] + corr_delta_total - returns_total
    avg = net_turnover // s["n"] if s["n"] else 0

    raw_methods = db.c.execute(
        f"SELECT method, total FROM sales WHERE {where}",
        params,
    ).fetchall()
    totals: dict[str, list[int]] = {}  # method -> [count, sum_grosze]
    mixed_count = 0

    def _add(m_name: str, amount: int, cnt: int = 1):
        cur = totals.setdefault(m_name, [0, 0])
        cur[0] += cnt
        cur[1] += amount

    def _apply_method(method_str: str, amount: int, count_sign: int = 1):
        nonlocal mixed_count
        m = str(method_str or "")
        if m.startswith("mieszana"):
            if count_sign > 0:
                mixed_count += 1
            match = re.search(r"got\.\s*([\d.,]+)\s*zł\s*\+\s*(karta|BLIK)\s*([\d.,]+)\s*zł", m, re.I)
            if match:
                cash = round(float(match.group(1).replace(",", ".")) * 100)
                second_name = "BLIK" if match.group(2).upper() == "BLIK" else "karta"
                second_amt = round(float(match.group(3).replace(",", ".")) * 100)
                orig_sum = cash + second_amt
                if orig_sum > 0:
                    # Dla korekty / zwrotu proporcjonalnie rozdzielamy kwotę
                    if amount == orig_sum and count_sign > 0:
                        if cash > 0:
                            _add("gotówka", cash, 1)
                        if second_amt > 0:
                            _add(second_name, second_amt, 1)
                    else:
                        c_part = round(amount * cash / orig_sum)
                        s_part = amount - c_part
                        if c_part != 0:
                            _add("gotówka", c_part, count_sign if count_sign > 0 else 0)
                        if s_part != 0:
                            _add(second_name, s_part, count_sign if count_sign > 0 else 0)
                    return
            _add("mieszana", amount, max(0, count_sign))
        else:
            _add(m or "gotówka", amount, max(0, count_sign))

    for r in raw_methods:
        _apply_method(r["method"], r["total"], 1)

    for c in corrs:
        if c["delta_gross"] != 0:
            _apply_method(c["settlement_method"] or c["sale_method"] or "gotówka", c["delta_gross"], 0)

    for r in standalone_returns:
        _apply_method(r["sale_method"] or "gotówka", -r["refund_total"], 0)

    by_method = sorted(
        [{"method": k, "n": v[0], "t": v[1]} for k, v in totals.items()],
        key=lambda x: x["t"],
        reverse=True,
    )

    # TOP 10 produktów z uwzględnieniem korekt i samodzielnych zwrotów
    prod_map: dict[str, list[int]] = {}  # name -> [qty, total_grosze]
    for r in db.c.execute(
        f"SELECT i.name, i.qty, i.final FROM sale_items i "
        f"JOIN sales s ON s.id=i.sale_id WHERE {where.replace('ts', 's.ts')}",
        params,
    ).fetchall():
        cur = prod_map.setdefault(r["name"], [0, 0])
        cur[0] += r["qty"]
        cur[1] += r["final"]

    for ci in db.c.execute(
        f"SELECT ci.name, ci.delta_qty, ci.delta_gross FROM invoice_correction_items ci "
        f"JOIN invoice_corrections c ON c.id=ci.correction_id WHERE {where.replace('ts', 'c.ts')}",
        params,
    ).fetchall():
        if ci["delta_qty"] == 0 and ci["delta_gross"] == 0:
            continue
        cur = prod_map.setdefault(ci["name"], [0, 0])
        cur[0] += ci["delta_qty"]
        cur[1] += ci["delta_gross"]

    for ret in standalone_returns:
        for it in db.sale_items(ret["sale_id"]):
            cur = prod_map.setdefault(it["name"], [0, 0])
            cur[0] -= it["qty"]
            cur[1] -= it["final"]

    top = sorted(
        [{"name": k, "q": v[0], "t": v[1]} for k, v in prod_map.items() if v[0] > 0 or v[1] > 0],
        key=lambda x: x["t"],
        reverse=True,
    )[:10]

    low = db.c.execute(
        "SELECT name, stock, min_stock FROM products WHERE stock <= min_stock ORDER BY stock ASC"
    ).fetchall()

    method_rows = "\n".join(
        f"<tr><td>{esc(r['method'])}</td><td class='r'>{r['n']}</td><td class='r'><b>{fmt(r['t'])}</b></td></tr>"
        for r in by_method
    ) or "<tr><td colspan='3' class='muted'>Brak sprzedaży w wybranym okresie.</td></tr>"

    top_rows = "\n".join(
        f"<tr><td>{i}</td><td>{esc(r['name'])}</td><td class='r'>{r['q']} szt.</td><td class='r'><b>{fmt(r['t'])}</b></td></tr>"
        for i, r in enumerate(top, 1)
    ) or "<tr><td colspan='4' class='muted'>Brak danych.</td></tr>"

    corr_html = ""
    if corrs or standalone_returns:
        c_rows = []
        for c in corrs:
            c_rows.append(
                f"<tr><td>{esc(c['number'])}</td><td>#{c['sale_id']}</td><td>{esc(c['ts'].replace('T', ' '))}</td>"
                f"<td>{esc(c['reason'])}</td><td class='r'><b>{'+' if c['delta_gross'] > 0 else ''}{fmt(c['delta_gross'])}</b></td></tr>"
            )
        for r in standalone_returns:
            c_rows.append(
                f"<tr><td>ZWROT #{r['id']}</td><td>#{r['sale_id']}</td><td>{esc(r['ts'].replace('T', ' '))}</td>"
                f"<td>{esc(r['reason'] or 'Zwrot całości')}</td><td class='r'><b>-{fmt(r['refund_total'])}</b></td></tr>"
            )
        corr_html = (
            "<h2>Korekty i zwroty w okresie</h2>"
            "<table><thead><tr><th>Dokument</th><th>Do sprzed.</th><th>Data</th><th>Powód</th><th class='r'>Różnica brutto</th></tr></thead>"
            f"<tbody>{''.join(c_rows)}</tbody></table>"
        )

    low_html = ""
    if low:
        lr = "\n".join(
            f"<tr><td>{esc(r['name'])}</td><td class='r'><b>{r['stock']} szt.</b></td><td class='r'>{r['min_stock']} szt.</td></tr>"
            for r in low
        )
        low_html = (
            "<h2>Niski stan magazynowy</h2>"
            "<table><thead><tr><th>Produkt</th><th class='r'>Stan</th><th class='r'>Minimum</th></tr></thead>"
            f"<tbody>{lr}</tbody></table>"
        )

    adj_total = corr_delta_total - returns_total
    adj_count = len(corrs) + len(standalone_returns)
    adj_note = (
        f"Uwzględniono {len(corrs)} korekt(y) ({fmt(corr_delta_total)}) oraz "
        f"{len(standalone_returns)} samodzielny(ch) zwrot(ów) (-{fmt(returns_total)}) bez podwójnego liczenia. "
        f"Sprzedaż przed korektami: {fmt(s['t'])}; po korektach: {fmt(net_turnover)}."
    )

    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>{esc(title)}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; border-radius: 0; }}
  body {{ font-family: Arial, sans-serif; color: #000; background: #fff; margin: 0; padding: 0; font-size: 11px; line-height: 1.35; }}
  .head {{ border-bottom: 2px solid #000; padding-bottom: 6px; margin-bottom: 12px; }}
  h1 {{ margin: 0 0 2px; font-size: 18px; font-weight: 700; color: #000; }}
  h2 {{ margin: 14px 0 4px; font-size: 11px; font-weight: 700; text-transform: uppercase; border-bottom: 1.5px solid #000; padding-bottom: 2px; color: #000; }}
  .meta {{ font-size: 11px; color: #000; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 10px; }}
  th, td {{ border-bottom: 1px solid #999; padding: 5px 6px; text-align: left; font-size: 11px; color: #000; }}
  th {{ border-top: 1px solid #000; border-bottom: 1.5px solid #000; font-weight: 700; background: none; }}
  .r {{ text-align: right; }}
  .muted {{ color: #000; font-style: italic; }}
  .foot {{ margin-top: 18px; font-size: 10px; color: #000; border-top: 1px solid #999; padding-top: 6px; }}
</style>
</head>
<body>
  <div class="head">
    <h1>{esc(title)}</h1>
    <div class="meta">
      <b>{esc(db.get_setting('seller_name'))}</b> | NIP: {esc(db.get_setting('seller_nip'))} | Wygenerowano: {datetime.now().strftime('%Y-%m-%d %H:%M')}
    </div>
  </div>
  <h2>Podsumowanie okresu</h2>
  <table>
    <thead><tr><th>Transakcji</th><th class="r">Obrót po korektach</th><th class="r">Korekty / zwroty ({adj_count})</th><th class="r">Rabaty</th><th class="r">Śr. paragon</th></tr></thead>
    <tbody><tr><td><b>{s['n']}</b></td><td class="r"><b>{fmt(net_turnover)}</b></td><td class="r"><b>{fmt(adj_total)}</b></td><td class="r">{fmt(s['d'])}</td><td class="r">{fmt(avg)}</td></tr></tbody>
  </table>
  <h2>Sprzedaż wg metody płatności (po korektach)</h2>
  <table>
    <thead><tr><th>Metoda</th><th class="r">Liczba</th><th class="r">Suma brutto</th></tr></thead>
    <tbody>{method_rows}</tbody>
  </table>
  {f'<div class="meta" style="margin-top:-6px;margin-bottom:8px">W tym transakcji mieszanych: {mixed_count} (kwoty rozbite i doliczone do gotówki / karty / BLIK).</div>' if mixed_count else ''}
  <h2>Zestawienie sprzedaży produktów (po korektach)</h2>
  <table>
    <thead><tr><th>#</th><th>Produkt</th><th class="r">Ilość</th><th class="r">Wartość brutto</th></tr></thead>
    <tbody>{top_rows}</tbody>
  </table>
  {corr_html}
  {low_html}
  <div class="foot">
    {esc(adj_note)}<br>
    Program lojalnościowy w okresie: +{s['pe']} pkt naliczonych / -{s['pu']} pkt wykorzystanych.
  </div>
</body>
</html>
"""


def save_report_dialog(db: DB, kind: str, parent=None) -> Path | None:
    """Otwiera raport sprzedaży bezpośrednio w oknie drukowania / zapisu jako PDF."""
    fname = f"raport_{kind}_{datetime.now().strftime('%Y%m%d_%H%M')}.html"
    return open_for_print(fname, build_report_html(db, kind), auto_print=True)
