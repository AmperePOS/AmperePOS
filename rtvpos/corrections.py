"""Logika wyliczania i walidacji korekt faktur/paragonów (kwoty w groszach, brutto)."""
from __future__ import annotations
from dataclasses import dataclass, field


def split_vat_gross(gross: int, rate: int) -> tuple[int, int, int]:
    """Rozbija kwotę brutto (w groszach) na (netto, vat, brutto) bez rozjazdu groszy."""
    net = round(gross * 100 / (100 + rate))
    vat = gross - net
    return net, vat, gross


def vat_groups_from_pairs(pairs: list[tuple[int, int]]) -> dict[int, tuple[int, int, int]]:
    """Grupuje pary (stawka_vat, brutto) i zwraca {stawka: (netto, vat, brutto)}."""
    gross_by_rate: dict[int, int] = {}
    for rate, gross in pairs:
        gross_by_rate[rate] = gross_by_rate.get(rate, 0) + gross
    return {rate: split_vat_gross(gross, rate) for rate, gross in sorted(gross_by_rate.items())}


def vat_totals(groups: dict[int, tuple[int, int, int]]) -> tuple[int, int, int]:
    """Sumuje (netto, vat, brutto) z grup VAT."""
    net = sum(v[0] for v in groups.values())
    vat = sum(v[1] for v in groups.values())
    gross = sum(v[2] for v in groups.values())
    return net, vat, gross


@dataclass
class CorrectionLineInput:
    sale_item_id: int | None
    product_id: int | None
    name: str
    old_qty: int
    old_price: int
    old_vat: int
    old_final: int
    new_qty: int
    new_price: int
    new_vat: int
    restock: bool = False


@dataclass
class CorrectionLineResult:
    sale_item_id: int | None
    product_id: int | None
    name: str
    old_qty: int
    new_qty: int
    delta_qty: int
    old_price: int
    new_price: int
    old_vat: int
    new_vat: int
    old_final: int
    new_final: int
    delta_gross: int
    restock: bool


@dataclass
class CorrectionPlan:
    lines: list[CorrectionLineResult] = field(default_factory=list)
    before_groups: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    after_groups: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    delta_groups: dict[int, tuple[int, int, int]] = field(default_factory=dict)
    before_net: int = 0
    before_vat: int = 0
    before_gross: int = 0
    after_net: int = 0
    after_vat: int = 0
    after_gross: int = 0
    delta_net: int = 0
    delta_vat: int = 0
    delta_gross: int = 0
    settlement_mode: str = "bez_zmian"  # "zwrot", "doplata", "bez_zmian"


def compute_correction(
    items: list[CorrectionLineInput],
    reason: str,
    max_reducible_by_item: dict[int, int] | None = None,
) -> CorrectionPlan:
    """Waliduje pozycje korekty i wylicza bloki przed / po / różnica (bez rozjazdu groszy)."""
    if not (reason or "").strip():
        raise ValueError("Przyczyna korekty jest wymagana.")
    if not items:
        raise ValueError("Brak pozycji do korekty.")

    results: list[CorrectionLineResult] = []
    any_change = False
    limits = max_reducible_by_item or {}

    for it in items:
        if it.new_qty < 0:
            raise ValueError(f"Nowa ilość dla '{it.name}' nie może być ujemna.")
        if it.new_price < 0:
            raise ValueError(f"Nowa cena dla '{it.name}' nie może być ujemna.")
        if not (0 <= it.new_vat <= 100):
            raise ValueError(f"Błędna stawka VAT ({it.new_vat}%) dla '{it.name}'.")

        delta_qty = it.new_qty - it.old_qty
        if it.sale_item_id is not None and it.sale_item_id in limits:
            max_red = limits[it.sale_item_id]
            if -delta_qty > max_red:
                raise ValueError(
                    f"Korekta ilości dla '{it.name}' przekracza pozostałą ilość ze sprzedaży "
                    f"(próba zmniejszenia o {-delta_qty} szt., dostępne max {max_red} szt.)."
                )

        unchanged = (it.new_qty == it.old_qty and it.new_price == it.old_price and it.new_vat == it.old_vat)
        new_final = it.old_final if unchanged else it.new_price * it.new_qty
        delta_gross = new_final - it.old_final

        if delta_qty != 0 or delta_gross != 0 or it.new_vat != it.old_vat or it.new_price != it.old_price:
            any_change = True

        results.append(
            CorrectionLineResult(
                sale_item_id=it.sale_item_id,
                product_id=it.product_id,
                name=it.name,
                old_qty=it.old_qty,
                new_qty=it.new_qty,
                delta_qty=delta_qty,
                old_price=it.old_price,
                new_price=it.new_price,
                old_vat=it.old_vat,
                new_vat=it.new_vat,
                old_final=it.old_final,
                new_final=new_final,
                delta_gross=delta_gross,
                restock=bool(it.restock) and delta_qty < 0,
            )
        )

    if not any_change:
        raise ValueError("Korekta nie wprowadza żadnych zmian względem obecnego stanu dokumentu.")

    before_groups = vat_groups_from_pairs([(r.old_vat, r.old_final) for r in results])
    after_groups = vat_groups_from_pairs([(r.new_vat, r.new_final) for r in results])

    all_rates = sorted(set(before_groups) | set(after_groups))
    delta_groups: dict[int, tuple[int, int, int]] = {}
    for rate in all_rates:
        bn, bv, bg = before_groups.get(rate, (0, 0, 0))
        an, av, ag = after_groups.get(rate, (0, 0, 0))
        delta_groups[rate] = (an - bn, av - bv, ag - bg)

    bn_tot, bv_tot, bg_tot = vat_totals(before_groups)
    an_tot, av_tot, ag_tot = vat_totals(after_groups)
    dn_tot, dv_tot, dg_tot = an_tot - bn_tot, av_tot - bv_tot, ag_tot - bg_tot

    if dg_tot < 0:
        mode = "zwrot"
    elif dg_tot > 0:
        mode = "doplata"
    else:
        mode = "bez_zmian"

    return CorrectionPlan(
        lines=results,
        before_groups=before_groups,
        after_groups=after_groups,
        delta_groups=delta_groups,
        before_net=bn_tot,
        before_vat=bv_tot,
        before_gross=bg_tot,
        after_net=an_tot,
        after_vat=av_tot,
        after_gross=ag_tot,
        delta_net=dn_tot,
        delta_vat=dv_tot,
        delta_gross=dg_tot,
        settlement_mode=mode,
    )
