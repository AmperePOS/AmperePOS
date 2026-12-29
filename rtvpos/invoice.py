"""Generowanie faktur VAT (HTML/TXT) z graficznym oknem zapisu."""
from __future__ import annotations
import html
from pathlib import Path
from .corrections import vat_groups_from_pairs
from .db import DB
from .pricing import fmt
from .print_helper import open_for_print, save_and_maybe_open


def _vat_groups(items) -> list[tuple[int, int, int, int]]:
    """Zwraca listę (stawka_vat, netto, vat, brutto) w groszach."""
    groups: dict[int, int] = {}
    for it in items:
        groups[it["vat"]] = groups.get(it["vat"], 0) + it["final"]
    out = []
    for rate in sorted(groups):
        gross = groups[rate]
        net = round(gross * 100 / (100 + rate))
        out.append((rate, net, gross - net, gross))
    return out


def build_invoice_txt(db: DB, sale_id: int, buyer: dict | None = None) -> str:
    sale = db.get_sale(sale_id)
    if not sale:
        raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
    items = db.sale_items(sale_id)
    date_str = sale["ts"][:10]
    inv_no = (sale["doc_number"] if "doc_number" in sale.keys() and sale["doc_number"] else f"FV/{date_str[:4]}/{sale_id:04d}")

    b_name = (buyer or {}).get("name") or sale["customer_name"] or "Klient detaliczny"
    b_nip = (buyer or {}).get("nip") or sale["customer_nip"] or ""
    b_addr = (buyer or {}).get("address") or sale["customer_address"] or ""

    lines = [
        f"FAKTURA VAT {inv_no}",
        f"Data wystawienia: {date_str}",
        "=" * 64,
        "SPRZEDAWCA:",
        f"  {db.get_setting('seller_name')}",
        f"  {db.get_setting('seller_address')}",
        f"  NIP: {db.get_setting('seller_nip')}",
        "",
        "NABYWCA:",
        f"  {b_name}",
    ]
    if b_addr:
        lines.append(f"  {b_addr}")
    if b_nip:
        lines.append(f"  NIP: {b_nip}")
    lines += [
        "-" * 64,
        f"{'Lp':<3} {'Nazwa':<28} {'Il.':>4} {'VAT':>4} {'Brutto':>12}",
        "-" * 64,
    ]
    for i, it in enumerate(items, 1):
        lines.append(f"{i:<3} {it['name'][:28]:<28} {it['qty']:>4} {it['vat']:>3}% {fmt(it['final']):>12}")
    lines += ["-" * 64, "Podsumowanie VAT:"]
    for rate, net, vat, gross in _vat_groups(items):
        lines.append(f"  VAT {rate:>2}%: netto {fmt(net)} | VAT {fmt(vat)} | brutto {fmt(gross)}")
    lines += [
        "=" * 64,
        f"DO ZAPŁATY: {fmt(sale['total'])}",
        f"Metoda płatności: {sale['method']}",
        f"Udzielone rabaty: {fmt(sale['savings'])}",
    ]
    return "\n".join(lines) + "\n"


def build_invoice_html(db: DB, sale_id: int, buyer: dict | None = None) -> str:
    sale = db.get_sale(sale_id)
    if not sale:
        raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
    items = db.sale_items(sale_id)
    date_str = sale["ts"][:10]
    inv_no = (sale["doc_number"] if "doc_number" in sale.keys() and sale["doc_number"] else f"FV/{date_str[:4]}/{sale_id:04d}")
    esc = html.escape

    b_name = (buyer or {}).get("name") or sale["customer_name"] or "Klient detaliczny"
    b_nip = (buyer or {}).get("nip") or sale["customer_nip"] or ""
    b_addr = (buyer or {}).get("address") or sale["customer_address"] or ""

    def _name_with_sn(it) -> str:
        sn = (it["serial_number"] if "serial_number" in it.keys() else "") or ""
        if sn:
            return f"{esc(it['name'])}<br><small style='font-size:7.5pt'>S/N: {esc(sn)}</small>"
        return esc(it["name"])

    rows_html = "\n".join(
        f"<tr><td>{i}</td><td>{_name_with_sn(it)}</td><td class='r'>{it['qty']}</td>"
        f"<td class='r'>{fmt(it['price'])}</td><td>{esc(it['discount'] or '-')}</td>"
        f"<td class='r'>{it['vat']}%</td><td class='r'><b>{fmt(it['final'])}</b></td></tr>"
        for i, it in enumerate(items, 1)
    )
    vat_rows = "\n".join(
        f"<tr><td>{rate}%</td><td class='r'>{fmt(net)}</td><td class='r'>{fmt(vat)}</td>"
        f"<td class='r'>{fmt(gross)}</td></tr>"
        for rate, net, vat, gross in _vat_groups(items)
    )
    buyer_addr = f"<br>{esc(b_addr)}" if b_addr else ""
    buyer_nip = f"<br>NIP: {esc(b_nip)}" if b_nip else ""
    from .receipt import barcode_svg
    qr_svg = barcode_svg(inv_no, height=64)

    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>Faktura {inv_no}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; border-radius: 0; }}
  body {{ font-family: Arial, sans-serif; color: #000; background: #fff; margin: 0; padding: 0; font-size: 11px; line-height: 1.35; }}
  .head {{ display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #000; padding-bottom: 6px; margin-bottom: 12px; }}
  .head-qr {{ text-align: center; }}
  .head-qr div {{ font-size: 7pt; font-family: monospace; margin-top: 2px; }}
  h1 {{ margin: 0 0 2px; font-size: 18px; font-weight: 700; color: #000; }}
  h2 {{ margin: 14px 0 4px; font-size: 11px; font-weight: 700; text-transform: uppercase; border-bottom: 1.5px solid #000; padding-bottom: 2px; color: #000; }}
  .meta {{ font-size: 11px; color: #000; }}
  .parties {{ display: flex; gap: 18px; margin-bottom: 14px; border-bottom: 1px solid #000; padding-bottom: 10px; }}
  .party {{ flex: 1; padding: 0; margin: 0; }}
  .party h3 {{ margin: 0 0 4px; font-size: 10px; font-weight: 700; text-transform: uppercase; border-bottom: 1px solid #000; padding-bottom: 2px; color: #000; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; }}
  th, td {{ border-bottom: 1px solid #999; padding: 5px 6px; text-align: left; font-size: 11px; vertical-align: top; color: #000; }}
  th {{ border-top: 1px solid #000; border-bottom: 1.5px solid #000; font-weight: 700; background: none; }}
  .r {{ text-align: right; }}
  .total {{ font-size: 15px; font-weight: 700; text-align: right; color: #000; border-top: 2px solid #000; padding-top: 6px; margin-top: 8px; }}
  .foot {{ margin-top: 18px; font-size: 10px; color: #000; border-top: 1px solid #999; padding-top: 6px; }}
</style>
</head>
<body>
  <div class="head">
    <div>
      <h1>Faktura VAT {esc(inv_no)}</h1>
      <div class="meta">Data wystawienia: {esc(date_str)} | Forma płatności: {esc(sale['method'])}</div>
    </div>
    <div class="head-qr">
      {qr_svg}
      <div>{esc(inv_no)}</div>
    </div>
  </div>
  <div class="parties">
    <div class="party">
      <h3>Sprzedawca</h3>
      <b>{esc(db.get_setting('seller_name'))}</b><br>
      {esc(db.get_setting('seller_address'))}<br>
      NIP: {esc(db.get_setting('seller_nip'))}
    </div>
    <div class="party">
      <h3>Nabywca</h3>
      <b>{esc(b_name)}</b>{buyer_addr}{buyer_nip}
    </div>
  </div>
  <h2>Pozycje faktury</h2>
  <table>
    <thead>
      <tr><th>Lp</th><th>Nazwa towaru</th><th class="r">Ilość</th><th class="r">Cena jedn.</th><th>Rabat</th><th class="r">VAT</th><th class="r">Wartość brutto</th></tr>
    </thead>
    <tbody>{rows_html}</tbody>
  </table>
  <h2>Podsumowanie VAT</h2>
  <table>
    <thead>
      <tr><th>Stawka VAT</th><th class="r">Netto</th><th class="r">VAT</th><th class="r">Brutto</th></tr>
    </thead>
    <tbody>{vat_rows}</tbody>
  </table>
  <div class="total">Do zapłaty: {fmt(sale['total'])}</div>
  <div class="foot">Dokument wygenerowany przez RTV POS (niefiskalny, wzór do druku).</div>
</body>
</html>
"""


def save_invoice_dialog(db: DB, sale_id: int, parent=None, buyer: dict | None = None) -> Path | None:
    """Otwiera fakturę VAT bezpośrednio w oknie drukowania / zapisu jako PDF."""
    content = build_invoice_html(db, sale_id, buyer=buyer)
    sale = db.get_sale(sale_id)
    fname = f"{sale['doc_number']}.html" if sale and "doc_number" in sale.keys() and sale["doc_number"] else f"faktura_{sale_id:04d}.html"
    return open_for_print(fname, content, auto_print=True)


def build_correction_html(
    db: DB,
    sale_id: int,
    reason: str = "",
    buyer: dict | None = None,
    correction_id: int | None = None,
) -> str:
    """Generuje fakturę korygującą (HTML do druku / PDF) na podstawie zapisanej korekty w bazie."""
    sale = db.get_sale(sale_id)
    if not sale:
        raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
    esc = html.escape
    date_str = sale["ts"][:10]
    is_firm = bool((sale["customer_nip"] or "").strip())
    orig_doc = (
        sale["doc_number"]
        if "doc_number" in sale.keys() and sale["doc_number"]
        else (f"FV/{date_str[:4]}/{sale_id:04d}" if is_firm else f"PAR #{sale_id:04d}")
    )

    b_name = (buyer or {}).get("name") or sale["customer_name"] or "Klient detaliczny"
    b_nip = (buyer or {}).get("nip") or sale["customer_nip"] or ""
    b_addr = (buyer or {}).get("address") or sale["customer_address"] or ""
    buyer_addr = f"<br>{esc(b_addr)}" if b_addr else ""
    buyer_nip = f"<br>NIP: {esc(b_nip)}" if b_nip else ""

    corr = db.get_correction(correction_id) if correction_id is not None else None
    if corr is None and correction_id is None:
        existing_corrs = db.corrections_list(sale_id=sale_id)
        if existing_corrs:
            corr = existing_corrs[0]

    if corr is not None:
        c_items = db.correction_items(corr["id"])
        corr_no = corr["number"]
        corr_date = corr["ts"].replace("T", " ")
        corr_reason = corr["reason"] or reason or "Korekta sprzedaży"
        mode_labels = {
            "zwrot": "ZWROT dla nabywcy",
            "doplata": "DOPŁATA od nabywcy",
            "bez_zmian": "BEZ ZMIAN kwotowych",
        }
        mode_txt = mode_labels.get(corr["settlement_mode"], corr["settlement_mode"])
        parent_txt = ""
        if corr["parent_correction_id"]:
            par = db.get_correction(corr["parent_correction_id"])
            if par:
                parent_txt = f" &bull; Poprzednia korekta: <b>{esc(par['number'])}</b>"

        sn_map = {
            int(si["id"]): (si["serial_number"] if "serial_number" in si.keys() else "") or ""
            for si in db.sale_items(sale_id)
        }

        def _corr_name(it) -> str:
            sn = sn_map.get(int(it["sale_item_id"])) if it["sale_item_id"] else ""
            if sn:
                return f"{esc(it['name'])}<br><small style='font-size:7.5pt'>S/N: {esc(sn)}</small>"
            return esc(it["name"])

        rows_html = "\n".join(
            f"<tr>"
            f"<td>{i}</td>"
            f"<td>{_corr_name(it)}</td>"
            f"<td class='r'>{it['old_qty']} szt. / {fmt(it['old_price'])} / {it['old_vat']}%<br><b>{fmt(it['old_final'])}</b></td>"
            f"<td class='r'>{it['new_qty']} szt. / {fmt(it['new_price'])} / {it['new_vat']}%<br><b>{fmt(it['new_final'])}</b></td>"
            f"<td class='r'>{it['delta_qty']:+d} szt.<br><b>{'+' if it['delta_gross'] > 0 else ''}{fmt(it['delta_gross'])}</b></td>"
            f"</tr>"
            for i, it in enumerate(c_items, 1)
        )

        b_groups = vat_groups_from_pairs([(it["old_vat"], it["old_final"]) for it in c_items])
        a_groups = vat_groups_from_pairs([(it["new_vat"], it["new_final"]) for it in c_items])
        vat_rows_list = []
        for rate in sorted(set(b_groups) | set(a_groups)):
            bn, bv, bg = b_groups.get(rate, (0, 0, 0))
            an, av, ag = a_groups.get(rate, (0, 0, 0))
            dn, dv, dg = an - bn, av - bv, ag - bg
            vat_rows_list.append(
                f"<tr><td>{rate}%</td>"
                f"<td class='r'>{fmt(bn)} / {fmt(bv)} / <b>{fmt(bg)}</b></td>"
                f"<td class='r'>{fmt(an)} / {fmt(av)} / <b>{fmt(ag)}</b></td>"
                f"<td class='r'>{fmt(dn)} / {fmt(dv)} / <b>{fmt(dg)}</b></td></tr>"
            )
        vat_rows_html = "\n".join(vat_rows_list)

        dg = corr["delta_gross"]
        if dg < 0:
            total_lbl = f"Do zwrotu: {fmt(-dg)}"
        elif dg > 0:
            total_lbl = f"Do dopłaty: {fmt(dg)}"
        else:
            total_lbl = f"Różnica: {fmt(0)}"

        note_html = f"<br><b>Uwagi:</b> {esc(corr['note'])}" if corr["note"] else ""
        return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>Faktura korygująca {esc(corr_no)}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; border-radius: 0; }}
  body {{ font-family: Arial, sans-serif; color: #000; background: #fff; margin: 0; padding: 0; font-size: 11px; line-height: 1.35; }}
  .head {{ border-bottom: 2px solid #000; padding-bottom: 6px; margin-bottom: 10px; }}
  h1 {{ margin: 0 0 2px; font-size: 18px; font-weight: 700; color: #000; }}
  h2 {{ margin: 14px 0 4px; font-size: 11px; font-weight: 700; text-transform: uppercase; border-bottom: 1.5px solid #000; padding-bottom: 2px; color: #000; }}
  .meta {{ font-size: 11px; color: #000; }}
  .reason {{ border-bottom: 1px solid #000; padding: 6px 0; margin-bottom: 10px; font-size: 11px; color: #000; }}
  .parties {{ display: flex; gap: 18px; margin-bottom: 12px; border-bottom: 1px solid #000; padding-bottom: 10px; }}
  .party {{ flex: 1; padding: 0; margin: 0; }}
  .party h3 {{ margin: 0 0 4px; font-size: 10px; font-weight: 700; text-transform: uppercase; border-bottom: 1px solid #000; padding-bottom: 2px; color: #000; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; }}
  th, td {{ border-bottom: 1px solid #999; padding: 5px 6px; text-align: left; font-size: 11px; vertical-align: top; color: #000; }}
  th {{ border-top: 1px solid #000; border-bottom: 1.5px solid #000; font-weight: 700; background: none; }}
  tr.sum td {{ border-top: 1.5px solid #000; border-bottom: 1.5px solid #000; font-weight: 700; }}
  .r {{ text-align: right; }}
  .total {{ font-size: 15px; font-weight: 700; text-align: right; color: #000; border-top: 2px solid #000; padding-top: 6px; margin-top: 8px; }}
  .foot {{ margin-top: 18px; font-size: 10px; color: #000; border-top: 1px solid #999; padding-top: 6px; }}
</style>
</head>
<body>
  <div class="head">
    <h1>Faktura korygująca {esc(corr_no)}</h1>
    <div class="meta">
      Do dokumentu: <b>{esc(orig_doc)}</b> (sprzedaż z {esc(date_str)}){parent_txt}<br>
      Data korekty: {esc(corr_date)} | Rozliczenie: <b>{esc(mode_txt)}</b> ({esc(corr['settlement_method'] or '-')}) | Wystawił: {esc(corr['actor'] or '-')}
    </div>
  </div>
  <div class="reason"><b>Przyczyna korekty:</b> {esc(corr_reason)}{note_html}</div>
  <div class="parties">
    <div class="party"><h3>Sprzedawca</h3><b>{esc(db.get_setting('seller_name'))}</b><br>{esc(db.get_setting('seller_address'))}<br>NIP: {esc(db.get_setting('seller_nip'))}</div>
    <div class="party"><h3>Nabywca</h3><b>{esc(b_name)}</b>{buyer_addr}{buyer_nip}</div>
  </div>
  <h2>Pozycje korekty</h2>
  <table>
    <thead><tr><th>Lp</th><th>Nazwa towaru</th><th class="r">Przed korektą<br>(il. / cena / VAT / brutto)</th><th class="r">Po korekcie<br>(il. / cena / VAT / brutto)</th><th class="r">Różnica<br>(il. / brutto)</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
  <h2>Podsumowanie VAT (netto / VAT / brutto)</h2>
  <table>
    <thead><tr><th>Stawka</th><th class="r">Przed korektą</th><th class="r">Po korekcie</th><th class="r">Różnica</th></tr></thead>
    <tbody>
      {vat_rows_html}
      <tr class="sum"><td>RAZEM</td>
        <td class="r">{fmt(corr['before_net'])} / {fmt(corr['before_vat'])} / {fmt(corr['before_gross'])}</td>
        <td class="r">{fmt(corr['after_net'])} / {fmt(corr['after_vat'])} / {fmt(corr['after_gross'])}</td>
        <td class="r">{fmt(corr['delta_net'])} / {fmt(corr['delta_vat'])} / {fmt(corr['delta_gross'])}</td>
      </tr>
    </tbody>
  </table>
  <div class="total">{esc(total_lbl)}</div>
  <div class="foot">Dokument utrwalony w bazie RTV POS ({esc(corr_no)}). Wersja niefiskalna, wzór do druku.</div>
</body>
</html>
"""

    # Ujednolicony układ także dla zwrotu całego paragonu bez osobnego rekordu w invoice_corrections
    items = db.sale_items(sale_id)
    corr_no = f"FK/{date_str[:4]}/{sale_id:04d}"
    def _leg_name(it) -> str:
        sn = (it["serial_number"] if "serial_number" in it.keys() else "") or ""
        if sn:
            return f"{esc(it['name'])}<br><small style='font-size:7.5pt'>S/N: {esc(sn)}</small>"
        return esc(it["name"])

    rows_html = "\n".join(
        f"<tr>"
        f"<td>{i}</td>"
        f"<td>{_leg_name(it)}</td>"
        f"<td class='r'>{it['qty']} szt. / {fmt(it['price'])} / {it['vat']}%<br><b>{fmt(it['final'])}</b></td>"
        f"<td class='r'>0 szt. / {fmt(it['price'])} / {it['vat']}%<br><b>{fmt(0)}</b></td>"
        f"<td class='r'>-{it['qty']} szt.<br><b>-{fmt(it['final'])}</b></td>"
        f"</tr>"
        for i, it in enumerate(items, 1)
    )
    b_groups = vat_groups_from_pairs([(it["vat"], it["final"]) for it in items])
    bn_tot = sum(v[0] for v in b_groups.values())
    bv_tot = sum(v[1] for v in b_groups.values())
    bg_tot = sum(v[2] for v in b_groups.values())
    vat_rows_html = "\n".join(
        f"<tr><td>{rate}%</td>"
        f"<td class='r'>{fmt(bn)} / {fmt(bv)} / <b>{fmt(bg)}</b></td>"
        f"<td class='r'>{fmt(0)} / {fmt(0)} / <b>{fmt(0)}</b></td>"
        f"<td class='r'>{fmt(-bn)} / {fmt(-bv)} / <b>{fmt(-bg)}</b></td></tr>"
        for rate, (bn, bv, bg) in sorted(b_groups.items())
    )

    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>Faktura korygująca {esc(corr_no)}</title>
<style>
  @page {{ size: A4; margin: 12mm; }}
  * {{ box-sizing: border-box; border-radius: 0; }}
  body {{ font-family: Arial, sans-serif; color: #000; background: #fff; margin: 0; padding: 0; font-size: 11px; line-height: 1.35; }}
  .head {{ border-bottom: 2px solid #000; padding-bottom: 6px; margin-bottom: 10px; }}
  h1 {{ margin: 0 0 2px; font-size: 18px; font-weight: 700; color: #000; }}
  h2 {{ margin: 14px 0 4px; font-size: 11px; font-weight: 700; text-transform: uppercase; border-bottom: 1.5px solid #000; padding-bottom: 2px; color: #000; }}
  .meta {{ font-size: 11px; color: #000; }}
  .reason {{ border-bottom: 1px solid #000; padding: 6px 0; margin-bottom: 10px; font-size: 11px; color: #000; }}
  .parties {{ display: flex; gap: 18px; margin-bottom: 12px; border-bottom: 1px solid #000; padding-bottom: 10px; }}
  .party {{ flex: 1; padding: 0; margin: 0; }}
  .party h3 {{ margin: 0 0 4px; font-size: 10px; font-weight: 700; text-transform: uppercase; border-bottom: 1px solid #000; padding-bottom: 2px; color: #000; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 12px; }}
  th, td {{ border-bottom: 1px solid #999; padding: 5px 6px; text-align: left; font-size: 11px; vertical-align: top; color: #000; }}
  th {{ border-top: 1px solid #000; border-bottom: 1.5px solid #000; font-weight: 700; background: none; }}
  tr.sum td {{ border-top: 1.5px solid #000; border-bottom: 1.5px solid #000; font-weight: 700; }}
  .r {{ text-align: right; }}
  .total {{ font-size: 15px; font-weight: 700; text-align: right; color: #000; border-top: 2px solid #000; padding-top: 6px; margin-top: 8px; }}
  .foot {{ margin-top: 18px; font-size: 10px; color: #000; border-top: 1px solid #999; padding-top: 6px; }}
</style>
</head>
<body>
  <div class="head">
    <h1>Faktura korygująca {esc(corr_no)}</h1>
    <div class="meta">Do dokumentu: <b>{esc(orig_doc)}</b> (sprzedaż z {esc(date_str)})</div>
  </div>
  <div class="reason"><b>Przyczyna korekty:</b> {esc(reason or 'Zwrot towaru')}</div>
  <div class="parties">
    <div class="party"><h3>Sprzedawca</h3><b>{esc(db.get_setting('seller_name'))}</b><br>{esc(db.get_setting('seller_address'))}<br>NIP: {esc(db.get_setting('seller_nip'))}</div>
    <div class="party"><h3>Nabywca</h3><b>{esc(b_name)}</b>{buyer_addr}{buyer_nip}</div>
  </div>
  <h2>Pozycje korekty</h2>
  <table>
    <thead><tr><th>Lp</th><th>Nazwa towaru</th><th class="r">Przed korektą<br>(il. / cena / VAT / brutto)</th><th class="r">Po korekcie<br>(il. / cena / VAT / brutto)</th><th class="r">Różnica<br>(il. / brutto)</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
  <h2>Podsumowanie VAT (netto / VAT / brutto)</h2>
  <table>
    <thead><tr><th>Stawka</th><th class="r">Przed korektą</th><th class="r">Po korekcie</th><th class="r">Różnica</th></tr></thead>
    <tbody>
      {vat_rows_html}
      <tr class="sum"><td>RAZEM</td>
        <td class="r">{fmt(bn_tot)} / {fmt(bv_tot)} / {fmt(bg_tot)}</td>
        <td class="r">{fmt(0)} / {fmt(0)} / {fmt(0)}</td>
        <td class="r">{fmt(-bn_tot)} / {fmt(-bv_tot)} / {fmt(-bg_tot)}</td>
      </tr>
    </tbody>
  </table>
  <div class="total">Do zwrotu: {fmt(sale['total'])}</div>
  <div class="foot">Dokument wygenerowany przez RTV POS (niefiskalny, wzór do druku).</div>
</body>
</html>
"""


def save_correction_dialog(
    db: DB,
    sale_id: int,
    reason: str = "",
    parent=None,
    buyer: dict | None = None,
    correction_id: int | None = None,
) -> Path | None:
    """Otwiera fakturę korygującą bezpośrednio w oknie drukowania / zapisu jako PDF."""
    init_name = f"korekta_{sale_id:04d}.html"
    if correction_id is not None:
        corr = db.get_correction(correction_id)
        if corr:
            init_name = f"{corr['number']}.html"
    content = build_correction_html(db, sale_id, reason=reason, buyer=buyer, correction_id=correction_id)
    return open_for_print(init_name, content, auto_print=True)
