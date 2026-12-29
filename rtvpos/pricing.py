"""Logika koszyka i rabatów. Kwoty w groszach (brutto)."""
from __future__ import annotations
from dataclasses import dataclass, field

POINT_VALUE = 5          # 1 punkt = 5 groszy przy wymianie
EARN_PER_PLN = 1         # 1 pkt za każdą pełną złotówkę


@dataclass
class Discount:
    kind: str  # "pct" lub "amt"
    value: int  # pct: w setnych procenta (1050 = 10,50%); amt: grosze

    def apply(self, base: int) -> int:
        """Zwraca kwotę rabatu (nie większą niż base)."""
        d = base * self.value // 10000 if self.kind == "pct" else self.value
        return max(0, min(d, base))

    def label(self) -> str:
        return f"{self.value / 100:g}%" if self.kind == "pct" else fmt(self.value)


def fmt(grosze: int) -> str:
    sign = "-" if grosze < 0 else ""
    g = abs(grosze)
    return f"{sign}{g // 100}.{g % 100:02d} zł".replace(".", ",")


def parse_money(text: str) -> int:
    return round(float(text.strip().replace(",", ".").replace("zł", "")) * 100)


def parse_discount(text: str) -> Discount | None:
    """'10%' -> procent, '50' / '50zł' -> kwota. Puste -> None."""
    text = text.strip()
    if not text:
        return None
    if text.endswith("%"):
        v = round(float(text[:-1].replace(",", ".")) * 100)
        if not 0 < v <= 10000:
            raise ValueError("Procent musi być w zakresie 0-100")
        return Discount("pct", v)
    v = parse_money(text)
    if v <= 0:
        raise ValueError("Kwota musi być dodatnia")
    return Discount("amt", v)


@dataclass
class Line:
    product_id: int
    name: str
    price: int      # cena jednostkowa brutto
    vat: int        # stawka VAT w %
    qty: int = 1
    discount: Discount | None = None

    @property
    def gross(self) -> int:
        return self.price * self.qty

    @property
    def discount_amount(self) -> int:
        return self.discount.apply(self.gross) if self.discount else 0

    @property
    def net_after_line(self) -> int:  # po rabacie pozycji (brutto)
        return self.gross - self.discount_amount


@dataclass
class Cart:
    lines: list[Line] = field(default_factory=list)
    discount: Discount | None = None          # rabat na całość
    points_used: int = 0

    def add(self, product_id, name, price, vat, qty=1):
        for l in self.lines:
            if l.product_id == product_id:
                l.qty += qty
                return l
        l = Line(product_id, name, price, vat, qty)
        self.lines.append(l)
        return l

    @property
    def subtotal(self) -> int:
        return sum(l.net_after_line for l in self.lines)

    @property
    def cart_discount_amount(self) -> int:
        return self.discount.apply(self.subtotal) if self.discount else 0

    @property
    def points_discount(self) -> int:
        return min(self.points_used * POINT_VALUE,
                   self.subtotal - self.cart_discount_amount)

    @property
    def total(self) -> int:
        return self.subtotal - self.cart_discount_amount - self.points_discount

    @property
    def total_savings(self) -> int:
        return (sum(l.discount_amount for l in self.lines)
                + self.cart_discount_amount + self.points_discount)

    def line_finals(self) -> list[int]:
        """Końcowa kwota każdej pozycji po rozdzieleniu rabatów globalnych."""
        sub = self.subtotal
        glob = self.cart_discount_amount + self.points_discount
        out, used = [], 0
        for i, l in enumerate(self.lines):
            share = (glob * l.net_after_line // sub) if sub else 0
            if i == len(self.lines) - 1:
                share = glob - used
            used += share
            out.append(l.net_after_line - share)
        return out

    def vat_breakdown(self) -> dict[int, int]:
        """Kwota VAT per stawka."""
        res: dict[int, int] = {}
        for l, final in zip(self.lines, self.line_finals()):
            res[l.vat] = res.get(l.vat, 0) + final - round(final * 100 / (100 + l.vat))
        return res

    @property
    def points_earned(self) -> int:
        return (self.total // 100) * EARN_PER_PLN
