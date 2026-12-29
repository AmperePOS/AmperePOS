"""Okno Ekranu Klienta (PySide6) z trybem pełnoekranowym bez paska tytułu."""
from __future__ import annotations
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMainWindow, QPushButton,
    QTextEdit, QVBoxLayout, QWidget,
)
from rtvpos.pricing import Cart, fmt
from .icons import module_icon


class CustomerDisplayWindow(QMainWindow):
    def __init__(self, seller_name: str):
        super().__init__()
        self.setWindowTitle("AmperePOS - Ekran klienta")
        self.setWindowIcon(module_icon("sale"))
        self.resize(740, 560)
        self.setMinimumSize(520, 400)

        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(12)

        hdr = QFrame()
        hdr.setObjectName("topBar")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(16, 10, 16, 10)
        self.store_lbl = QLabel(seller_name)
        self.store_lbl.setObjectName("accent")
        self.store_lbl.setStyleSheet("font-size:20px;font-weight:800;")
        hl.addWidget(self.store_lbl)
        hl.addStretch()
        self.cust_lbl = QLabel("")
        self.cust_lbl.setObjectName("muted")
        self.cust_lbl.setStyleSheet("font-size:13px;")
        hl.addWidget(self.cust_lbl)
        self.fs_btn = QPushButton("Pełny ekran (F11)")
        self.fs_btn.clicked.connect(self.toggle_fullscreen)
        hl.addWidget(self.fs_btn)
        lay.addWidget(hdr)

        self.items_view = QTextEdit()
        self.items_view.setReadOnly(True)
        self.items_view.setStyleSheet("font-size:17px;padding:12px;border-radius:12px;")
        lay.addWidget(self.items_view, 1)

        foot = QFrame()
        foot.setObjectName("totalBox")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(18, 12, 18, 12)
        self.sub_lbl = QLabel("DO ZAPŁATY")
        self.sub_lbl.setObjectName("totalHeader")
        self.sub_lbl.setAlignment(Qt.AlignCenter)
        self.sub_lbl.setStyleSheet("font-size:13px;font-weight:700;")
        fl.addWidget(self.sub_lbl)
        self.total_lbl = QLabel("0,00 zł")
        self.total_lbl.setObjectName("totalAmount")
        self.total_lbl.setAlignment(Qt.AlignCenter)
        self.total_lbl.setStyleSheet("font-size:44px;font-weight:900;")
        fl.addWidget(self.total_lbl)
        lay.addWidget(foot)

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.fs_btn.setText("Pełny ekran (F11)")
        else:
            self.showFullScreen()
            self.fs_btn.setText("Okno (Esc)")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F11:
            self.toggle_fullscreen()
        elif event.key() == Qt.Key_Escape and self.isFullScreen():
            self.showNormal()
            self.fs_btn.setText("Pełny ekran (F11)")
        else:
            super().keyPressEvent(event)

    def mouseDoubleClickEvent(self, event):
        self.toggle_fullscreen()

    def update_cart(self, cart: Cart, customer=None, thank_you: dict | None = None):
        if thank_you is not None:
            self.cust_lbl.setText("")
            self.items_view.setPlainText(
                f"\n\n   DZIĘKUJEMY ZA ZAKUPY!\n\n"
                f"   Dokument:  {thank_you['doc']}\n"
                f"   Płatność:  {thank_you['method']}\n"
                f"   Otrzymano: {fmt(thank_you['paid'])}\n"
                f"   Reszta:    {fmt(thank_you['change'])}\n"
            )
            self.sub_lbl.setText("RESZTA")
            self.total_lbl.setText(fmt(thank_you["change"]))
            return
        if customer:
            self.cust_lbl.setText(f"Witamy, {customer['name']} ({customer['points']} pkt)")
        else:
            self.cust_lbl.setText("")
        if not cart.lines:
            self.items_view.setPlainText("\n\n   Zapraszamy! Koszyk jest pusty.\n")
            self.sub_lbl.setText("DO ZAPŁATY")
        else:
            lines = []
            for i, l in enumerate(cart.lines, 1):
                disc = f"  [rabat {l.discount.label()}]" if l.discount else ""
                lines.append(f"{i}. {l.name}\n    {l.qty} x {fmt(l.price)}{disc}   ->   {fmt(l.net_after_line)}")
            self.items_view.setPlainText("\n\n".join(lines))
            self.sub_lbl.setText(f"Oszczędność: {fmt(cart.total_savings)}" if cart.total_savings else "DO ZAPŁATY")
        self.total_lbl.setText(fmt(cart.total))
