"""Główna aplikacja AmperePOS napisana w PySide6 (Qt 6)."""
from __future__ import annotations
import csv
import html as _html
import json
import random
import shutil
import sys
import webbrowser
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QFileDialog,
    QFormLayout, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea,
    QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from rtvpos.config import APP_VERSION, user_data_dir
from rtvpos.db import DB
from rtvpos.keypad import local_ip, public_ca_path, start_keypad_server
from rtvpos.pricing import POINT_VALUE, Cart, Discount, fmt, parse_discount
from rtvpos.print_helper import cleanup_print_cache, clear_print_cache, open_for_print
from rtvpos.protocols import save_claim_protocol_dialog, save_return_protocol_dialog
from rtvpos.reports import PERIODS, save_report_dialog
from rtvpos.shelf_labels import open_shelf_labels_print
from rtvpos.terminal import TerminalState
from .customer_display import CustomerDisplayWindow
from .dialogs import (
    CashOpDialog, ClaimDialog, CorrectionWizardDialog, CustomerFormDialog, CustomerPickerDialog,
    DeliveryDialog, DiscountDialog, EmployeeFormDialog, FirstRunWizard, InvoiceWizardDialog, LoginDialog, OrderDialog,
    ParkedCartsDialog, PayDialog, PointsCalcDialog, ProductFormDialog, PromoFormDialog, PzDialog,
    ReceiptEmulatorDialog, ReturnDialog, SalePickerDialog, SalePreviewDialog, SaleSummaryDialog,
    SerialNumbersDialog, ShiftDialog, StockMovementsDialog, _seg_group,
)
from .icons import apply_qt_window_id, install_linux_desktop_entry, module_icon
from .theme import build_palette, get_stylesheet, order_status_bg


class _RemoteBridge(QObject):
    received = Signal(dict)


def _setup_table(tbl: QTableWidget, headers: list[str], stretch_col: int = 1, sortable: bool = True):
    tbl.setColumnCount(len(headers))
    tbl.setHorizontalHeaderLabels(headers)
    tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
    tbl.setSelectionMode(QAbstractItemView.SingleSelection)
    tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
    tbl.setAlternatingRowColors(True)
    tbl.verticalHeader().setVisible(False)
    tbl.verticalHeader().setDefaultSectionSize(32)
    tbl.setSortingEnabled(sortable)
    hh = tbl.horizontalHeader()
    hh.setSectionResizeMode(QHeaderView.Interactive)
    hh.setMinimumSectionSize(44)
    hh.setStretchLastSection(True)
    if 0 <= stretch_col < len(headers):
        tbl.setColumnWidth(stretch_col, 240)


def _row_id(tbl: QTableWidget) -> int | None:
    r = tbl.currentRow()
    if r < 0:
        return None
    it = tbl.item(r, 0)
    if not it:
        return None
    val = it.data(Qt.UserRole)
    if val is not None:
        return int(val)
    try:
        return int(it.text().strip().lstrip("#"))
    except ValueError:
        return None


def _parse_sort_number(text: str) -> float | None:
    s = str(text).strip()
    if not s:
        return None
    if s.startswith("#"):
        s = s[1:].strip()
    if s.endswith("zł"):
        s = s[:-2].strip()
    elif s.endswith("pkt"):
        s = s[:-3].strip()
    elif s.endswith("%"):
        s = s[:-1].strip()
    s = s.replace("\u00a0", "").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


class _SortableItem(QTableWidgetItem):
    def __lt__(self, other: QTableWidgetItem) -> bool:
        a = _parse_sort_number(self.text())
        b = _parse_sort_number(other.text())
        if a is not None and b is not None:
            return a < b
        return self.text().lower() < other.text().lower()


def _item(text: str, align_right: bool = False, user_id=None, color: str | None = None, bg: str | None = None) -> QTableWidgetItem:
    it = _SortableItem(str(text))
    if align_right:
        it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
    if user_id is not None:
        it.setData(Qt.UserRole, user_id)
    if color:
        it.setForeground(QColor(color))
    if bg:
        it.setBackground(QColor(bg))
    return it


class _ModuleWindow(QMainWindow):
    def __init__(self, key: str, title: str, w: int, h: int):
        super().__init__()
        self.module_key = key
        self.setWindowTitle(f"AmperePOS - {title}")
        self.setWindowIcon(module_icon(key))
        self.resize(w, h)
        central = QWidget()
        self.setCentralWidget(central)
        self.body_layout = QVBoxLayout(central)
        self.body_layout.setContentsMargins(14, 12, 14, 12)
        self.body_layout.setSpacing(8)

    def showEvent(self, event):
        super().showEvent(event)
        apply_qt_window_id(self, self.module_key)


class AmperePOSApp(QMainWindow):
    def __init__(self, db: DB):
        super().__init__()
        install_linux_desktop_entry()
        cleanup_print_cache(30)

        self.db = db
        self.cart = Cart()
        self.customer = None
        self.parked = None
        self.active_promo = None
        self._pending_order_settlements: list[dict] = []
        self.role = "sprzedawca"
        self.current_employee: dict | None = None
        self.is_locked = False
        self.cust_display: CustomerDisplayWindow | None = None
        self._open_dialogs: set = set()
        self._active_claim_dlg = None

        self._apply_theme(self.db.get_setting("theme", "dark"))

        self.setWindowTitle(f"AmperePOS v{APP_VERSION}")
        self.setWindowIcon(module_icon("home"))
        self.resize(1220, 740)
        self.setMinimumSize(960, 620)

        # Serwer HTTPS (skaner + terminal płatniczy z BLIK)
        self._bridge = _RemoteBridge()
        self._bridge.received.connect(self._handle_remote)
        self.terminal = TerminalState()
        if not self.db.get_setting("scanner_pin", ""):
            self.db.set_setting("scanner_pin", f"{random.randint(100000, 999999)}")
        self._active_serial_dlg: SerialNumbersDialog | None = None
        self._active_claim_dlg: ClaimDialog | None = None
        self._scan_ctx_stack: list[tuple[str, object, str]] = []
        self._focused_search_ctx: tuple[str, QLineEdit, str] | None = None
        self._search_ctx_map: dict[QLineEdit, tuple[str, str]] = {}
        self._keypad_srv, self.keypad_url = start_keypad_server(
            lambda ev: self._bridge.received.emit(ev),
            on_lookup=self._lookup_product_threadsafe,
            get_pin=self._get_scanner_pin_threadsafe,
            terminal=self.terminal,
            get_cart_state=self._get_cart_state_threadsafe,
        )
        self.terminal_url = f"{self.keypad_url}/terminal" if self.keypad_url else ""

        # Główny stos: 0 = ekran blokady, 1 = panel główny
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self._build_lock_page()
        self._build_home_page()

        # Osobne okna modułów
        self.module_wins: dict[str, _ModuleWindow] = {}
        mod_defs = [
            ("sale", "Sprzedaż (F1)", 1200, 720),
            ("products", "Produkty i magazyn", 1100, 640),
            ("customers", "Klienci i firmy", 1080, 620),
            ("orders", "Zamówienia", 1060, 620),
            ("claims", "Reklamacje", 1140, 640),
            ("promos", "Kupony rabatowe", 880, 540),
            ("sales", "Historia i raporty", 1160, 700),
            ("audit", "Audyt", 980, 580),
            ("settings", "Ustawienia", 860, 680),
        ]
        for key, title, w, h in mod_defs:
            self.module_wins[key] = _ModuleWindow(key, title, w, h)

        self._build_sale_page()
        self._build_products_page()
        self._build_customers_page()
        self._build_orders_page()
        self._build_claims_page()
        self._build_promos_page()
        self._build_sales_page()
        self._build_audit_page()
        self._build_settings_page()

        self._bind_shortcuts()
        self._restore_layout_prefs()
        self._update_role_ui()
        self.show_login_screen()

        self._clock_timer = QTimer(self)
        self._clock_timer.setInterval(15000)
        self._clock_timer.timeout.connect(self._tick_clock)
        self._clock_timer.start()

    def showEvent(self, event):
        super().showEvent(event)
        apply_qt_window_id(self, "Home")

    def closeEvent(self, event):
        ans = QMessageBox.question(
            self,
            "Zamknąć AmperePOS?",
            "Czy na pewno chcesz zamknąć program AmperePOS?\nWszystkie otwarte okna modułów zostaną zamknięte.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            event.ignore()
            return
        try:
            self._revert_all_pending_order_settlements(reason="Zamknięcie aplikacji")
            self._save_layout_prefs()
            self.db.auto_backup(keep=7)
        except Exception:
            pass
        try:
            if self._keypad_srv:
                self._keypad_srv.shutdown()
        except Exception:
            pass
        for w in self.module_wins.values():
            w.close()
        if self.cust_display:
            self.cust_display.close()
        event.accept()

    def _named_tables(self) -> dict[str, QTableWidget]:
        return {
            "cart": self.cart_tbl,
            "products": self.p_tbl,
            "customers": self.c_tbl,
            "orders": self.o_tbl,
            "claims": self.cl_tbl,
            "promos": self.pr_tbl,
            "sales": self.s_tbl,
            "sale_items": self.si_tbl,
            "audit": self.a_tbl,
        }

    def _save_layout_prefs(self):
        widths = {
            name: [tbl.columnWidth(i) for i in range(tbl.columnCount())]
            for name, tbl in self._named_tables().items()
        }
        sizes = {k: [w.width(), w.height()] for k, w in self.module_wins.items()}
        self.db.set_setting("ui_table_widths", json.dumps(widths))
        self.db.set_setting("ui_window_sizes", json.dumps(sizes))

    def _restore_layout_prefs(self):
        try:
            raw_w = self.db.get_setting("ui_table_widths", "")
            if raw_w:
                widths = json.loads(raw_w)
                for name, tbl in self._named_tables().items():
                    cols = widths.get(name)
                    if isinstance(cols, list) and len(cols) == tbl.columnCount():
                        for i, cw in enumerate(cols):
                            if int(cw) >= 44:
                                tbl.setColumnWidth(i, int(cw))
        except Exception:
            pass
        try:
            raw_s = self.db.get_setting("ui_window_sizes", "")
            if raw_s:
                sizes = json.loads(raw_s)
                for k, w in self.module_wins.items():
                    sz = sizes.get(k)
                    if isinstance(sz, list) and len(sz) == 2 and sz[0] >= 500 and sz[1] >= 400:
                        w.resize(int(sz[0]), int(sz[1]))
        except Exception:
            pass

    def _apply_theme(self, mode: str):
        self._active_theme = (mode or "dark").lower()
        app = QApplication.instance()
        if app:
            app.setPalette(build_palette(self._active_theme))
            app.setStyleSheet(get_stylesheet(self._active_theme))

    # ---------- Skróty klawiszowe
    def _bind_shortcuts(self):
        for w in (self, *self.module_wins.values()):
            QShortcut(QKeySequence("F1"), w, activated=lambda: self.show_page("sale"))
            QShortcut(QKeySequence("F5"), w, activated=self.open_pay)
            QShortcut(QKeySequence("Ctrl+F"), w, activated=self._focus_search)
            QShortcut(QKeySequence("Ctrl+L"), w, activated=self.logout_user)
            QShortcut(QKeySequence("Ctrl+B"), w, activated=self.lock_screen)
            QShortcut(QKeySequence("Ctrl+H"), w, activated=self.park_cart)

        sw = self.module_wins["sale"]
        QShortcut(QKeySequence("F2"), sw, activated=self._pick_customer)
        QShortcut(QKeySequence("F3"), sw, activated=self._line_discount)
        QShortcut(QKeySequence("F4"), sw, activated=self._cart_discount)
        QShortcut(QKeySequence("F6"), sw, activated=self._focus_search)
        QShortcut(QKeySequence("F7"), sw, activated=self._use_points)
        QShortcut(QKeySequence("F8"), sw, activated=self._use_promo)
        QShortcut(QKeySequence("Ctrl+E"), sw, activated=self._set_qty)
        QShortcut(QKeySequence("Ctrl+N"), sw, activated=self._confirm_clear_cart)
        QShortcut(QKeySequence("Ctrl+K"), sw, activated=self.open_customer_display)

        def _if_not_search(fn):
            def wrapper():
                if sw.focusWidget() is not self.search_ed:
                    fn()
            return wrapper

        QShortcut(QKeySequence("+"), sw, activated=_if_not_search(lambda: self._chg_qty(1)))
        QShortcut(QKeySequence("-"), sw, activated=_if_not_search(lambda: self._chg_qty(-1)))
        QShortcut(QKeySequence("Delete"), sw, activated=_if_not_search(self._remove_line))

    # ---------- Backend skanera (wątkowo bezpieczne)
    def _get_scanner_pin_threadsafe(self) -> str:
        try:
            tmp_db = DB(self.db.path) if self.db.path else self.db
            pin = tmp_db.get_setting("scanner_pin", "")
            if self.db.path:
                tmp_db.c.close()
            return pin
        except Exception:
            return ""

    def _lookup_product_threadsafe(self, code: str):
        try:
            tmp_db = DB(self.db.path) if self.db.path else self.db
            cu = tmp_db.find_customer_by_card(code)
            if cu:
                res = {"kind": "customer", "name": cu["name"], "card": cu["card"], "points": cu["points"]}
                if self.db.path:
                    tmp_db.c.close()
                return res
            p = tmp_db.find_product(code)
            if not p:
                rows = tmp_db.search_products(code)
                p = rows[0] if len(rows) == 1 else None
            res = {"kind": "product", "name": p["name"], "price": fmt(p["price"]), "stock": p["stock"]} if p else None
            if self.db.path:
                tmp_db.c.close()
            return res
        except Exception:
            return None

    def _push_scan_ctx(self, kind: str, dlg, label: str):
        self._scan_ctx_stack.append((kind, dlg, label))

    def _pop_scan_ctx(self, dlg):
        self._scan_ctx_stack = [item for item in self._scan_ctx_stack if item[1] is not dlg]

    def _register_search_scan_ctx(self, ed: QLineEdit, kind: str, label: str):
        self._search_ctx_map[ed] = (kind, label)
        ed.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj in self._search_ctx_map:
            if event.type() in (QEvent.FocusIn, QEvent.MouseButtonPress):
                kind, label = self._search_ctx_map[obj]
                self._focused_search_ctx = (kind, obj, label)
            elif event.type() == QEvent.FocusOut:
                if self._focused_search_ctx and self._focused_search_ctx[1] is obj:
                    self._focused_search_ctx = None
        return super().eventFilter(obj, event)

    def _active_scan_ctx(self) -> tuple[str, object | None, str]:
        if self._active_serial_dlg is not None:
            return ("serial", self._active_serial_dlg, f"TRYB S/N: zeskanuj numer dla {self._active_serial_dlg.current_serial_target() or 'produktu'}")
        if self._scan_ctx_stack:
            return self._scan_ctx_stack[-1]
        if self._focused_search_ctx is not None:
            kind, ed, label = self._focused_search_ctx
            if ed.isVisible():
                return (kind, ed, label)
        return ("pos", None, "")

    def _get_cart_state_threadsafe(self) -> dict:
        try:
            kind, dlg, label = self._active_scan_ctx()
            return {
                "lines": len(self.cart.lines),
                "qty": sum(l.qty for l in self.cart.lines),
                "total": fmt(self.cart.total),
                "serial_mode": kind == "serial",
                "serial_target": self._active_serial_dlg.current_serial_target() if self._active_serial_dlg else "",
                "scan_context": kind,
                "scan_context_label": label,
                "cam_timeout_sec": int(self._get_cam_timeout_threadsafe()),
            }
        except Exception:
            return {"lines": 0, "qty": 0, "total": "0,00 zł", "serial_mode": False, "serial_target": "", "scan_context": "pos", "scan_context_label": "", "cam_timeout_sec": 30}

    def _get_cam_timeout_threadsafe(self) -> int:
        try:
            tmp_db = DB(self.db.path) if self.db.path else self.db
            val = tmp_db.get_setting("scanner_cam_timeout_sec", "30")
            if self.db.path:
                tmp_db.c.close()
            return max(0, int(val or 30))
        except Exception:
            return 30

    def _handle_remote(self, ev: dict):
        if ev.get("type") == "pay":
            self.show_page("sale")
            self.open_pay()
            return
        if ev.get("type") == "undo":
            val = str(ev.get("value", "")).strip()
            if not val:
                return
            kind, dlg, _ = self._active_scan_ctx()
            if kind == "delivery" and dlg is not None and hasattr(dlg, "undo_last"):
                _, msg = dlg.undo_last(val)
                self._msg(f"Skaner (dostawa): {msg}")
                return
            try:
                q = max(1, int(ev.get("qty", 1) or 1))
            except ValueError:
                q = 1
            p = self.db.find_product(val)
            if not p:
                rows = self.db.search_products(val)
                p = rows[0] if len(rows) == 1 else None
            if not p:
                return
            if ev.get("restock_mode"):
                self.db.adjust_stock(p["id"], -q)
                self.db.log_audit("DOSTAWA_COFN", f"-{q} szt. -> {p['name']} (cofnięcie skanu)", actor=self.role)
                self.load_products()
                self._refresh_home()
                self._msg(f"Skaner (cofnięto dostawę): -{q} szt. {p['name']}")
                return
            for l in list(self.cart.lines):
                if l.product_id == p["id"]:
                    if l.qty > q:
                        l.qty -= q
                    else:
                        self.cart.lines.remove(l)
                    self._sync_pending_order_stock("Cofnięcie skanu")
                    self._redraw_cart()
                    self._msg(f"Skaner (cofnięto): -{q} szt. {p['name']}")
                    break
            return
        val = str(ev.get("value", "")).strip()
        if not val or ev.get("check_only"):
            return
        if ev.get("type") == "serial" and self._active_serial_dlg is not None:
            self._active_serial_dlg.receive_serial_scan(val)
            return
        if ev.get("type") == "context_scan":
            kind, dlg, _ = self._active_scan_ctx()
            if kind == "serial" and dlg is not None:
                dlg.receive_serial_scan(val)
                return
            if isinstance(dlg, QLineEdit):
                dlg.setText(val)
                dlg.setFocus()
                self._msg(f"Skaner (szukaj): {val}")
                return
            if dlg is not None and hasattr(dlg, "receive_scan"):
                try:
                    q = max(1, int(ev.get("qty", 1) or 1))
                except ValueError:
                    q = 1
                ok, msg = dlg.receive_scan(val, qty=q)
                self._msg(f"Skaner ({kind}): {msg}")
                return
        if ev.get("type") == "receipt" or val.upper().startswith(("PAR/", "FV/")):
            srow = self.db.c.execute("SELECT id FROM sales WHERE UPPER(doc_number)=?", (val.upper(),)).fetchone()
            if srow:
                sid = int(srow[0])
                if self._active_claim_dlg is not None:
                    self._active_claim_dlg.load_sale_by_id(sid)
                    self._msg(f"Skaner: pobrano dokument {val.upper()} do reklamacji")
                else:
                    self._open_sale_preview(sid)
            else:
                self._msg(f"Nie znaleziono dokumentu: {val.upper()}")
            return
        if ev.get("restock_mode"):
            try:
                q = max(1, int(ev.get("qty", 1) or 1))
            except ValueError:
                q = 1
            p = self.db.find_product(val)
            if not p:
                rows = self.db.search_products(val)
                p = rows[0] if len(rows) == 1 else None
            if p:
                self.db.adjust_stock(p["id"], q)
                self.db.log_audit("DOSTAWA_SKANER", f"+{q} szt. -> {p['name']}", actor=self.role)
                self.load_products()
                self._refresh_home()
                self._msg(f"Skaner (dostawa): +{q} szt. {p['name']}")
            return
        cu = self.db.find_customer_by_card(val)
        if cu:
            self.customer = cu
            self.cart.points_used = 0
            self._redraw_cart()
            self._msg(f"Skaner: przypisano klienta {cu['name']} ({cu['card']}, {cu['points']} pkt)")
            self.show_page("sale")
            return
        try:
            q = max(1, int(ev.get("qty", 1) or 1))
        except ValueError:
            q = 1
        p = self.db.find_product(val)
        if not p:
            rows = self.db.search_products(val)
            p = rows[0] if len(rows) == 1 else None
        if p:
            self.add_to_cart(p, q)
            self.show_page("sale")

    # ---------- Role, Logowanie & Blokada
    def _update_role_ui(self):
        emp_name = self.current_employee["name"] if self.current_employee else ""
        if self.role == "menadzer":
            self.role_badge.setText(f"{emp_name} • MENADŻER" if emp_name else "MENADŻER")
            self.role_badge.setObjectName("roleBadgeManager")
        else:
            self.role_badge.setText(f"{emp_name} • SPRZEDAWCA" if emp_name else "SPRZEDAWCA")
            self.role_badge.setObjectName("roleBadgeStaff")
        self.role_badge.style().unpolish(self.role_badge)
        self.role_badge.style().polish(self.role_badge)
        if hasattr(self, "_admin_cards"):
            self._update_settings_access()

    def _require_manager(self, parent=None) -> bool:
        if self.role == "menadzer":
            return True
        dlg = LoginDialog(parent or self, self.db, title="Autoryzacja menadżera", require_role="menadzer")
        if dlg.exec() == LoginDialog.Accepted and dlg.role == "menadzer":
            if dlg.employee:
                self.db.log_audit("AUTORYZACJA", f"Autoryzacja menadżera: {dlg.employee['name']} ({dlg.employee['login']})", actor=self.role)
            return True
        return False

    def logout_user(self):
        if self.current_employee:
            self.db.log_audit("WYLOGOWANIE", f"Wylogowano pracownika: {self.current_employee['name']} ({self.current_employee['login']})", actor=self.role)
        self.current_employee = None
        self.role = "sprzedawca"
        self.is_locked = False
        self._update_role_ui()
        self.show_login_screen()

    def _build_lock_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setAlignment(Qt.AlignCenter)

        card = QFrame()
        card.setObjectName("lockCard")
        card.setFixedWidth(400)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(38, 34, 38, 34)
        cl.setSpacing(10)
        cl.setAlignment(Qt.AlignCenter)

        badge = QFrame()
        badge.setObjectName("logoBadge")
        badge.setFixedSize(58, 58)
        bl = QVBoxLayout(badge)
        bl.setContentsMargins(0, 0, 0, 0)
        al = QLabel("A")
        al.setObjectName("accent")
        al.setAlignment(Qt.AlignCenter)
        al.setStyleSheet("font-size:30px;font-weight:900;")
        bl.addWidget(al)
        b_wrap = QHBoxLayout()
        b_wrap.addStretch()
        b_wrap.addWidget(badge)
        b_wrap.addStretch()
        cl.addLayout(b_wrap)

        brand = QLabel("AmperePOS")
        brand.setAlignment(Qt.AlignCenter)
        brand.setStyleSheet("font-size:17px;font-weight:800;")
        cl.addWidget(brand)

        now = datetime.now()
        self.lock_clock = QLabel(now.strftime("%H:%M"))
        self.lock_clock.setAlignment(Qt.AlignCenter)
        self.lock_clock.setStyleSheet("font-size:48px;font-weight:900;margin-top:4px;")
        cl.addWidget(self.lock_clock)

        self.lock_date = QLabel(now.strftime("%Y-%m-%d"))
        self.lock_date.setObjectName("muted")
        self.lock_date.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.lock_date)

        pill = QFrame()
        pill.setObjectName("lockPill")
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(16, 4, 16, 4)
        self.lock_pill_lbl = QLabel("LOGOWANIE")
        self.lock_pill_lbl.setObjectName("warn")
        self.lock_pill_lbl.setStyleSheet("font-size:11px;font-weight:800;")
        pl.addWidget(self.lock_pill_lbl)
        pw = QHBoxLayout()
        pw.addStretch()
        pw.addWidget(pill)
        pw.addStretch()
        cl.addSpacing(4)
        cl.addLayout(pw)

        self.lock_user_lbl = QLabel("")
        self.lock_user_lbl.setObjectName("muted")
        self.lock_user_lbl.setAlignment(Qt.AlignCenter)
        self.lock_user_lbl.setStyleSheet("font-size:12px;font-weight:600;")
        cl.addWidget(self.lock_user_lbl)

        self.lock_login = QLineEdit()
        self.lock_login.setPlaceholderText("Login / krótki kod pracownika")
        self.lock_login.setAlignment(Qt.AlignCenter)
        self.lock_login.setMinimumHeight(42)
        self.lock_login.setStyleSheet("font-size:15px;border-radius:10px;")
        self.lock_login.returnPressed.connect(lambda: self.lock_pin.setFocus())
        cl.addWidget(self.lock_login)

        self.lock_pin = QLineEdit()
        self.lock_pin.setPlaceholderText("Kod PIN")
        self.lock_pin.setEchoMode(QLineEdit.Password)
        self.lock_pin.setAlignment(Qt.AlignCenter)
        self.lock_pin.setMinimumHeight(44)
        self.lock_pin.setStyleSheet("font-size:19px;border-radius:10px;")
        self.lock_pin.returnPressed.connect(self._unlock)
        cl.addWidget(self.lock_pin)

        self.lock_err = QLabel("")
        self.lock_err.setObjectName("danger")
        self.lock_err.setAlignment(Qt.AlignCenter)
        self.lock_err.setFixedHeight(20)
        cl.addWidget(self.lock_err)

        self.lock_ok_b = QPushButton("Zaloguj się")
        self.lock_ok_b.setObjectName("accentBtn")
        self.lock_ok_b.setMinimumHeight(44)
        self.lock_ok_b.setStyleSheet("font-size:14px;border-radius:10px;")
        self.lock_ok_b.clicked.connect(self._unlock)
        cl.addWidget(self.lock_ok_b)

        self.lock_logout_b = QPushButton("Wyloguj się")
        self.lock_logout_b.setObjectName("danger")
        self.lock_logout_b.setMinimumHeight(38)
        self.lock_logout_b.clicked.connect(self.logout_user)
        cl.addWidget(self.lock_logout_b)

        lay.addWidget(card)
        self.stack.addWidget(page)

    def _tick_clock(self):
        n = datetime.now()
        self.lock_clock.setText(n.strftime("%H:%M"))
        self.lock_date.setText(n.strftime("%Y-%m-%d"))

    def show_login_screen(self):
        self.is_locked = False
        for w in self.module_wins.values():
            w.hide()
        self.lock_pill_lbl.setText("LOGOWANIE PRACOWNIKA")
        self.lock_user_lbl.setText("")
        self.lock_user_lbl.setVisible(False)
        self.lock_login.setVisible(True)
        self.lock_login.clear()
        self.lock_pin.clear()
        self.lock_err.setText("")
        self.lock_ok_b.setText("Zaloguj się")
        self.lock_logout_b.setVisible(False)
        self._tick_clock()
        self.stack.setCurrentIndex(0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.lock_login.setFocus()

    def lock_screen(self):
        if not self.current_employee:
            self.show_login_screen()
            return
        self.is_locked = True
        for w in self.module_wins.values():
            w.hide()
        self.lock_pill_lbl.setText("KASA ZABLOKOWANA")
        role_txt = "MENADŻER" if self.current_employee["role"] == "menadzer" else "SPRZEDAWCA"
        self.lock_user_lbl.setText(f"{self.current_employee['name']} ({self.current_employee['login']}) • {role_txt}")
        self.lock_user_lbl.setVisible(True)
        self.lock_login.setVisible(False)
        self.lock_pin.clear()
        self.lock_err.setText("")
        self.lock_ok_b.setText("Odblokuj stanowisko")
        self.lock_logout_b.setVisible(True)
        self._tick_clock()
        self.stack.setCurrentIndex(0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.lock_pin.setFocus()

    def _unlock(self):
        pin = self.lock_pin.text().strip()
        if self.is_locked and self.current_employee:
            emp = self.db.auth_employee(self.current_employee["login"], pin)
            if not emp:
                mgr = self.db.auth_by_pin(pin)
                if mgr and mgr["role"] == "menadzer":
                    emp = mgr
            if not emp:
                self.lock_pin.clear()
                self.lock_err.setText("Nieprawidłowy kod PIN")
                return
            self.current_employee = dict(emp)
            self.role = emp["role"]
            self.is_locked = False
            self._sync_theme_for_current_user()
            self._update_role_ui()
            self.stack.setCurrentIndex(1)
            self._refresh_home()
            return

        # Tryb pełnego logowania (Login + PIN)
        login = self.lock_login.text().strip()
        if not login or not pin:
            self.lock_err.setText("Podaj login oraz kod PIN")
            return
        emp = self.db.auth_employee(login, pin)
        if not emp:
            self.lock_pin.clear()
            self.lock_err.setText("Nieprawidłowy login lub kod PIN")
            return
        self.current_employee = dict(emp)
        self.role = emp["role"]
        self.db.log_audit("LOGOWANIE", f"Zalogowano: {emp['name']} ({emp['login']}, {emp['role']})", actor=self.role)
        self._sync_theme_for_current_user()
        self._update_role_ui()
        self.stack.setCurrentIndex(1)
        self._refresh_home()

    def show_page(self, key: str):
        if key == "home":
            self._refresh_home()
            self.show()
            self.raise_()
            self.activateWindow()
            return
        if key in ("sales", "audit") and self.role != "menadzer":
            if not self._require_manager():
                return
        if key == "settings":
            self._update_settings_access()
        if key == "products":
            self.load_products()
        elif key == "customers":
            self.load_customers()
        elif key == "orders":
            self.load_orders()
        elif key == "claims":
            self.load_claims()
        elif key == "promos":
            self.load_promos()
        elif key == "sales":
            self.load_sales()
        elif key == "audit":
            self.load_audit()
        win = self.module_wins[key]
        win.show()
        win.raise_()
        win.activateWindow()
        if key == "sale":
            self.search_ed.setFocus()

    def _focus_search(self):
        self.show_page("sale")
        self.search_ed.setFocus()

    # ---------- PAGE: HOME
    def _build_home_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        topbar = QFrame()
        topbar.setObjectName("topBar")
        topbar.setFixedHeight(62)
        tl = QHBoxLayout(topbar)
        tl.setContentsMargins(18, 0, 18, 0)

        badge = QFrame()
        badge.setObjectName("logoBadge")
        badge.setFixedSize(34, 34)
        bl = QVBoxLayout(badge)
        bl.setContentsMargins(0, 0, 0, 0)
        a_l = QLabel("A")
        a_l.setObjectName("accent")
        a_l.setAlignment(Qt.AlignCenter)
        a_l.setStyleSheet("font-size:17px;font-weight:900;")
        bl.addWidget(a_l)
        tl.addWidget(badge)

        nm = QLabel("AmperePOS")
        nm.setStyleSheet("font-size:19px;font-weight:800;margin-left:6px;")
        tl.addWidget(nm)
        ed = QLabel(f"RTV EDITION • v{APP_VERSION}")
        ed.setObjectName("muted")
        ed.setStyleSheet("font-size:10px;font-weight:700;margin-right:10px;")
        tl.addWidget(ed)

        self.role_badge = QLabel("SPRZEDAWCA")
        self.role_badge.setFixedHeight(28)
        self.role_badge.setAlignment(Qt.AlignCenter)
        tl.addWidget(self.role_badge, 0, Qt.AlignVCenter)
        tl.addStretch()

        lk_b = QPushButton("Zablokuj (Ctrl+B)")
        lk_b.clicked.connect(self.lock_screen)
        lo_b = QPushButton("Wyloguj (Ctrl+L)")
        lo_b.setObjectName("danger")
        lo_b.clicked.connect(self.logout_user)
        tl.addWidget(lk_b)
        tl.addWidget(lo_b)
        lay.addWidget(topbar)

        body = QVBoxLayout()
        body.setContentsMargins(20, 18, 20, 20)
        body.setSpacing(14)

        self.kpi_container = QWidget()
        self.kpi_container.setFixedHeight(74)
        kpi_row = QHBoxLayout(self.kpi_container)
        kpi_row.setContentsMargins(0, 0, 0, 0)
        kpi_row.setSpacing(12)
        self._kpi_vals: dict[str, QLabel] = {}
        for k, lbl, init, obj in [
            ("tx", "TRANSAKCJE DZIŚ", "0", ""),
            ("rev", "OBRÓT DZIŚ", "0,00 zł", "success"),
            ("orders", "OCZEKUJĄCE ZAMÓWIENIA", "0", "warn"),
            ("alerts", "REKLAMACJE / NISKI STAN", "0 / 0", "accent"),
        ]:
            c = QFrame()
            c.setObjectName("kpiCard")
            cl = QVBoxLayout(c)
            cl.setContentsMargins(14, 10, 14, 10)
            cl.setSpacing(2)
            hl = QLabel(lbl)
            hl.setObjectName("muted")
            hl.setStyleSheet("font-size:10px;font-weight:700;")
            vl = QLabel(init)
            if obj:
                vl.setObjectName(obj)
            vl.setStyleSheet("font-size:19px;font-weight:800;")
            cl.addWidget(hl)
            cl.addWidget(vl)
            self._kpi_vals[k] = vl
            kpi_row.addWidget(c)
        self.kpi_container.setVisible(self.db.get_setting("show_home_kpi", "0") == "1")
        body.addWidget(self.kpi_container)

        def _sec_lbl(text: str):
            l = QLabel(text)
            l.setObjectName("muted")
            l.setStyleSheet("font-size:11px;font-weight:800;letter-spacing:1.2px;margin-top:6px;margin-bottom:2px;")
            return l

        body.addWidget(_sec_lbl("STREFA KASOWA"))
        pos_grid = QGridLayout()
        pos_grid.setSpacing(12)
        pos_tiles = [
            ("sale", "SPRZEDAŻ (F1)\nKasa, koszyk i faktury", "tileSale"),
            ("customers", "KLIENCI / FIRMY\nKartoteka, punkty, KL / FR", "tile"),
            ("orders", "ZAMÓWIENIA\nPozycje, statusy, rozliczenie", "tile"),
            ("claims", "REKLAMACJE\nZwrot, wymiana i protokoły", "tile"),
        ]
        for idx, (key, text, obj) in enumerate(pos_tiles):
            b = QPushButton(text)
            b.setObjectName(obj)
            b.setMinimumHeight(112)
            b.clicked.connect(lambda _=False, k=key: self.show_page(k))
            pos_grid.addWidget(b, 0, idx)
        body.addLayout(pos_grid)

        body.addSpacing(8)
        body.addWidget(_sec_lbl("ZAPLECZE I MAGAZYN"))
        back_grid = QGridLayout()
        back_grid.setSpacing(12)
        back_tiles = [
            ("products", "PRODUKTY / MAGAZYN\nAsortyment, S/N, stany, etykiety", "tile"),
            ("promos", "KUPONY\nKody rabatowe, limity i daty", "tile"),
            ("sales", "HISTORIA / RAPORTY\nParagony, faktury, korekty", "tile"),
            ("audit", "AUDYT\nDziennik zdarzeń i operacji", "tile"),
            ("settings", "USTAWIENIA\nMotyw, pracownicy, skaner, backup", "tile"),
            ("cust_display", "EKRAN KLIENTA (Ctrl+K)\nKoszyk na żywo, pełny ekran F11", "tile"),
        ]
        for idx, (key, text, obj) in enumerate(back_tiles):
            r, c = divmod(idx, 3)
            b = QPushButton(text)
            b.setObjectName(obj)
            b.setMinimumHeight(112)
            if key == "cust_display":
                b.clicked.connect(self.open_customer_display)
            else:
                b.clicked.connect(lambda _=False, k=key: self.show_page(k))
            back_grid.addWidget(b, r, c)
        body.addLayout(back_grid)
        body.addStretch(1)

        lay.addLayout(body, 1)
        self.stack.addWidget(page)

    def _refresh_home(self):
        _, s, _, _ = self.db.daily_report()
        pending = self.db.c.execute("SELECT COUNT(*) FROM orders WHERE status='oczekuje'").fetchone()[0]
        open_claims = self.db.c.execute("SELECT COUNT(*) FROM claims WHERE status IN ('przyjęta','w serwisie','gotowa do odbioru')").fetchone()[0]
        low = self.db.c.execute("SELECT COUNT(*) FROM products WHERE stock<=min_stock").fetchone()[0]
        self._kpi_vals["tx"].setText(str(s["n"]))
        self._kpi_vals["rev"].setText(fmt(s["t"]))
        self._kpi_vals["orders"].setText(str(pending))
        self._kpi_vals["alerts"].setText(f"{open_claims} / {low}")

    # ---------- PAGE: SPRZEDAŻ
    def _build_sale_page(self):
        lay = self.module_wins["sale"].body_layout
        top_lbl = QLabel("Szukaj produktu / skanuj EAN lub SKU (np. 3*5901000000073)  •  F6 / Ctrl+F:")
        top_lbl.setObjectName("accent")
        top_lbl.setStyleSheet("font-weight:700;")
        lay.addWidget(top_lbl)

        srow = QHBoxLayout()
        self.search_ed = QLineEdit()
        self.search_ed.setMinimumHeight(40)
        self.search_ed.setStyleSheet("font-size:15px;")
        self.search_ed.textChanged.connect(self._refresh_suggestions)
        self.search_ed.returnPressed.connect(self._submit_search)
        add_b = QPushButton("Dodaj")
        add_b.setObjectName("accentBtn")
        add_b.setMinimumHeight(40)
        add_b.setFixedWidth(96)
        add_b.clicked.connect(self._submit_search)
        srow.addWidget(self.search_ed, 1)
        srow.addWidget(add_b)
        lay.addLayout(srow)

        cols = QHBoxLayout()
        cols.setSpacing(12)

        left = QVBoxLayout()
        self.sugg_lay = QVBoxLayout()
        self.sugg_lay.setSpacing(2)
        left.addLayout(self.sugg_lay)

        bar = QHBoxLayout()
        for txt, fn, obj in [
            ("+1 (+)", lambda: self._chg_qty(1), ""),
            ("-1 (-)", lambda: self._chg_qty(-1), ""),
            ("Ilość (Ctrl+E)", self._set_qty, ""),
            ("Rabat poz. (F3)", self._line_discount, ""),
            ("Usuń (Del)", self._remove_line, "danger"),
            ("Zamówienie", self._new_order_in_sale, "primary"),
        ]:
            b = QPushButton(txt)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(fn)
            bar.addWidget(b)
        bar.addStretch()
        disp_b = QPushButton("Ekran klienta (Ctrl+K)")
        disp_b.setObjectName("primary")
        disp_b.setToolTip("Ekran klienta: pełny ekran F11 lub dwuklik, wyjście Esc")
        disp_b.clicked.connect(self.open_customer_display)
        shift_b = QPushButton("Zmiana X/Z")
        shift_b.clicked.connect(lambda: self._open_shift_dialog(self.module_wins["sale"]))
        park_b = QPushButton("Odłóż (Ctrl+H)")
        park_b.clicked.connect(self.park_cart)
        self.parked_btn = QPushButton("Odłożone (0)")
        self.parked_btn.clicked.connect(self._open_parked_carts)
        bar.addWidget(disp_b)
        bar.addWidget(shift_b)
        bar.addWidget(park_b)
        bar.addWidget(self.parked_btn)
        self._refresh_parked_btn()
        left.addLayout(bar)

        self.cart_tbl = QTableWidget(0, 6)
        _setup_table(self.cart_tbl, ["Lp", "Produkt", "Cena", "Il.", "Rabat", "Razem"], stretch_col=1, sortable=False)
        left.addWidget(self.cart_tbl, 1)

        hints = QLabel("F2 Klient • F3 Rabat poz. • F4 Rabat całość • F5 Płać • F6/Ctrl+F Szukaj • F7 Punkty • F8 Kupon • +/- Ilość • Ctrl+E Ręcznie • Del Usuń • Ctrl+H Wstrzymaj • Ctrl+N Wyczyść • Ctrl+K Ekran klienta (F11 pełny ekran / Esc okno)")
        hints.setObjectName("muted")
        hints.setStyleSheet("font-size:11px;")
        hints.setWordWrap(True)
        left.addWidget(hints)

        self.sale_msg = QLabel(f"Skaner: {self.keypad_url}  |  Terminal: {self.terminal_url}" if self.keypad_url else "")
        self.sale_msg.setObjectName("warn")
        self.sale_msg.setStyleSheet("font-size:11px;")
        left.addWidget(self.sale_msg)
        cols.addLayout(left, 3)

        right = QFrame()
        right.setObjectName("card")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(16, 16, 16, 16)
        rl.setSpacing(8)
        pt = QLabel("PODSUMOWANIE")
        pt.setObjectName("sectionTitle")
        rl.addWidget(pt)

        self.cust_lbl = QLabel("Klient: brak")
        self.cust_lbl.setWordWrap(True)
        rl.addWidget(self.cust_lbl)

        cbtns = QHBoxLayout()
        pick_b = QPushButton("Wybierz (F2)")
        pick_b.setObjectName("primary")
        pick_b.clicked.connect(self._pick_customer)
        new_c = QPushButton("+ Klient")
        new_c.setObjectName("success")
        new_c.clicked.connect(self._new_customer_in_sale)
        pts_b = QPushButton("Punkty (F7)")
        pts_b.clicked.connect(self._use_points)
        cbtns.addWidget(pick_b)
        cbtns.addWidget(new_c)
        cbtns.addWidget(pts_b)
        rl.addLayout(cbtns)

        dbtns = QHBoxLayout()
        cd_b = QPushButton("Rabat całość (F4)")
        cd_b.clicked.connect(self._cart_discount)
        cp_b = QPushButton("Kupon (F8)")
        cp_b.clicked.connect(self._use_promo)
        dbtns.addWidget(cd_b)
        dbtns.addWidget(cp_b)
        rl.addLayout(dbtns)

        self.sum_lbl = QLabel("")
        self.sum_lbl.setWordWrap(True)
        self.sum_lbl.setStyleSheet("font-size:13px;line-height:1.4;")
        rl.addWidget(self.sum_lbl)
        rl.addStretch()

        tbox = QFrame()
        tbox.setObjectName("totalBox")
        tl = QVBoxLayout(tbox)
        tl.setContentsMargins(12, 10, 12, 10)
        tl_h = QLabel("DO ZAPŁATY")
        tl_h.setObjectName("totalHeader")
        tl_h.setAlignment(Qt.AlignCenter)
        tl_h.setStyleSheet("font-size:11px;font-weight:700;")
        self.total_lbl = QLabel("0,00 zł")
        self.total_lbl.setObjectName("totalAmount")
        self.total_lbl.setAlignment(Qt.AlignCenter)
        self.total_lbl.setStyleSheet("font-size:30px;font-weight:900;")
        tl.addWidget(tl_h)
        tl.addWidget(self.total_lbl)
        rl.addWidget(tbox)

        pay_b = QPushButton("PŁAĆ (F5)")
        pay_b.setObjectName("success")
        pay_b.setMinimumHeight(48)
        pay_b.setStyleSheet("font-size:16px;font-weight:800;")
        pay_b.clicked.connect(self.open_pay)
        rl.addWidget(pay_b)

        clr_b = QPushButton("Wyczyść koszyk (Ctrl+N)")
        clr_b.clicked.connect(self._confirm_clear_cart)
        rl.addWidget(clr_b)
        cols.addWidget(right, 2)

        lay.addLayout(cols, 1)
        self._redraw_cart()

    def _msg(self, txt: str):
        self.sale_msg.setText(txt)

    def _clear_sugg(self):
        while self.sugg_lay.count():
            it = self.sugg_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def _refresh_suggestions(self):
        self._clear_sugg()
        raw = self.search_ed.text().strip()
        if not raw:
            return
        term = raw.split("*", 1)[1].strip() if "*" in raw else raw
        if not term:
            return
        for r in self.db.search_products(term)[:5]:
            b = QPushButton(f"{r['name']}   |   {fmt(r['price'])}   (stan: {r['stock']})")
            b.clicked.connect(lambda _=False, row=r: self._choose_suggestion(row))
            self.sugg_lay.addWidget(b)

    def _choose_suggestion(self, row):
        raw = self.search_ed.text().strip()
        qty = 1
        if "*" in raw:
            try:
                qty = max(1, int(raw.split("*", 1)[0]))
            except ValueError:
                qty = 1
        self.search_ed.clear()
        self.add_to_cart(row, qty)

    def _submit_search(self):
        raw = self.search_ed.text().strip()
        if not raw:
            return
        qty, term = 1, raw
        if "*" in raw:
            q, term = raw.split("*", 1)
            try:
                qty = max(1, int(q))
            except ValueError:
                return self._msg("Błędna ilość")
        p = self.db.find_product(term)
        if not p:
            rows = self.db.search_products(term)
            if rows:
                p = rows[0]
        if not p:
            return self._msg(f"Nie znaleziono produktu: {term}")
        self.search_ed.clear()
        self.add_to_cart(p, qty)

    def _open_win_modal(self, dlg, on_accept=None, on_finish=None):
        """Otwiera okno jako WindowModal - blokuje tylko moduł nadrzędny, nie całą aplikację."""
        dlg.setWindowModality(Qt.WindowModal)
        self._open_dialogs.add(dlg)
        ctx_map = (
            (DeliveryDialog, "delivery", "TRYB DOSTAWY: skanuj produkty (+stan na magazyn)"),
            (OrderDialog, "order", "TRYB ZAMÓWIENIA: skanuj produkty lub kartę klienta"),
            (ClaimDialog, "claim", "TRYB REKLAMACJI: skanuj PAR/FV, pozycję z paragonu lub klienta"),
            (ProductFormDialog, "product", "TRYB PRODUKTU: skanuj kod EAN, aby go uzupełnić"),
            (CustomerPickerDialog, "customer_picker", "WYBÓR KLIENTA: skanuj kartę KL-/FR-"),
            (SalePickerDialog, "sale_picker", "WYBÓR DOKUMENTU: skanuj kod PAR/FV"),
        )
        for cls, kind, lbl in ctx_map:
            if isinstance(dlg, cls):
                self._push_scan_ctx(kind, dlg, lbl)
                break
        if on_accept:
            dlg.accepted.connect(on_accept)

        def _cleanup(_=0):
            self._pop_scan_ctx(dlg)
            self._open_dialogs.discard(dlg)
            if on_finish:
                on_finish()

        dlg.finished.connect(_cleanup)
        dlg.open()
        return dlg

    def _new_order_in_sale(self):
        dlg = OrderDialog(self.module_wins["sale"], self.db, initial_customer=self.customer)

        def _ok():
            self.load_orders()
            self._refresh_home()
            self._msg("Zapisano zamówienie klienta.")

        self._open_win_modal(dlg, on_accept=_ok)

    def _prompt_order(self, product_id, product_name: str, missing_qty: int):
        sw = self.module_wins["sale"]
        ans = QMessageBox.question(
            sw, "Brak na stanie",
            f"Produkt: {product_name}\nBrakuje {max(1, missing_qty)} szt. na stanie.\n\nCzy złożyć zamówienie dla klienta (możesz dodać też inne pozycje)?",
            QMessageBox.Yes | QMessageBox.No,
        )
        if ans != QMessageBox.Yes:
            self._msg(f"Brak na stanie: {product_name}")
            return
        dlg = OrderDialog(sw, self.db, initial_customer=self.customer, initial_items=[{"product_id": product_id, "product_name": product_name, "qty": max(1, missing_qty)}])

        def _ok():
            self.load_orders()
            self._refresh_home()
            self._msg(f"Zapisano zamówienie: {product_name}")

        self._open_win_modal(dlg, on_accept=_ok)

    def add_to_cart(self, p, qty: int = 1):
        have = sum(l.qty for l in self.cart.lines if l.product_id == p["id"])
        if have + qty > p["stock"]:
            self._prompt_order(p["id"], p["name"], max(1, have + qty - p["stock"]))
            return
        self.cart.add(p["id"], p["name"], p["price"], p["vat"], qty)
        self._msg(f"Dodano: {p['name']} x{qty}")
        self._redraw_cart()

    def _sel_line(self):
        idx = self.cart_tbl.currentRow()
        return self.cart.lines[idx] if 0 <= idx < len(self.cart.lines) else None

    def _revert_settlement_list(self, settlements: list[dict], reason: str = "") -> int:
        """Cofa tymczasowe przyjęcie na stan dla niezakończonych rozliczeń zamówień."""
        reverted_units = 0
        for s in settlements:
            items = s.get("items") or {}
            oid = s.get("order_id")
            desc = []
            for pid, qty in items.items():
                q = int(qty or 0)
                if q > 0:
                    self.db.adjust_stock(pid, -q)
                    reverted_units += q
                    desc.append(f"-{q} szt. (ID {pid})")
            if desc and oid is not None:
                self.db.log_audit(
                    "ROZLICZENIE_ZAM_COFN",
                    f"Cofnięto przyjęcie zamówienia #{oid} ({reason or 'niezakończona sprzedaż'}): {', '.join(desc)}",
                    actor=self.role,
                )
        return reverted_units

    def _revert_pending_order_settlements(self, reason: str = ""):
        if not self._pending_order_settlements:
            return
        to_revert = self._pending_order_settlements
        self._pending_order_settlements = []
        self._revert_settlement_list(to_revert, reason=reason)
        self.load_products()
        self.load_orders()
        self._refresh_home()

    def _revert_all_pending_order_settlements(self, reason: str = ""):
        all_pending = list(self._pending_order_settlements)
        self._pending_order_settlements = []
        if self.parked and len(self.parked) >= 3 and self.parked[2]:
            all_pending.extend(self.parked[2])
            self.parked = (self.parked[0], self.parked[1], [])
        if all_pending:
            self._revert_settlement_list(all_pending, reason=reason)

    def _sync_pending_order_stock(self, reason: str = "Zmiana koszyka"):
        """Jeśli z koszyka usunięto lub zmniejszono ilość pozycji z rozliczanego zamówienia, zdejmuje nadmiar ze stanu."""
        if not self._pending_order_settlements:
            return
        cart_qty: dict[int, int] = {}
        for l in self.cart.lines:
            cart_qty[l.product_id] = cart_qty.get(l.product_id, 0) + max(0, int(l.qty))

        changed = False
        new_pending: list[dict] = []
        # Liczymy od końca, aby najpierw cofać najświeższe rozliczenia
        for s in reversed(self._pending_order_settlements):
            kept_items: dict[int, int] = {}
            reverted_items: dict[int, int] = {}
            for pid, q_reserved in (s.get("items") or {}).items():
                avail = cart_qty.get(pid, 0)
                keep = min(int(q_reserved), avail)
                drop = int(q_reserved) - keep
                cart_qty[pid] = max(0, avail - keep)
                if keep > 0:
                    kept_items[pid] = keep
                if drop > 0:
                    reverted_items[pid] = drop
                    changed = True
            if reverted_items:
                self._revert_settlement_list([{"order_id": s.get("order_id"), "items": reverted_items}], reason=reason)
            if kept_items:
                new_pending.append({"order_id": s.get("order_id"), "prev_status": s.get("prev_status"), "items": kept_items})
        self._pending_order_settlements = list(reversed(new_pending))
        if changed:
            self.load_products()
            self.load_orders()
            self._refresh_home()

    def _chg_qty(self, delta: int):
        l = self._sel_line()
        if not l:
            return
        stock = self.db.c.execute("SELECT stock FROM products WHERE id=?", (l.product_id,)).fetchone()[0]
        if l.qty + delta > stock:
            self._prompt_order(l.product_id, l.name, max(1, (l.qty + delta) - stock))
            return
        l.qty = max(1, l.qty + delta)
        if delta < 0:
            self._sync_pending_order_stock("Zmniejszenie ilości w koszyku")
        self._redraw_cart()

    def _set_qty(self):
        l = self._sel_line()
        if not l:
            return
        stock = self.db.c.execute("SELECT stock FROM products WHERE id=?", (l.product_id,)).fetchone()[0]
        n, ok = QInputDialog.getInt(self.module_wins["sale"], f"Zmień ilość: {l.name}", f"Nowa ilość (stan: {stock} szt.):", l.qty, 1, 9999)
        if not ok:
            return
        if n > stock:
            self._prompt_order(l.product_id, l.name, n - stock)
            return
        old_qty = l.qty
        l.qty = n
        if n < old_qty:
            self._sync_pending_order_stock("Zmniejszenie ilości w koszyku")
        self._redraw_cart()

    def _remove_line(self):
        l = self._sel_line()
        if l:
            self.cart.lines.remove(l)
            self._sync_pending_order_stock("Usunięcie pozycji z koszyka")
            self._redraw_cart()

    def _line_discount(self):
        l = self._sel_line()
        if not l:
            return self._msg("Zaznacz pozycję w koszyku")
        dlg = DiscountDialog(self.module_wins["sale"], f"Rabat: {l.name}", l.discount)

        def _ok():
            if dlg.result_val:
                act, disc = dlg.result_val
                l.discount = disc if act == "set" else None
                self._redraw_cart()

        self._open_win_modal(dlg, on_accept=_ok)

    def _cart_discount(self):
        if not self._require_manager(self.module_wins["sale"]):
            return
        dlg = DiscountDialog(self.module_wins["sale"], "Rabat na całe zakupy", self.cart.discount)

        def _ok():
            if dlg.result_val:
                act, disc = dlg.result_val
                self.cart.discount = disc if act == "set" else None
                self._redraw_cart()

        self._open_win_modal(dlg, on_accept=_ok)

    def _use_promo(self):
        code, ok = QInputDialog.getText(self.module_wins["sale"], "Kod kuponu", "Wpisz kod rabatowy:")
        if not ok or not code.strip():
            return
        p = self.db.find_promo(code)
        if not p:
            QMessageBox.warning(self.module_wins["sale"], "Kupon", "Nieznany, przeterminowany lub wyczerpany kupon.")
            return
        self.cart.discount = Discount(p["kind"], p["value"])
        self.active_promo = p["code"]
        self._msg(f"Użyto kuponu {p['code']}")
        self._redraw_cart()

    def _pick_customer(self):
        dlg = CustomerPickerDialog(self.module_wins["sale"], self.db)

        def _ok():
            if dlg.selected_customer:
                self.customer = dlg.selected_customer
                self.cart.points_used = 0
                self._redraw_cart()

        self._open_win_modal(dlg, on_accept=_ok, on_finish=lambda: self.search_ed.setFocus())

    def _new_customer_in_sale(self):
        dlg = CustomerFormDialog(self.module_wins["sale"], self.db)

        def _ok():
            if dlg.saved_customer:
                self.customer = dlg.saved_customer
                self.cart.points_used = 0
                self._redraw_cart()
                self.load_customers()
                self._msg(f"Dodano i wybrano klienta: {self.customer['name']} ({self.customer['card']})")

        self._open_win_modal(dlg, on_accept=_ok, on_finish=lambda: self.search_ed.setFocus())

    def _use_points(self):
        sw = self.module_wins["sale"]
        if not self.customer:
            QMessageBox.information(sw, "Punkty", "Najpierw wybierz klienta.")
            return
        mx = max(0, min(self.customer["points"], (self.cart.subtotal - self.cart.cart_discount_amount) // POINT_VALUE))
        dlg = PointsCalcDialog(sw, self.customer, mx, self.cart.points_used)

        def _ok():
            if dlg.points_result is not None:
                self.cart.points_used = dlg.points_result
                self._redraw_cart()

        self._open_win_modal(dlg, on_accept=_ok, on_finish=lambda: self.search_ed.setFocus())

    def _refresh_parked_btn(self):
        if hasattr(self, "parked_btn"):
            n = self.db.parked_cart_count()
            self.parked_btn.setText(f"Odłożone ({n})")

    def _serialize_cart(self) -> str:
        lines = []
        for l in self.cart.lines:
            lines.append({
                "product_id": l.product_id,
                "name": l.name,
                "price": l.price,
                "vat": l.vat,
                "qty": l.qty,
                "discount": {"kind": l.discount.kind, "value": l.discount.value} if l.discount else None,
            })
        data = {
            "lines": lines,
            "discount": {"kind": self.cart.discount.kind, "value": self.cart.discount.value} if self.cart.discount else None,
            "points_used": self.cart.points_used,
            "active_promo": self.active_promo,
            "pending_order_settlements": self._pending_order_settlements,
        }
        return json.dumps(data, ensure_ascii=False)

    def _restore_cart_payload(self, payload_json: str, customer_id: int | None):
        data = json.loads(payload_json)
        new_cart = Cart()
        for ld in data.get("lines", []):
            new_cart.add(ld["product_id"], ld["name"], ld["price"], ld["vat"], qty=int(ld.get("qty", 1)))
            if ld.get("discount"):
                new_cart.lines[-1].discount = Discount(ld["discount"]["kind"], ld["discount"]["value"])
        if data.get("discount"):
            new_cart.discount = Discount(data["discount"]["kind"], data["discount"]["value"])
        new_cart.points_used = int(data.get("points_used", 0))
        self.cart = new_cart
        self.active_promo = data.get("active_promo")
        raw_pending = list(data.get("pending_order_settlements") or [])
        fixed_pending = []
        for s in raw_pending:
            fixed_items = {}
            for k, v in (s.get("items") or {}).items():
                try:
                    fixed_items[int(k)] = int(v)
                except (TypeError, ValueError):
                    continue
            fixed_pending.append({
                "order_id": s.get("order_id"),
                "prev_status": s.get("prev_status"),
                "items": fixed_items,
            })
        self._pending_order_settlements = fixed_pending
        self.customer = self.db.c.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone() if customer_id else None
        self._redraw_cart()

    def _open_parked_carts(self):
        sw = self.module_wins["sale"]
        dlg = ParkedCartsDialog(sw, self.db)

        def _ok():
            if dlg.restore_id is None:
                return
            if self.cart.lines:
                ans = QMessageBox.question(
                    sw,
                    "Aktywny koszyk",
                    "Masz aktywny koszyk. Czy odłożyć go do listy przed przywróceniem wybranego?",
                    QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
                )
                if ans == QMessageBox.Cancel:
                    return
                if ans == QMessageBox.Yes:
                    self._save_current_cart_parked("")
                else:
                    self._clear_cart()
            row = self.db.parked_cart_pop(dlg.restore_id)
            if row:
                self._restore_cart_payload(row["payload_json"], row["customer_id"])
                self._msg(f"Przywrócono odłożony koszyk #{row['id']}")
            self._refresh_parked_btn()

        self._open_win_modal(dlg, on_accept=_ok, on_finish=self._refresh_parked_btn)

    def _save_current_cart_parked(self, label: str = ""):
        actor = self.current_employee["name"] if self.current_employee else self.role
        cid = self.customer["id"] if self.customer else None
        payload = self._serialize_cart()
        pid = self.db.park_cart_save(
            label=label,
            payload_json=payload,
            customer_id=cid,
            total=self.cart.total,
            items_count=sum(l.qty for l in self.cart.lines),
            created_by=actor,
        )
        # Nie cofamy stanów z pending_order_settlements, bo podróżują z odłożonym koszykiem
        self._pending_order_settlements = []
        self.cart, self.customer, self.active_promo = Cart(), None, None
        self._redraw_cart()
        self._refresh_parked_btn()
        self._msg(f"Odłożono koszyk #{pid}" + (f" ({label})" if label else ""))

    def park_cart(self):
        if not self.cart.lines:
            self._open_parked_carts()
            return
        sw = self.module_wins["sale"]
        default_lbl = self.customer["name"] if self.customer else f"Koszyk ({len(self.cart.lines)} poz.)"
        lbl, ok = QInputDialog.getText(sw, "Odłóż koszyk", "Nazwa / etykieta (opcjonalnie):", text=default_lbl)
        if not ok:
            return
        self._save_current_cart_parked(lbl.strip())

    def _open_shift_dialog(self, parent=None):
        actor = self.current_employee["name"] if self.current_employee else self.role
        dlg = ShiftDialog(parent or self, self.db, actor=actor, role=self.role, require_manager_cb=self._require_manager)
        self._open_win_modal(dlg, on_finish=lambda: (self.load_orders(), self._refresh_home()))

    def _order_deposit_kp(self):
        ow = self.module_wins["orders"]
        oid = _row_id(self.o_tbl)
        if not oid:
            QMessageBox.information(ow, "Zaliczka (KP)", "Wybierz zamówienie z listy.")
            return
        actor = self.current_employee["name"] if self.current_employee else self.role
        dlg = CashOpDialog(ow, self.db, kind="KP", actor=actor, role=self.role, order_id=oid)
        self._open_win_modal(dlg, on_accept=lambda: (self.load_orders(), self.load_audit(), self._msg(f"Zapisano zaliczkę KP do zamówienia #{oid}.")))

    def _confirm_clear_cart(self):
        if not self.cart.lines and not self.customer:
            return
        sw = self.module_wins["sale"]
        if QMessageBox.question(
            sw,
            "Wyczyścić koszyk?",
            "Czy na pewno chcesz usunąć wszystkie pozycje z bieżącego koszyka?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        ) == QMessageBox.Yes:
            self._clear_cart()

    def _clear_cart(self, revert_orders: bool = True):
        if revert_orders and self._pending_order_settlements:
            self._revert_pending_order_settlements(reason="Wyczyszczono koszyk")
        self.cart, self.customer, self.active_promo = Cart(), None, None
        self._redraw_cart()

    def open_customer_display(self):
        if self.cust_display is None:
            self.cust_display = CustomerDisplayWindow(self.db.get_setting("seller_name", "AmperePOS"))
        self.cust_display.update_cart(self.cart, self.customer)
        self.cust_display.show()
        self.cust_display.raise_()

    def _redraw_cart(self):
        prev_row = self.cart_tbl.currentRow()
        self.cart_tbl.setRowCount(0)
        for i, l in enumerate(self.cart.lines):
            r = self.cart_tbl.rowCount()
            self.cart_tbl.insertRow(r)
            self.cart_tbl.setItem(r, 0, _item(i + 1, align_right=True))
            self.cart_tbl.setItem(r, 1, _item(l.name))
            self.cart_tbl.setItem(r, 2, _item(fmt(l.price), align_right=True))
            self.cart_tbl.setItem(r, 3, _item(l.qty, align_right=True))
            self.cart_tbl.setItem(r, 4, _item(l.discount.label() if l.discount else ""))
            self.cart_tbl.setItem(r, 5, _item(fmt(l.net_after_line), align_right=True))
        if self.cart.lines and prev_row >= 0:
            target = min(prev_row, len(self.cart.lines) - 1)
            self.cart_tbl.selectRow(target)
            self.cart_tbl.setCurrentCell(target, 0)
        if self.customer:
            self.cust_lbl.setText(f"Klient: {self.customer['name']}\nKarta {self.customer['card']} • {self.customer['points']} pkt ({fmt(self.customer['points'] * POINT_VALUE)})")
        else:
            self.cust_lbl.setText("Klient: brak")
        c = self.cart
        lines = [f"Pozycji: {len(c.lines)}  |  Sztuk: {sum(l.qty for l in c.lines)}", f"Suma pozycji: {fmt(c.subtotal)}"]
        if c.discount:
            lines.append(f"Rabat całość ({c.discount.label()}): -{fmt(c.cart_discount_amount)}")
        if c.points_used:
            lines.append(f"Punkty ({c.points_used}): -{fmt(c.points_discount)}")
        lines.append(f"Oszczędność: {fmt(c.total_savings)}")
        for rate, v in sorted(c.vat_breakdown().items()):
            lines.append(f"VAT {rate}%: {fmt(v)}")
        self.sum_lbl.setText("\n".join(lines))
        self.total_lbl.setText(fmt(c.total))
        if self.cust_display and self.cust_display.isVisible():
            self.cust_display.update_cart(self.cart, self.customer)

    def open_pay(self):
        sw = self.module_wins["sale"]
        if not self.cart.lines:
            return self._msg("Koszyk jest pusty")

        serial_lines: list[tuple[int, str, int]] = []
        for idx, l in enumerate(self.cart.lines):
            prow = self.db.c.execute("SELECT track_serial FROM products WHERE id=?", (l.product_id,)).fetchone()
            if prow and prow[0]:
                serial_lines.append((idx, l.name, max(1, int(l.qty))))
        serials_map = None
        if serial_lines:
            sn_dlg = SerialNumbersDialog(sw, self.db, serial_lines)
            self._active_serial_dlg = sn_dlg
            try:
                if sn_dlg.exec() != SerialNumbersDialog.Accepted:
                    return
                serials_map = sn_dlg.result_map
            finally:
                self._active_serial_dlg = None

        dlg = PayDialog(sw, self.cart.total, terminal=self.terminal, terminal_url=self.terminal_url)
        if dlg.exec() != PayDialog.Accepted or not dlg.result_val:
            return
        method, paid, want_inv = dlg.result_val
        total = self.cart.total
        savings = self.cart.total_savings
        lines_cnt = len(self.cart.lines)
        qty_cnt = sum(l.qty for l in self.cart.lines)
        earned = self.cart.points_earned if self.customer else 0
        used = self.cart.points_used if self.customer else 0
        cust_id = self.customer["id"] if self.customer else None

        cashier_nm = self.current_employee["name"] if self.current_employee else self.role
        sid = self.db.finalize_sale(self.cart, cust_id, method, paid, serials_map=serials_map, cashier_name=cashier_nm)
        # Zatwierdzenie statusów zamówień dopiero po pomyślnej sprzedaży
        if self._pending_order_settlements:
            settled_ids = []
            for s in self._pending_order_settlements:
                oid = s.get("order_id")
                if oid is not None:
                    self.db.update_order_status(oid, "zakończone/rozliczone")
                    settled_ids.append(f"#{oid}")
            if settled_ids:
                self.db.log_audit(
                    "ROZLICZENIE_ZAM",
                    f"Zakończono rozliczenie zamówień ({', '.join(settled_ids)}) na dokument sprzedaży ID {sid}",
                    actor=self.role,
                )
            self._pending_order_settlements = []
            self.load_orders()
            self.load_products()
            self.load_audit()
        if self.active_promo:
            self.db.use_promo(self.active_promo)
            self.active_promo = None
        change = paid - total
        srow = self.db.get_sale(sid)
        serials = [
            f"{it['name']}: {it['serial_number']}"
            for it in self.db.sale_items(sid)
            if "serial_number" in it.keys() and it["serial_number"]
        ]
        doc = srow["doc_number"] if srow and "doc_number" in srow.keys() and srow["doc_number"] else f"PAR #{sid:04d}"
        info = {"sale_id": sid, "doc": doc, "method": method, "total": total, "paid": paid, "change": change, "savings": savings, "lines": lines_cnt, "qty": qty_cnt, "earned": earned, "used": used, "serials": serials}
        self._clear_cart(revert_orders=False)
        if self.cust_display and self.cust_display.isVisible():
            self.cust_display.update_cart(self.cart, None, thank_you=info)
        self._refresh_home()
        self._msg(f"Sprzedaż {doc} zakończona! Metoda: {method} | Reszta: {fmt(change)}")
        if want_inv:
            InvoiceWizardDialog(sw, self.db, sid).exec()
        else:
            if self.db.get_setting("auto_show_receipt", "1") == "1":
                ReceiptEmulatorDialog(sw, self.db, sid).exec()
            SaleSummaryDialog(
                sw,
                info,
                lambda s_id: InvoiceWizardDialog(sw, self.db, s_id).exec(),
                on_receipt=lambda s_id: ReceiptEmulatorDialog(sw, self.db, s_id).exec(),
            ).exec()
        self.search_ed.setFocus()

    # ---------- PAGE: PRODUKTY
    def _build_products_page(self):
        lay = self.module_wins["products"].body_layout
        top = QHBoxLayout()
        self.p_search = QLineEdit()
        self.p_search.setPlaceholderText("Szukaj produktu...")
        self.p_search.textChanged.connect(self.load_products)
        self._register_search_scan_ctx(self.p_search, "search", "SZUKAJ PRODUKTU: skanuj EAN / SKU")
        top.addWidget(self.p_search, 1)
        self.p_sn_only = QCheckBox("Tylko z S/N")
        self.p_sn_only.stateChanged.connect(self.load_products)
        top.addWidget(self.p_sn_only)
        for txt, fn, obj in [
            ("Dodaj", self._add_product, "success"),
            ("Edytuj", self._edit_product, "primary"),
            ("Przyjęcie dostawy", self._open_delivery_mode, "accentBtn"),
            ("Przyjęcie PZ", self._open_pz_dialog, ""),
            ("Ruchy mag.", self._open_stock_movements, ""),
            ("Import CSV", self._import_products_csv, ""),
            ("Duplikuj", self._duplicate_product, ""),
            ("Korekta stanu", self._adjust_stock, ""),
            ("Usuń", self._del_product, "danger"),
        ]:
            b = QPushButton(txt)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(fn)
            top.addWidget(b)
        lay.addLayout(top)
        sub_bar = QHBoxLayout()
        lbl_dm = QPushButton("Etykiety DataMatrix (A4)")
        lbl_dm.clicked.connect(self._export_labels)
        lbl_sh = QPushButton("Etykiety cenowe na półkę (A4)")
        lbl_sh.clicked.connect(self._export_shelf_labels)
        sub_bar.addWidget(lbl_dm)
        sub_bar.addWidget(lbl_sh)
        sub_bar.addStretch()
        lay.addLayout(sub_bar)
        self.p_tbl = QTableWidget()
        _setup_table(self.p_tbl, ["ID", "Nazwa", "Kategoria", "EAN / SKU", "Cena", "VAT%", "Stan", "Min", "Gwar.", "S/N"], stretch_col=1)
        self.p_tbl.doubleClicked.connect(self._edit_product)
        self.p_tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.p_tbl.customContextMenuRequested.connect(self._product_ctx_menu)
        lay.addWidget(self.p_tbl, 1)

    def load_products(self):
        self.p_tbl.setSortingEnabled(False)
        self.p_tbl.setRowCount(0)
        only_sn = hasattr(self, "p_sn_only") and self.p_sn_only.isChecked()
        for r in self.db.search_products(self.p_search.text()):
            has_sn = bool(r["track_serial"]) if "track_serial" in r.keys() else False
            if only_sn and not has_sn:
                continue
            row = self.p_tbl.rowCount()
            self.p_tbl.insertRow(row)
            self.p_tbl.setItem(row, 0, _item(r["id"], True, user_id=r["id"]))
            self.p_tbl.setItem(row, 1, _item(r["name"]))
            self.p_tbl.setItem(row, 2, _item(r["category"]))
            self.p_tbl.setItem(row, 3, _item(r["ean"] or r["sku"] or ""))
            self.p_tbl.setItem(row, 4, _item(fmt(r["price"]), True))
            self.p_tbl.setItem(row, 5, _item(r["vat"], True))
            self.p_tbl.setItem(row, 6, _item(r["stock"], True))
            self.p_tbl.setItem(row, 7, _item(r["min_stock"], True))
            self.p_tbl.setItem(row, 8, _item(f"{r['warranty_months']} m"))
            self.p_tbl.setItem(row, 9, _item("Tak" if has_sn else "-"))
        self.p_tbl.setSortingEnabled(True)

    def _duplicate_product(self):
        if not self._require_manager(self.module_wins["products"]):
            return
        pid = _row_id(self.p_tbl)
        if not pid:
            return
        r = self.db.c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if not r:
            return
        self.db.add_product(
            f"{r['name']} (kopia)", r["category"], "", r["price"], r["vat"],
            0, r["warranty_months"], "", r["min_stock"],
            track_serial=(r["track_serial"] if "track_serial" in r.keys() else 0),
        )
        self.load_products()

    def _product_ctx_menu(self, pos):
        if not self.p_tbl.itemAt(pos):
            return
        menu = QMenu(self.p_tbl)
        menu.addAction("Edytuj produkt", self._edit_product)
        menu.addAction("Duplikuj produkt", self._duplicate_product)
        menu.addAction("Korekta stanu…", self._adjust_stock)
        pid = _row_id(self.p_tbl)
        if pid:
            r = self.db.c.execute("SELECT ean, sku FROM products WHERE id=?", (pid,)).fetchone()
            code = (r["ean"] or r["sku"] or "") if r else ""
            if code:
                menu.addAction(f"Kopiuj kod ({code})", lambda: QApplication.clipboard().setText(code))
        menu.addSeparator()
        menu.addAction("Usuń produkt", self._del_product)
        menu.exec(self.p_tbl.viewport().mapToGlobal(pos))

    def _add_product(self):
        if not self._require_manager(self.module_wins["products"]):
            return
        dlg = ProductFormDialog(self.module_wins["products"], self.db)
        self._open_win_modal(dlg, on_accept=self.load_products)

    def _open_delivery_mode(self):
        pw = self.module_wins["products"]
        if not self._require_manager(pw):
            return
        dlg = DeliveryDialog(
            pw,
            self.db,
            actor=self.role,
            on_stock_change=lambda: (self.load_products(), self._refresh_home()),
        )
        self._open_win_modal(dlg, on_finish=lambda: (self.load_products(), self.load_audit(), self._refresh_home()))

    def _open_pz_dialog(self):
        pw = self.module_wins["products"]
        if not self._require_manager(pw):
            return
        actor = self.current_employee["name"] if self.current_employee else self.role
        dlg = PzDialog(pw, self.db, actor=actor)
        self._open_win_modal(dlg, on_accept=lambda: (self.load_products(), self.load_audit(), self._refresh_home()))

    def _open_stock_movements(self):
        pw = self.module_wins["products"]
        pid = _row_id(self.p_tbl)
        dlg = StockMovementsDialog(pw, self.db, product_id=pid)
        self._open_win_modal(dlg)

    def _import_products_csv(self):
        pw = self.module_wins["products"]
        if not self._require_manager(pw):
            return
        path, _ = QFileDialog.getOpenFileName(pw, "Import produktów z CSV", "", "CSV (*.csv);;Wszystkie pliki (*.*)")
        if not path:
            return
        actor = self.current_employee["name"] if self.current_employee else self.role
        try:
            added, updated, skipped = self.db.import_products_csv(path, actor=actor)
            self.load_products()
            self.load_audit()
            self._refresh_home()
            QMessageBox.information(
                pw,
                "Import CSV zakończony",
                f"Dodano: {added}\nZaktualizowano: {updated}\nPominięto: {skipped}",
            )
        except Exception as e:
            QMessageBox.critical(pw, "Błąd importu CSV", str(e))

    def _export_shelf_labels(self):
        rows = self.db.search_products(self.p_search.text())
        if not rows:
            return
        open_shelf_labels_print(rows)

    def _edit_product(self):
        if not self._require_manager(self.module_wins["products"]):
            return
        pid = _row_id(self.p_tbl)
        if pid:
            dlg = ProductFormDialog(self.module_wins["products"], self.db, pid)
            self._open_win_modal(dlg, on_accept=self.load_products)

    def _adjust_stock(self):
        if not self._require_manager(self.module_wins["products"]):
            return
        pid = _row_id(self.p_tbl)
        if not pid:
            return
        val, ok = QInputDialog.getInt(self.module_wins["products"], "Korekta stanu", "Zmiana (+/-):", 0, -9999, 9999)
        if ok:
            self.db.adjust_stock(pid, val)
            self.load_products()

    def _del_product(self):
        if not self._require_manager(self.module_wins["products"]):
            return
        pid = _row_id(self.p_tbl)
        if pid and QMessageBox.question(self.module_wins["products"], "Potwierdzenie", "Usunąć wybrany produkt?") == QMessageBox.Yes:
            self.db.delete_product(pid)
            self.load_products()

    def _export_labels(self):
        rows = self.db.search_products(self.p_search.text())
        if not rows:
            return
        cards = "".join(
            f'<div class="label"><canvas class="dm" data-code="{_html.escape((r["ean"] or r["sku"] or str(r["id"])).strip())}"></canvas>'
            f'<div class="info"><div class="name">{_html.escape(r["name"][:30])}</div>'
            f'<div class="price">{fmt(r["price"])}</div>'
            f'<div class="code">{_html.escape((r["ean"] or r["sku"] or str(r["id"])).strip())}</div></div></div>'
            for r in rows
        )
        doc = (
            '<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Etykiety DataMatrix (A4)</title>'
            '<script src="https://unpkg.com/bwip-js@4.5.1/dist/bwip-js-min.js"></script><style>'
            '@page{size:A4;margin:0}*{box-sizing:border-box;border-radius:0}'
            'html,body{margin:0;padding:0;background:#fff;color:#000;font-family:Arial,sans-serif}'
            '.grid{display:grid;grid-template-columns:repeat(4,52.5mm);grid-auto-rows:29.7mm;gap:0;padding:0;margin:0;width:210mm}'
            '.label{margin:0;padding:2.5mm;border-right:0.25pt solid #000;border-bottom:0.25pt solid #000;display:flex;align-items:center;gap:2.5mm;overflow:hidden;break-inside:avoid}'
            '.dm{width:17mm;height:17mm;flex-shrink:0}.info{min-width:0;line-height:1.18}'
            '.name{font-size:7.5pt;font-weight:700}.price{font-size:10pt;font-weight:700}.code{font-size:7pt;font-family:monospace}'
            '</style></head><body><div class="grid">' + cards + '</div><script>'
            "document.querySelectorAll('canvas.dm').forEach(cv=>{try{bwipjs.toCanvas(cv,{bcid:'datamatrix',text:cv.dataset.code,scale:3,includetext:false});}catch(e){}});"
            '</script></body></html>'
        )
        open_for_print("etykiety_datamatrix_A4.html", doc, auto_print=True)

    # ---------- PAGE: KLIENCI
    def _build_customers_page(self):
        lay = self.module_wins["customers"].body_layout
        top = QHBoxLayout()
        self.c_search = QLineEdit()
        self.c_search.setPlaceholderText("Szukaj klienta / firmy...")
        self.c_search.textChanged.connect(self.load_customers)
        self._register_search_scan_ctx(self.c_search, "search", "SZUKAJ KLIENTA: skanuj kartę KL-/FR-")
        top.addWidget(self.c_search, 1)
        seg_row, _, _, self._get_c_flt = _seg_group(["Wszyscy", "Prywatni", "Firmy"], "Wszyscy", lambda _: self.load_customers())
        top.addLayout(seg_row)
        for txt, fn, obj in [
            ("Dodaj klienta / firmę", self._add_customer, "success"),
            ("Edytuj", self._edit_customer, "primary"),
            ("Drukuj kartę…", self._export_customer_card, ""),
            ("Usuń", self._del_customer, "danger"),
        ]:
            b = QPushButton(txt)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(fn)
            top.addWidget(b)
        lay.addLayout(top)
        self.c_tbl = QTableWidget()
        _setup_table(self.c_tbl, ["ID", "Typ", "Karta", "Imię i nazwisko / Firma", "Telefon", "NIP", "Adres", "Pkt", "Wydano"], stretch_col=3)
        self.c_tbl.doubleClicked.connect(self._edit_customer)
        self.c_tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.c_tbl.customContextMenuRequested.connect(self._customer_ctx_menu)
        lay.addWidget(self.c_tbl, 1)

    def load_customers(self):
        self.c_tbl.setSortingEnabled(False)
        self.c_tbl.setRowCount(0)
        flt = self._get_c_flt()
        for r in self.db.customers(self.c_search.text()):
            ctype = r["customer_type"] if "customer_type" in r.keys() else ("firma" if r["nip"] else "prywatny")
            if flt == "Prywatni" and ctype != "prywatny":
                continue
            if flt == "Firmy" and ctype != "firma":
                continue
            row = self.c_tbl.rowCount()
            self.c_tbl.insertRow(row)
            self.c_tbl.setItem(row, 0, _item(r["id"], True, user_id=r["id"]))
            self.c_tbl.setItem(row, 1, _item("Firma" if ctype == "firma" else "Prywatny"))
            self.c_tbl.setItem(row, 2, _item(r["card"]))
            self.c_tbl.setItem(row, 3, _item(r["name"]))
            self.c_tbl.setItem(row, 4, _item(r["phone"]))
            self.c_tbl.setItem(row, 5, _item(r["nip"]))
            self.c_tbl.setItem(row, 6, _item(r["address"]))
            self.c_tbl.setItem(row, 7, _item(r["points"], True))
            self.c_tbl.setItem(row, 8, _item(fmt(r["spent"]), True))
        self.c_tbl.setSortingEnabled(True)

    def _add_customer(self):
        dlg = CustomerFormDialog(self.module_wins["customers"], self.db)
        self._open_win_modal(dlg, on_accept=self.load_customers)

    def _edit_customer(self):
        cid = _row_id(self.c_tbl)
        if not cid:
            return
        dlg = CustomerFormDialog(self.module_wins["customers"], self.db, cid)

        def _ok():
            self.load_customers()
            if self.customer and self.customer["id"] == cid and dlg.saved_customer:
                self.customer = dlg.saved_customer
                self._redraw_cart()

        self._open_win_modal(dlg, on_accept=_ok)

    def _export_customer_card(self):
        cid = _row_id(self.c_tbl)
        if not cid:
            return
        cu = self.db.c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not cu:
            return
        seller = _html.escape(self.db.get_setting("seller_name", "AmperePOS"))
        cname = _html.escape(cu["name"])
        card = _html.escape(cu["card"])
        doc = (
            f'<!DOCTYPE html><html lang="pl"><head><meta charset="utf-8"><title>Karta klienta {card}</title>'
            '<script src="https://unpkg.com/bwip-js@4.5.1/dist/bwip-js-min.js"></script><style>'
            '@page{size:A4;margin:10mm}*{box-sizing:border-box;border-radius:0}'
            'body{margin:0;padding:0;font-family:Arial,sans-serif;background:#fff;color:#000}'
            '.card{width:85.6mm;height:54mm;border:0.5pt solid #000;padding:5mm;display:flex;flex-direction:column;justify-content:space-between}'
            '.top{border-bottom:1pt solid #000;padding-bottom:2mm;display:flex;justify-content:space-between;align-items:baseline}'
            '.store{font-size:10pt;font-weight:700}.tag{font-size:7pt;text-transform:uppercase}'
            '.mid{display:flex;align-items:center;gap:4mm;margin-top:2mm}.dm{width:24mm;height:24mm;flex-shrink:0}'
            '.name{font-size:11pt;font-weight:700;margin-bottom:1.5mm}.code{font-size:10pt;font-family:monospace;font-weight:700}'
            '.foot{font-size:7pt;border-top:0.5pt solid #000;padding-top:1.5mm}'
            '</style></head><body><div class="card">'
            f'<div class="top"><span class="store">{seller}</span><span class="tag">Karta klienta</span></div>'
            f'<div class="mid"><canvas class="dm" data-code="{card}"></canvas><div><div class="name">{cname}</div><div class="code">{card}</div></div></div>'
            '<div class="foot">Zeskanuj kod przy kasie, aby naliczać i wykorzystywać punkty lojalnościowe.</div>'
            '</div><script>'
            "document.querySelectorAll('canvas.dm').forEach(cv=>{try{bwipjs.toCanvas(cv,{bcid:'datamatrix',text:cv.dataset.code,scale:4,includetext:false});}catch(e){}});"
            '</script></body></html>'
        )
        open_for_print(f"karta_{cu['card']}.html", doc, auto_print=True)

    def _del_customer(self):
        if not self._require_manager(self.module_wins["customers"]):
            return
        cid = _row_id(self.c_tbl)
        if cid and QMessageBox.question(self.module_wins["customers"], "Potwierdzenie", "Usunąć wybranego klienta?") == QMessageBox.Yes:
            self.db.delete_customer(cid)
            self.load_customers()

    # ---------- PAGE: ZAMÓWIENIA
    def _build_orders_page(self):
        lay = self.module_wins["orders"].body_layout
        top = QHBoxLayout()
        self.o_search = QLineEdit()
        self.o_search.setPlaceholderText("Szukaj zamówienia...")
        self.o_search.textChanged.connect(self.load_orders)
        self._register_search_scan_ctx(self.o_search, "search", "SZUKAJ ZAMÓWIENIA: skanuj produkt / klienta")
        self.o_flt = QComboBox()
        self.o_flt.addItems(["Wszystkie", "oczekuje", "zamówione", "oczekuje na odbiór", "zakończone/rozliczone", "anulowane"])
        self.o_flt.currentTextChanged.connect(self.load_orders)
        self.o_hide_done = QCheckBox("Ukryj zakończone")
        self.o_hide_done.stateChanged.connect(self.load_orders)
        top.addWidget(self.o_search, 1)
        top.addWidget(self.o_flt)
        top.addWidget(self.o_hide_done)
        add_b = QPushButton("Nowe zamówienie")
        add_b.setObjectName("success")
        add_b.clicked.connect(lambda: self._open_win_modal(OrderDialog(self.module_wins["orders"], self.db), on_accept=lambda: (self.load_orders(), self._refresh_home())))
        ed_b = QPushButton("Edytuj")
        ed_b.setObjectName("primary")
        ed_b.clicked.connect(self._edit_order)
        settle_b = QPushButton("Rozlicz (→ Stan + Kasa)")
        settle_b.setObjectName("accentBtn")
        settle_b.clicked.connect(self._settle_order)
        dep_b = QPushButton("Zaliczka (KP)")
        dep_b.clicked.connect(self._order_deposit_kp)
        top.addWidget(add_b)
        top.addWidget(ed_b)
        top.addWidget(dep_b)
        top.addWidget(settle_b)
        lay.addLayout(top)

        sbar = QHBoxLayout()
        sbar.addWidget(QLabel("Zmień status:"))
        for lbl, st, obj in [
            ("Oczekuje", "oczekuje", ""),
            ("Zamówione", "zamówione", ""),
            ("Do odbioru", "oczekuje na odbiór", "primary"),
            ("Zakończone", "zakończone/rozliczone", "success"),
            ("Anulowane", "anulowane", ""),
        ]:
            b = QPushButton(lbl)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(lambda _=False, s=st: self._set_order(s))
            sbar.addWidget(b)
        sbar.addStretch()
        dl = QPushButton("Usuń")
        dl.setObjectName("danger")
        dl.clicked.connect(self._del_order)
        sbar.addWidget(dl)
        lay.addLayout(sbar)

        self.o_tbl = QTableWidget()
        _setup_table(self.o_tbl, ["#", "Data", "Produkt", "Il.", "Klient", "Telefon", "Zaliczka", "Status", "Uwagi"], stretch_col=2)
        self.o_tbl.setColumnWidth(1, 145)
        self.o_tbl.setColumnWidth(6, 95)
        self.o_tbl.setColumnWidth(7, 175)
        self.o_tbl.itemSelectionChanged.connect(self._show_order_items)
        self.o_tbl.doubleClicked.connect(self._edit_order)
        lay.addWidget(self.o_tbl, 2)

        lbl = QLabel("Pozycje wybranego zamówienia:")
        lbl.setObjectName("muted")
        lay.addWidget(lbl)
        self.oi_tbl = QTableWidget()
        _setup_table(self.oi_tbl, ["Produkt", "Ilość", "Źródło"], stretch_col=0, sortable=False)
        self.oi_tbl.setMaximumHeight(160)
        lay.addWidget(self.oi_tbl, 1)

    def load_orders(self):
        self.o_tbl.setSortingEnabled(False)
        self.o_tbl.setRowCount(0)
        flt = self.o_flt.currentText()
        q = self.o_search.text().strip().lower()
        theme_mode = getattr(self, "_active_theme", self.db.get_setting("theme", "dark"))
        fg = "#0f172a" if theme_mode == "light" else "#f8fafc"
        hide_done = hasattr(self, "o_hide_done") and self.o_hide_done.isChecked() and flt == "Wszystkie"
        for r in self.db.orders_list("" if flt == "Wszystkie" else flt):
            if hide_done and r["status"] in ("zakończone/rozliczone", "odebrane", "anulowane"):
                continue
            if q and q not in r["product_name"].lower() and q not in (r["customer_name"] or "").lower() and q not in (r["phone"] or "").lower():
                continue
            row = self.o_tbl.rowCount()
            self.o_tbl.insertRow(row)
            bg = order_status_bg(r["status"], theme_mode)
            dep = self.db.order_deposit_total(int(r["id"]))
            for ci, (txt, ar, uid) in enumerate([
                (r["id"], True, r["id"]), (r["ts"].replace("T", " "), False, None),
                (r["product_name"], False, None), (r["qty"], True, None),
                (r["customer_name"], False, None), (r["phone"], False, None),
                (fmt(dep) if dep > 0 else "-", True, None),
                (r["status"], False, None), (r["note"], False, None),
            ]):
                self.o_tbl.setItem(row, ci, _item(txt, ar, uid, color=(fg if bg else None), bg=bg))
        self.o_tbl.setSortingEnabled(True)

    def _show_order_items(self):
        self.oi_tbl.setRowCount(0)
        oid = _row_id(self.o_tbl)
        if not oid:
            return
        for it in self.db.order_items_list(oid):
            r = self.oi_tbl.rowCount()
            self.oi_tbl.insertRow(r)
            self.oi_tbl.setItem(r, 0, _item(it["product_name"]))
            self.oi_tbl.setItem(r, 1, _item(it["qty"], True))
            self.oi_tbl.setItem(r, 2, _item("Z bazy" if it["product_id"] else "Ręczne"))

    def _edit_order(self):
        oid = _row_id(self.o_tbl)
        if oid:
            dlg = OrderDialog(self.module_wins["orders"], self.db, order_id=oid)
            self._open_win_modal(dlg, on_accept=lambda: (self.load_orders(), self._refresh_home()))

    def _set_order(self, st: str):
        oid = _row_id(self.o_tbl)
        if oid:
            self.db.update_order_status(oid, st)
            self.load_orders()
            self._refresh_home()

    def _del_order(self):
        oid = _row_id(self.o_tbl)
        if oid:
            self.db.delete_order(oid)
            self.load_orders()
            self._refresh_home()

    def _settle_order(self):
        ow = self.module_wins["orders"]
        oid = _row_id(self.o_tbl)
        if not oid:
            return
        order = self.db.get_order(oid)
        if not order:
            return
        if order["status"] == "anulowane":
            QMessageBox.warning(ow, "Rozliczenie zamówienia", "Nie można rozliczyć anulowanego zamówienia.")
            return
        if order["status"] in ("odebrane", "zakończone/rozliczone"):
            if QMessageBox.question(ow, "Zamówienie już rozliczone", f"Zamówienie #{oid} ma już status „{order['status']}”.\nCzy na pewno ponownie dodać je na stan i do paragonu?") != QMessageBox.Yes:
                return
        items = self.db.order_items_list(oid)
        if not items:
            QMessageBox.warning(ow, "Rozliczenie zamówienia", "To zamówienie nie ma żadnych pozycji.")
            return

        db_items = []
        skipped_manual = []
        for it in items:
            pid = it["product_id"]
            if pid:
                prow = self.db.c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
                if prow:
                    db_items.append((prow, max(1, int(it["qty"] or 1))))
                    continue
            skipped_manual.append(f"{it['qty']}x {it['product_name']}")

        if not db_items:
            QMessageBox.warning(
                ow,
                "Brak produktów z bazy",
                "Pozycje tego zamówienia zostały wpisane ręcznie i nie są powiązane z bazą produktów.\n"
                "Edytuj zamówienie i wybierz produkty z bazy, aby rozliczyć je na stan i paragon.",
            )
            return

        if self.cart.lines:
            ans = QMessageBox.question(
                ow,
                "Aktywny koszyk",
                "Na paragonie znajdują się już produkty.\n"
                "Kliknij „Tak”, aby wyczyścić koszyk i wczytać tylko to zamówienie,\n"
                "lub „Nie”, aby dopisać pozycje do obecnego koszyka.",
                QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
            )
            if ans == QMessageBox.Cancel:
                return
            if ans == QMessageBox.Yes:
                self._clear_cart()

        added_desc = []
        added_map: dict[int, int] = {}
        for prow, qty in db_items:
            self.db.adjust_stock(prow["id"], qty)
            fresh = self.db.c.execute("SELECT * FROM products WHERE id=?", (prow["id"],)).fetchone()
            self.cart.add(fresh["id"], fresh["name"], fresh["price"], fresh["vat"], qty=qty)
            added_map[fresh["id"]] = added_map.get(fresh["id"], 0) + qty
            added_desc.append(f"{qty}x {fresh['name']}")

        self._pending_order_settlements.append({
            "order_id": oid,
            "prev_status": order["status"],
            "items": added_map,
        })

        if order["customer_id"]:
            cu = self.db.c.execute("SELECT * FROM customers WHERE id=?", (order["customer_id"],)).fetchone()
            if cu:
                self.customer = cu
                self.cart.points_used = 0

        # Status zamówienia zmieniamy na „zakończone/rozliczone” dopiero po opłaceniu paragonu
        self.db.log_audit(
            "ROZLICZENIE_ZAM_START",
            f"Zamówienie #{oid} -> tymczasowo przyjęte na stan i do koszyka: {', '.join(added_desc)}",
            actor=self.role,
        )
        self.load_orders()
        self.load_products()
        self.load_audit()
        self._redraw_cart()
        self._refresh_home()
        self.show_page("sale")

        msg = (
            f"Zamówienie #{oid}: przyjęto tymczasowo na stan i dodano na paragon ({len(db_items)} poz.). "
            "Jeśli sprzedaż nie zostanie zakończona, ilości zostaną automatycznie zdjęte ze stanu."
        )
        if skipped_manual:
            msg += f"\nPominięto pozycje ręczne (brak w bazie): {', '.join(skipped_manual)}"
        self._msg(msg.replace("\n", " | "))
        if skipped_manual:
            QMessageBox.information(self.module_wins["sale"], "Rozliczenie zamówienia", msg)

    # ---------- PAGE: REKLAMACJE
    def _build_claims_page(self):
        lay = self.module_wins["claims"].body_layout
        top = QHBoxLayout()
        self.cl_search = QLineEdit()
        self.cl_search.setPlaceholderText("Szukaj po nr PAR/FV, produkcie, kliencie, telefonie lub powodzie...")
        self.cl_search.textChanged.connect(self.load_claims)
        self._register_search_scan_ctx(self.cl_search, "search", "SZUKAJ REKLAMACJI: skanuj PAR/FV lub S/N")
        self.cl_st_flt = QComboBox()
        self.cl_st_flt.addItems(["Wszystkie", "przyjęta", "w serwisie", "gotowa do odbioru", "zakończona", "odrzucona"])
        self.cl_st_flt.currentTextChanged.connect(self.load_claims)
        self.cl_res_flt = QComboBox()
        self.cl_res_flt.addItems(["Wszystkie opcje", "zwrot", "wymiana", "naprawa"])
        self.cl_res_flt.currentTextChanged.connect(self.load_claims)
        new_b = QPushButton("Nowa reklamacja")
        new_b.setObjectName("success")
        new_b.clicked.connect(lambda: self._open_claim_dialog(self.module_wins["claims"]))
        pr_b = QPushButton("Drukuj protokół…")
        pr_b.setObjectName("primary")
        pr_b.clicked.connect(self._print_claim_protocol)
        view_b = QPushButton("Podgląd dok.")
        view_b.clicked.connect(self._preview_claim_sale)
        note_b = QPushButton("Notatka")
        note_b.clicked.connect(self._edit_claim_note)
        top.addWidget(self.cl_search, 1)
        top.addWidget(self.cl_st_flt)
        top.addWidget(self.cl_res_flt)
        top.addWidget(new_b)
        top.addWidget(note_b)
        top.addWidget(view_b)
        top.addWidget(pr_b)
        lay.addLayout(top)

        sbar = QHBoxLayout()
        sbar.addWidget(QLabel("Zmień status:"))
        for lbl, st in [("Przyjęta", "przyjęta"), ("W serwisie", "w serwisie"), ("Gotowa", "gotowa do odbioru"), ("Zakończona", "zakończona"), ("Odrzucona", "odrzucona")]:
            b = QPushButton(lbl)
            if st == "zakończona":
                b.setObjectName("success")
            b.clicked.connect(lambda _=False, s=st: self._set_claim(s))
            sbar.addWidget(b)
        sbar.addStretch()
        dl = QPushButton("Usuń")
        dl.setObjectName("danger")
        dl.clicked.connect(self._del_claim)
        sbar.addWidget(dl)
        lay.addLayout(sbar)

        self.cl_tbl = QTableWidget()
        _setup_table(self.cl_tbl, ["#", "Data", "Dok. oryginalny", "Produkt", "Il.", "Rozwiązanie", "Uszk.", "Magazyn", "Kwota", "Klient", "Telefon", "Status", "Powód"], stretch_col=3)
        self.cl_tbl.doubleClicked.connect(self._edit_claim_note)
        self.cl_tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.cl_tbl.customContextMenuRequested.connect(self._claim_ctx_menu)
        lay.addWidget(self.cl_tbl, 1)

    def load_claims(self):
        self.cl_tbl.setSortingEnabled(False)
        self.cl_tbl.setRowCount(0)
        st = "" if self.cl_st_flt.currentText() == "Wszystkie" else self.cl_st_flt.currentText()
        rf = "" if self.cl_res_flt.currentText() == "Wszystkie opcje" else self.cl_res_flt.currentText()
        q = self.cl_search.text().strip().lower()
        res_names = {"zwrot": "Zwrot pieniędzy", "wymiana": "Wymiana towaru", "naprawa": "Naprawa/serwis"}
        for r in self.db.claims_list(status=st, resolution=rf):
            orig_doc = ((r["doc_number"] if "doc_number" in r.keys() else "") or (f"#{r['sale_id']}" if r["sale_id"] else "-"))
            if q and q not in r["product_name"].lower() and q not in (r["customer_name"] or "").lower() and q not in (r["reason"] or "").lower() and q not in orig_doc.lower() and q not in (r["phone"] or "").lower():
                continue
            stock_txt = "Wydano nową szt." if r["resolution"] == "wymiana" else ("Wrócił na stan" if r["return_to_stock"] else "Bez powrotu")
            row = self.cl_tbl.rowCount()
            self.cl_tbl.insertRow(row)
            for ci, (txt, ar, uid) in enumerate([
                (r["id"], True, r["id"]), (r["ts"].replace("T", " "), False, None),
                (orig_doc, False, None),
                (r["product_name"], False, None), (r["qty"], True, None),
                (res_names.get(r["resolution"], r["resolution"]), False, None),
                ("Tak" if r["damaged"] else "Nie", False, None), (stock_txt, False, None),
                (fmt(r["refund_amount"]) if r["refund_amount"] else "-", True, None),
                (r["customer_name"] or "-", False, None), (r["phone"] or "-", False, None),
                (r["status"], False, None), (r["reason"] or "-", False, None),
            ]):
                self.cl_tbl.setItem(row, ci, _item(txt, ar, uid))
        self.cl_tbl.setSortingEnabled(True)

    def _set_claim(self, st: str):
        cid = _row_id(self.cl_tbl)
        if cid:
            self.db.update_claim_status(cid, st, actor=self.role)
            self.load_claims()
            self.load_audit()
            self._refresh_home()

    def _print_claim_protocol(self):
        cid = _row_id(self.cl_tbl)
        if cid:
            save_claim_protocol_dialog(self.db, cid, parent=self.module_wins["claims"])

    def _edit_claim_note(self):
        cw = self.module_wins["claims"]
        cid = _row_id(self.cl_tbl)
        if not cid:
            return
        row = self.db.c.execute("SELECT product_name, note, status FROM claims WHERE id=?", (cid,)).fetchone()
        if not row:
            return
        txt, ok = QInputDialog.getMultiLineText(
            cw,
            f"Notatka / decyzja serwisu - Reklamacja #{cid}",
            f"Produkt: {row['product_name']} (status: {row['status']})\nNotatka / numer zgłoszenia / decyzja:",
            row["note"] or "",
        )
        if not ok:
            return
        self.db.c.execute("UPDATE claims SET note=? WHERE id=?", (txt.strip(), cid))
        self.db.log_audit("REKLAMACJA_NOTATKA", f"#{cid}: {txt.strip()[:80]}", actor=self.role)
        self.db.c.commit()
        self.load_claims()
        self.load_audit()
        self._msg(f"Zapisano notatkę do reklamacji #{cid}")

    def _preview_claim_sale(self):
        cw = self.module_wins["claims"]
        cid = _row_id(self.cl_tbl)
        if not cid:
            return
        row = self.db.c.execute("SELECT sale_id FROM claims WHERE id=?", (cid,)).fetchone()
        if not row or not row["sale_id"]:
            QMessageBox.information(cw, "Podgląd dokumentu", "Ta reklamacja nie ma powiązanego paragonu ani faktury.")
            return
        self._open_sale_preview(int(row["sale_id"]))

    def _claim_ctx_menu(self, pos):
        if not self.cl_tbl.itemAt(pos):
            return
        menu = QMenu(self.cl_tbl)
        menu.addAction("Edytuj notatkę / decyzję", self._edit_claim_note)
        menu.addAction("Podgląd dokumentu oryginalnego", self._preview_claim_sale)
        menu.addAction("Drukuj protokół…", self._print_claim_protocol)
        st_menu = menu.addMenu("Zmień status")
        for lbl, st in [
            ("Przyjęta", "przyjęta"),
            ("W serwisie", "w serwisie"),
            ("Gotowa do odbioru", "gotowa do odbioru"),
            ("Zakończona", "zakończona"),
            ("Odrzucona", "odrzucona"),
        ]:
            st_menu.addAction(lbl, lambda _=False, s=st: self._set_claim(s))
        menu.addSeparator()
        menu.addAction("Usuń reklamację", self._del_claim)
        menu.exec(self.cl_tbl.viewport().mapToGlobal(pos))

    def _del_claim(self):
        if not self._require_manager(self.module_wins["claims"]):
            return
        cid = _row_id(self.cl_tbl)
        if cid and QMessageBox.question(self.module_wins["claims"], "Potwierdzenie", "Usunąć reklamację?") == QMessageBox.Yes:
            self.db.delete_claim(cid)
            self.load_claims()
            self._refresh_home()

    # ---------- PAGE: KUPONY
    def _build_promos_page(self):
        lay = self.module_wins["promos"].body_layout
        top = QHBoxLayout()
        add_b = QPushButton("Dodaj kupon")
        add_b.setObjectName("success")
        add_b.clicked.connect(lambda: self._require_manager(self.module_wins["promos"]) and self._open_win_modal(PromoFormDialog(self.module_wins["promos"], self.db), on_accept=self.load_promos))
        dl_b = QPushButton("Usuń")
        dl_b.setObjectName("danger")
        dl_b.clicked.connect(self._del_promo)
        top.addWidget(add_b)
        top.addWidget(dl_b)
        top.addStretch()
        lay.addLayout(top)
        self.pr_tbl = QTableWidget()
        _setup_table(self.pr_tbl, ["#", "Kod kuponu", "Typ", "Wartość", "Ważny do", "Użycia"], stretch_col=1)
        lay.addWidget(self.pr_tbl, 1)

    def load_promos(self):
        self.pr_tbl.setRowCount(0)
        for r in self.db.promos_list():
            row = self.pr_tbl.rowCount()
            self.pr_tbl.insertRow(row)
            self.pr_tbl.setItem(row, 0, _item(r["id"], True, user_id=r["id"]))
            self.pr_tbl.setItem(row, 1, _item(r["code"]))
            self.pr_tbl.setItem(row, 2, _item("Procent (%)" if r["kind"] == "pct" else "Kwota (zł)"))
            self.pr_tbl.setItem(row, 3, _item(f"{r['value'] / 100:g}%" if r["kind"] == "pct" else fmt(r["value"]), True))
            self.pr_tbl.setItem(row, 4, _item(r["expires_at"] or "bez terminu"))
            self.pr_tbl.setItem(row, 5, _item(f"{r['uses_count']} / {r['max_uses']}" if r["max_uses"] else f"{r['uses_count']} / ∞", True))

    def _del_promo(self):
        pid = _row_id(self.pr_tbl)
        if pid:
            self.db.delete_promo(pid)
            self.load_promos()

    # ---------- PAGE: HISTORIA I RAPORTY
    def _build_sales_page(self):
        lay = self.module_wins["sales"].body_layout
        top = QHBoxLayout()
        self.s_summary = QLabel("")
        self.s_summary.setStyleSheet("font-weight:700;")
        top.addWidget(self.s_summary)
        top.addStretch()
        for txt, fn, obj in [
            ("Eksport CSV", self._export_csv, ""),
            ("Paragon", self._open_receipt, ""),
            ("Faktura VAT", self._export_invoice, "primary"),
            ("Korekta", self._export_correction, ""),
            ("Zwrot", self._return_sale, ""),
            ("Protokół zwrotu", self._print_return_protocol, ""),
            ("Reklamacja", self._claim_from_sale, "danger"),
        ]:
            b = QPushButton(txt)
            if obj:
                b.setObjectName(obj)
            b.clicked.connect(fn)
            top.addWidget(b)
        lay.addLayout(top)

        rep = QHBoxLayout()
        self.rep_cb = QComboBox()
        self.rep_cb.addItems(list(PERIODS.keys()))
        rep_b = QPushButton("Drukuj raport (PDF / HTML)…")
        rep_b.setObjectName("success")
        rep_b.clicked.connect(lambda: save_report_dialog(self.db, PERIODS.get(self.rep_cb.currentText(), "daily"), parent=self.module_wins["sales"]))
        sh_b = QPushButton("Zmiana / Raporty X/Z")
        sh_b.setObjectName("primary")
        sh_b.clicked.connect(lambda: self._open_shift_dialog(self.module_wins["sales"]))
        rep.addWidget(self.rep_cb)
        rep.addWidget(rep_b)
        rep.addWidget(sh_b)
        rep.addStretch()
        seg_row, _, _, self._get_s_type = _seg_group(["Wszystkie", "Detaliczne", "Na firmę"], "Wszystkie", lambda _: self.load_sales())
        rep.addLayout(seg_row)
        lay.addLayout(rep)

        flt = QHBoxLayout()
        self.s_search = QLineEdit()
        self.s_search.setPlaceholderText("Nr PAR/FV, S/N, klient, tel., NIP, produkt, EAN...")
        self.s_search.textChanged.connect(self.load_sales)
        self._register_search_scan_ctx(self.s_search, "search", "SZUKAJ W HISTORII: skanuj PAR/FV, S/N, EAN lub kartę")
        self.s_meth = QComboBox()
        self.s_meth.addItems(["Wszystkie metody", "gotówka", "karta", "BLIK", "mieszana"])
        self.s_meth.currentTextChanged.connect(self.load_sales)
        self.s_from = QLineEdit()
        self.s_from.setPlaceholderText("Od YYYY-MM-DD")
        self.s_from.setFixedWidth(120)
        self.s_from.textChanged.connect(self.load_sales)
        self.s_to = QLineEdit()
        self.s_to.setPlaceholderText("Do YYYY-MM-DD")
        self.s_to.setFixedWidth(120)
        self.s_to.textChanged.connect(self.load_sales)
        b_td = QPushButton("Dziś")
        b_td.clicked.connect(lambda: (self.s_from.setText(datetime.now().strftime("%Y-%m-%d")), self.s_to.setText(datetime.now().strftime("%Y-%m-%d"))))
        b_7 = QPushButton("7 dni")
        b_7.clicked.connect(lambda: (self.s_from.setText((datetime.now() - timedelta(days=6)).strftime("%Y-%m-%d")), self.s_to.setText(datetime.now().strftime("%Y-%m-%d"))))
        b_cl = QPushButton("Wyczyść")
        b_cl.clicked.connect(lambda: (self.s_search.clear(), self.s_from.clear(), self.s_to.clear(), self.s_meth.setCurrentIndex(0)))
        flt.addWidget(self.s_search, 1)
        flt.addWidget(self.s_meth)
        flt.addWidget(self.s_from)
        flt.addWidget(self.s_to)
        flt.addWidget(b_td)
        flt.addWidget(b_7)
        flt.addWidget(b_cl)
        lay.addLayout(flt)

        self.s_tbl = QTableWidget()
        _setup_table(self.s_tbl, ["Dokument", "Typ", "Data", "Klient", "Metoda", "Suma", "Rabaty", "Pkt +/-", "Korekty / status"], stretch_col=4)
        self.s_tbl.itemSelectionChanged.connect(self._show_sale_items)
        self.s_tbl.doubleClicked.connect(self._open_receipt)
        self.s_tbl.setContextMenuPolicy(Qt.CustomContextMenu)
        self.s_tbl.customContextMenuRequested.connect(self._sales_ctx_menu)
        lay.addWidget(self.s_tbl, 3)

        lay.addWidget(QLabel("Pozycje wybranego dokumentu:"))
        self.si_tbl = QTableWidget()
        _setup_table(self.si_tbl, ["Produkt", "Ilość", "Cena", "Rabat", "Razem", "Nr seryjny"], stretch_col=0, sortable=False)
        self.si_tbl.setMaximumHeight(140)
        lay.addWidget(self.si_tbl, 1)

        chdr = QHBoxLayout()
        chdr.addWidget(QLabel("Wystawione korekty (FK) dla wybranego dokumentu:"))
        chdr.addStretch()
        cpr = QPushButton("Drukuj wybraną FK…")
        cpr.setObjectName("primary")
        cpr.clicked.connect(self._print_selected_corr)
        chdr.addWidget(cpr)
        lay.addLayout(chdr)
        self.sc_tbl = QTableWidget()
        _setup_table(self.sc_tbl, ["Numer FK", "Data", "Tryb / metoda", "Różnica", "Przyczyna", "Rola"], stretch_col=4, sortable=False)
        self.sc_tbl.setMaximumHeight(120)
        lay.addWidget(self.sc_tbl, 1)

    def load_sales(self):
        day, s, _, _ = self.db.daily_report()
        self.s_summary.setText(f"Dziś ({day}): {s['n']} trans.  |  Obrót: {fmt(s['t'])}  |  Rabaty: {fmt(s['d'])}")
        self.s_tbl.setSortingEnabled(False)
        self.s_tbl.setRowCount(0)
        corr_map = self.db.correction_summary_by_sale()
        returned_ids = {r["sale_id"] for r in self.db.returns_list(limit=10000)}
        rows = self.db.search_sales(self.s_search.text(), self._get_s_type(), self.s_meth.currentText(), self.s_from.text(), self.s_to.text())
        for r in rows:
            is_firm = (r["doc_type"] if "doc_type" in r.keys() and r["doc_type"] else "PAR") == "FV"
            doc_no = r["doc_number"] if "doc_number" in r.keys() and r["doc_number"] else f"PAR #{r['id']:04d}"
            if r["id"] in returned_ids:
                corr_txt = "Zwrot całości"
            elif r["id"] in corr_map:
                cnt, dg = corr_map[r["id"]]
                corr_txt = f"Korekta ({cnt}): {'+' if dg > 0 else ''}{fmt(dg)}"
            else:
                corr_txt = "-"
            row = self.s_tbl.rowCount()
            self.s_tbl.insertRow(row)
            self.s_tbl.setItem(row, 0, _item(doc_no, False, user_id=r["id"]))
            self.s_tbl.setItem(row, 1, _item("Firma" if is_firm else "Detal"))
            self.s_tbl.setItem(row, 2, _item(r["ts"].replace("T", " ")))
            self.s_tbl.setItem(row, 3, _item(r["customer_name"] or "-"))
            self.s_tbl.setItem(row, 4, _item(r["method"]))
            self.s_tbl.setItem(row, 5, _item(fmt(r["total"]), True))
            self.s_tbl.setItem(row, 6, _item(fmt(r["savings"]), True))
            self.s_tbl.setItem(row, 7, _item(f"+{r['points_earned']} / -{r['points_used']}", True))
            self.s_tbl.setItem(row, 8, _item(corr_txt))
        self.s_tbl.setSortingEnabled(True)

    def _show_sale_items(self):
        self.si_tbl.setRowCount(0)
        self.sc_tbl.setRowCount(0)
        sid = _row_id(self.s_tbl)
        if not sid:
            return
        for r in self.db.sale_items(sid):
            row = self.si_tbl.rowCount()
            self.si_tbl.insertRow(row)
            self.si_tbl.setItem(row, 0, _item(r["name"]))
            self.si_tbl.setItem(row, 1, _item(r["qty"], True))
            self.si_tbl.setItem(row, 2, _item(fmt(r["price"]), True))
            self.si_tbl.setItem(row, 3, _item(r["discount"]))
            self.si_tbl.setItem(row, 4, _item(fmt(r["final"]), True))
            sn = (r["serial_number"] if "serial_number" in r.keys() else "") or "-"
            self.si_tbl.setItem(row, 5, _item(sn))
        for c in self.db.corrections_list(sale_id=sid):
            row = self.sc_tbl.rowCount()
            self.sc_tbl.insertRow(row)
            self.sc_tbl.setItem(row, 0, _item(c["number"], False, user_id=c["id"]))
            self.sc_tbl.setItem(row, 1, _item(c["ts"].replace("T", " ")))
            self.sc_tbl.setItem(row, 2, _item(f"{c['settlement_mode']} ({c['settlement_method'] or '-'})"))
            self.sc_tbl.setItem(row, 3, _item(f"{'+' if c['delta_gross'] > 0 else ''}{fmt(c['delta_gross'])}", True))
            self.sc_tbl.setItem(row, 4, _item(c["reason"]))
            self.sc_tbl.setItem(row, 5, _item(c["actor"] or "-"))

    def _print_selected_corr(self):
        cid = _row_id(self.sc_tbl)
        if not cid:
            return
        corr = self.db.get_correction(cid)
        if corr:
            from rtvpos.invoice import save_correction_dialog
            save_correction_dialog(self.db, corr["sale_id"], reason=corr["reason"], parent=self.module_wins["sales"], correction_id=cid)

    def _customer_ctx_menu(self, pos):
        if not self.c_tbl.itemAt(pos):
            return
        menu = QMenu(self.c_tbl)
        menu.addAction("Edytuj klienta", self._edit_customer)
        cid = _row_id(self.c_tbl)
        if cid:
            cu = self.db.c.execute("SELECT card, phone FROM customers WHERE id=?", (cid,)).fetchone()
            if cu and cu["card"]:
                menu.addAction(f"Kopiuj kartę ({cu['card']})", lambda: QApplication.clipboard().setText(cu["card"]))
            if cu and cu["phone"]:
                menu.addAction(f"Kopiuj telefon ({cu['phone']})", lambda: QApplication.clipboard().setText(cu["phone"]))
        menu.addSeparator()
        menu.addAction("Usuń klienta", self._del_customer)
        menu.exec(self.c_tbl.viewport().mapToGlobal(pos))

    def _open_sale_preview(self, sid: int | None = None):
        target_id = sid if sid is not None else _row_id(self.s_tbl)
        if not target_id:
            return
        parent = self.module_wins["sales"] if self.module_wins["sales"].isVisible() else self
        dlg = SalePreviewDialog(
            parent,
            self.db,
            target_id,
            self.role,
            on_receipt=lambda s_id: self._open_win_modal(ReceiptEmulatorDialog(parent, self.db, s_id)),
            on_invoice=lambda s_id: self._open_win_modal(InvoiceWizardDialog(parent, self.db, s_id), on_accept=lambda: (self.load_sales(), self.load_audit())),
            on_return=lambda s_id: self._require_manager(parent) and self._open_win_modal(ReturnDialog(parent, self.db, s_id, self.role), on_accept=lambda: (self.load_sales(), self.load_products(), self._refresh_home())),
            on_claim=lambda s_id: self._open_claim_dialog(parent, sale_id=s_id),
        )
        self._open_win_modal(dlg)

    def _open_claim_dialog(self, parent, sale_id: int | None = None):
        dlg = ClaimDialog(parent, self.db, self.role, sale_id=sale_id)
        self._active_claim_dlg = dlg

        def _ok():
            self.load_claims()
            self.load_products()
            self._refresh_home()

        def _done():
            if self._active_claim_dlg is dlg:
                self._active_claim_dlg = None

        self._open_win_modal(dlg, on_accept=_ok, on_finish=_done)

    def _sales_ctx_menu(self, pos):
        if not self.s_tbl.itemAt(pos):
            return
        menu = QMenu(self.s_tbl)
        menu.addAction("Podgląd zakupów", self._open_sale_preview)
        menu.addAction("Podgląd paragonu", self._open_receipt)
        menu.addAction("Faktura VAT", self._export_invoice)
        menu.addAction("Korekta FV", self._export_correction)
        menu.addAction("Zwrot pozycji", self._return_sale)
        menu.addAction("Reklamacja", self._claim_from_sale)
        sid = _row_id(self.s_tbl)
        if sid:
            sr = self.db.get_sale(sid)
            dno = (sr["doc_number"] if sr and "doc_number" in sr.keys() and sr["doc_number"] else f"#{sid}")
            menu.addSeparator()
            menu.addAction(f"Kopiuj numer ({dno})", lambda: QApplication.clipboard().setText(dno))
        menu.exec(self.s_tbl.viewport().mapToGlobal(pos))

    def _open_receipt(self):
        sid = _row_id(self.s_tbl)
        if sid:
            self._open_win_modal(ReceiptEmulatorDialog(self.module_wins["sales"], self.db, sid))

    def _export_invoice(self):
        sid = _row_id(self.s_tbl)
        if sid:
            dlg = InvoiceWizardDialog(self.module_wins["sales"], self.db, sid)
            self._open_win_modal(dlg, on_accept=lambda: (self.load_sales(), self.load_audit()))

    def _export_correction(self):
        sw = self.module_wins["sales"]
        sid = _row_id(self.s_tbl)
        if not sid or not self._require_manager(sw):
            return
        dlg = CorrectionWizardDialog(sw, self.db, sid, self.role)
        self._open_win_modal(dlg, on_accept=lambda: (self.load_sales(), self.load_products(), self.load_customers(), self.load_audit(), self._refresh_home()))

    def _return_sale(self):
        sw = self.module_wins["sales"]
        sid = _row_id(self.s_tbl)
        if not sid or not self._require_manager(sw):
            return
        dlg = ReturnDialog(sw, self.db, sid, self.role)
        self._open_win_modal(dlg, on_accept=lambda: (self.load_sales(), self.load_products(), self.load_customers(), self.load_audit(), self._refresh_home()))

    def _print_return_protocol(self):
        sid = _row_id(self.s_tbl)
        if sid:
            try:
                save_return_protocol_dialog(self.db, sid, parent=self.module_wins["sales"])
            except Exception as e:
                QMessageBox.warning(self.module_wins["sales"], "Protokół zwrotu", str(e))

    def _claim_from_sale(self):
        sid = _row_id(self.s_tbl)
        if sid:
            self._open_claim_dialog(self.module_wins["sales"], sale_id=sid)

    def _export_csv(self):
        path, _ = QFileDialog.getSaveFileName(self.module_wins["sales"], "Eksport CSV", "raport_sprzedazy.csv", "CSV (*.csv)")
        if not path:
            return
        rows = self.db.sales_list(limit=10000)
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["Dokument", "Data", "Klient", "Metoda", "Suma", "Rabaty", "Pkt+", "Pkt-"])
            for r in rows:
                doc_no = r["doc_number"] if "doc_number" in r.keys() and r["doc_number"] else str(r["id"])
                w.writerow([doc_no, r["ts"], r["customer_name"] or "", r["method"], fmt(r["total"]), fmt(r["savings"]), r["points_earned"], r["points_used"]])
        QMessageBox.information(self.module_wins["sales"], "Gotowe", f"Wyeksportowano {len(rows)} wierszy.")

    # ---------- PAGE: AUDYT
    def _build_audit_page(self):
        lay = self.module_wins["audit"].body_layout
        t = QLabel("Dziennik zdarzeń (audyt)")
        t.setObjectName("sectionTitle")
        lay.addWidget(t)
        self.a_tbl = QTableWidget()
        _setup_table(self.a_tbl, ["#", "Data", "Rola", "Akcja", "Szczegóły"], stretch_col=4)
        lay.addWidget(self.a_tbl, 1)

    def load_audit(self):
        self.a_tbl.setSortingEnabled(False)
        self.a_tbl.setRowCount(0)
        for r in self.db.audit_list():
            row = self.a_tbl.rowCount()
            self.a_tbl.insertRow(row)
            self.a_tbl.setItem(row, 0, _item(r["id"], True, user_id=r["id"]))
            self.a_tbl.setItem(row, 1, _item(r["ts"].replace("T", " ")))
            self.a_tbl.setItem(row, 2, _item(r["actor"]))
            self.a_tbl.setItem(row, 3, _item(r["action"]))
            self.a_tbl.setItem(row, 4, _item(r["details"]))
        self.a_tbl.setSortingEnabled(True)

    # ---------- PAGE: USTAWIENIA
    def _build_settings_page(self):
        lay = self.module_wins["settings"].body_layout
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        wrap = QWidget()
        outer = QVBoxLayout(wrap)
        outer.setContentsMargins(16, 14, 16, 16)
        outer.setSpacing(14)

        self._staff_settings_note = QLabel(
            "Tryb sprzedawcy: możesz zmieniać własny motyw, ustawienia druku i podgląd skanera. "
            "Dane firmy, pracownicy i kopie bazy są dostępne dla menadżera."
        )
        self._staff_settings_note.setObjectName("muted")
        self._staff_settings_note.setWordWrap(True)
        self._staff_settings_note.setStyleSheet("font-size:12px;font-weight:600;")
        outer.addWidget(self._staff_settings_note)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)

        def _card(title: str, desc: str = ""):
            f = QFrame()
            f.setObjectName("card")
            fl = QVBoxLayout(f)
            fl.setContentsMargins(18, 16, 18, 16)
            fl.setSpacing(10)
            hl = QLabel(title)
            hl.setObjectName("sectionTitle")
            fl.addWidget(hl)
            if desc:
                dl = QLabel(desc)
                dl.setObjectName("muted")
                dl.setWordWrap(True)
                dl.setStyleSheet("font-size:11px;")
                fl.addWidget(dl)
            return f, fl

        # --- Karta 1: Wygląd i drukowanie ---
        th_f, th = _card("Wygląd i drukowanie", "Motyw interfejsu, statystyki na ekranie głównym oraz automatyczny wydruk PDF.")
        tr = QHBoxLayout()
        tr.addWidget(QLabel("Motyw aplikacji:"))
        tr.addStretch()
        init_t = "Ciemny" if self.db.get_setting("theme", "dark") == "dark" else "Jasny"
        seg_row, _, self._theme_seg_btns, _ = _seg_group(["Ciemny", "Jasny"], init_t, self._toggle_theme)
        tr.addLayout(seg_row)
        th.addLayout(tr)
        self.auto_print_cb = QCheckBox("Automatycznie otwieraj dokumenty do druku / zapisu jako PDF")
        self.auto_print_cb.setChecked(self.db.get_setting("auto_print_docs", "1") == "1")
        self.auto_print_cb.stateChanged.connect(lambda: self.db.set_setting("auto_print_docs", "1" if self.auto_print_cb.isChecked() else "0"))
        th.addWidget(self.auto_print_cb)
        self.auto_receipt_cb = QCheckBox("Automatycznie pokazuj emulator drukarki paragonów po sprzedaży")
        self.auto_receipt_cb.setChecked(self.db.get_setting("auto_show_receipt", "1") == "1")
        self.auto_receipt_cb.stateChanged.connect(lambda: self.db.set_setting("auto_show_receipt", "1" if self.auto_receipt_cb.isChecked() else "0"))
        th.addWidget(self.auto_receipt_cb)
        self.home_kpi_cb = QCheckBox("Pokaż statystyki (KPI) na ekranie głównym")
        self.home_kpi_cb.setChecked(self.db.get_setting("show_home_kpi", "0") == "1")
        self.home_kpi_cb.stateChanged.connect(lambda: self._toggle_home_kpi(self.home_kpi_cb.isChecked()))
        th.addWidget(self.home_kpi_cb)
        th.addStretch()
        grid.addWidget(th_f, 0, 0)

        # --- Karta 2: Dane sprzedawcy ---
        sf_f, sf = _card("Dane sprzedawcy (faktury VAT)", "Dane drukowane na fakturach VAT, korektach i protokołach.")
        ff = QFormLayout()
        ff.setSpacing(8)
        self.s_name = QLineEdit(self.db.get_setting("seller_name"))
        self.s_name.setPlaceholderText("Nazwa sklepu / firmy")
        self.s_nip = QLineEdit(self.db.get_setting("seller_nip"))
        self.s_nip.setPlaceholderText("np. 123-456-78-90")
        self.s_addr = QLineEdit(self.db.get_setting("seller_address"))
        self.s_addr.setPlaceholderText("Ulica, kod pocztowy, miasto")
        ff.addRow("Nazwa firmy:", self.s_name)
        ff.addRow("NIP:", self.s_nip)
        ff.addRow("Adres:", self.s_addr)
        sf.addLayout(ff)
        s_row = QHBoxLayout()
        self.seller_status_lbl = QLabel("")
        self.seller_status_lbl.setObjectName("success")
        self.seller_status_lbl.setStyleSheet("font-size:11px;font-weight:600;")
        s_row.addWidget(self.seller_status_lbl, 1)
        sb = QPushButton("Zapisz dane firmy")
        sb.setObjectName("success")
        sb.clicked.connect(self._save_seller)
        s_row.addWidget(sb)
        sf.addLayout(s_row)
        grid.addWidget(sf_f, 0, 1)

        # --- Karta 3: Pracownicy i role (pełna szerokość) ---
        em_f, em = _card(
            "Pracownicy i role",
            "Każdy pracownik loguje się własnym krótkim loginem oraz kodem PIN (zarządzanie PIN-ami odbywa się bezpośrednio w koncie pracownika).",
        )
        em_bar = QHBoxLayout()
        e_add = QPushButton("+ Dodaj pracownika")
        e_add.setObjectName("success")
        e_add.clicked.connect(self._add_employee)
        e_ed = QPushButton("Edytuj / zmień PIN")
        e_ed.setObjectName("primary")
        e_ed.clicked.connect(self._edit_employee)
        e_dl = QPushButton("Usuń")
        e_dl.setObjectName("danger")
        e_dl.clicked.connect(self._del_employee)
        em_bar.addWidget(e_add)
        em_bar.addWidget(e_ed)
        em_bar.addWidget(e_dl)
        em_bar.addStretch()
        em.addLayout(em_bar)
        self.emp_tbl = QTableWidget()
        _setup_table(self.emp_tbl, ["Login", "Imię i nazwisko", "Rola", "Status"], stretch_col=1, sortable=False)
        self.emp_tbl.setMinimumHeight(160)
        self.emp_tbl.doubleClicked.connect(self._edit_employee)
        em.addWidget(self.emp_tbl)
        self.load_employees()
        grid.addWidget(em_f, 1, 0, 1, 2)

        # --- Karta 4: Skaner i Terminal ---
        kp_f, kp = _card("Mobilny skaner i terminal (HTTPS / PWA)", "Połącz telefon w tej samej sieci Wi-Fi ze skanerem kodów lub emulatorem terminala.")
        kp_url = self.keypad_url or f"https://{local_ip()}:8765"
        term_url = self.terminal_url or f"{kp_url}/terminal"
        ur = QHBoxLayout()
        ur.addWidget(QLabel(f"Skaner: {kp_url}"), 1)
        cu_b = QPushButton("Kopiuj")
        cu_b.clicked.connect(lambda: QApplication.clipboard().setText(kp_url))
        ur.addWidget(cu_b)
        kp.addLayout(ur)
        tmr = QHBoxLayout()
        tmr.addWidget(QLabel(f"Terminal: {term_url}"), 1)
        ot_b = QPushButton("Otwórz")
        ot_b.setObjectName("primary")
        ot_b.clicked.connect(lambda: webbrowser.open(term_url))
        tmr.addWidget(ot_b)
        kp.addLayout(tmr)
        ca_l = QLabel(f"Certyfikat CA (PWA bez paska w Brave): {kp_url}/ca.crt")
        ca_l.setObjectName("muted")
        ca_l.setWordWrap(True)
        ca_l.setStyleSheet("font-size:11px;")
        kp.addWidget(ca_l)
        ca_btns = QHBoxLayout()
        ca_exp_b = QPushButton("Zapisz certyfikat CA…")
        ca_exp_b.clicked.connect(self._export_ca_cert)
        ca_reg_b = QPushButton("Odśwież certyfikat / IP")
        ca_reg_b.clicked.connect(self._restart_scanner_server)
        ca_btns.addWidget(ca_exp_b)
        ca_btns.addWidget(ca_reg_b)
        kp.addLayout(ca_btns)
        pr = QHBoxLayout()
        self.scan_pin_lbl = QLabel(f"Kod parowania: {self.db.get_setting('scanner_pin', '')}")
        self.scan_pin_lbl.setObjectName("success")
        self.scan_pin_lbl.setStyleSheet("font-size:14px;font-weight:800;")
        pr.addWidget(self.scan_pin_lbl, 1)
        cp_b = QPushButton("Kopiuj")
        cp_b.clicked.connect(lambda: QApplication.clipboard().setText(self.db.get_setting("scanner_pin", "")))
        rg_b = QPushButton("Nowy kod")
        rg_b.clicked.connect(self._regen_pin)
        pr.addWidget(cp_b)
        pr.addWidget(rg_b)
        kp.addLayout(pr)

        to_row = QHBoxLayout()
        to_row.addWidget(QLabel("Auto-wyłączenie kamery po (s):"))
        self.cam_to_sp = QSpinBox()
        self.cam_to_sp.setRange(0, 600)
        self.cam_to_sp.setSpecialValueText("Nigdy (0)")
        self.cam_to_sp.setValue(int(self.db.get_setting("scanner_cam_timeout_sec", "30") or 30))
        self.cam_to_sp.setFixedWidth(100)
        self.cam_to_sp.valueChanged.connect(lambda v: self.db.set_setting("scanner_cam_timeout_sec", str(int(v))))
        to_row.addWidget(self.cam_to_sp)
        to_row.addStretch()
        kp.addLayout(to_row)

        qr_row = QHBoxLayout()
        self.scan_qr_lbl = QLabel()
        self.scan_qr_lbl.setFixedSize(148, 148)
        self.scan_qr_lbl.setAlignment(Qt.AlignCenter)
        self.scan_qr_lbl.setStyleSheet("background:#ffffff; border:1px solid #cbd5e1; border-radius:8px; padding:4px;")
        qr_row.addWidget(self.scan_qr_lbl)
        qr_hint = QLabel("Zeskanuj aparatem telefonu,\naby otworzyć skaner i\nautomatycznie go sparować\nz aktualnym kodem.")
        qr_hint.setObjectName("muted")
        qr_hint.setWordWrap(True)
        qr_hint.setStyleSheet("font-size:11px;")
        qr_row.addWidget(qr_hint, 1)
        kp.addLayout(qr_row)
        self._refresh_scanner_qr()

        kp.addStretch()
        grid.addWidget(kp_f, 2, 0)

        # --- Karta 5: Baza danych i kopie zapasowe ---
        bk_f, bk = _card(
            "Baza danych i kopie zapasowe",
            "Obsługuje kopie AmperePOS oraz starsze bazy RTV-POS (rtvpos.db) z automatyczną migracją.",
        )
        self.db_path_lbl = QLabel(f"Wersja: v{APP_VERSION}\nAktywny plik: {self.db.path if self.db.path else '(w pamięci)'}")
        self.db_path_lbl.setObjectName("muted")
        self.db_path_lbl.setWordWrap(True)
        self.db_path_lbl.setStyleSheet("font-size:11px;")
        bk.addWidget(self.db_path_lbl)
        br1 = QHBoxLayout()
        b1 = QPushButton("Backup bazy…")
        b1.setObjectName("primary")
        b1.clicked.connect(self._backup_db)
        b_res = QPushButton("Przywróć z pliku…")
        b_res.setObjectName("success")
        b_res.clicked.connect(self._restore_db)
        b_dir = QPushButton("Otwórz folder danych")
        b_dir.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(user_data_dir()))))
        br1.addWidget(b1)
        br1.addWidget(b_res)
        br1.addWidget(b_dir)
        br1.addStretch()
        bk.addLayout(br1)
        br2 = QHBoxLayout()
        b2 = QPushButton("Wyczyść bazę")
        b2.clicked.connect(lambda: self._reset_db(False))
        b3 = QPushButton("Reset do demo")
        b3.setObjectName("danger")
        b3.clicked.connect(lambda: self._reset_db(True))
        b_wiz = QPushButton("Kreator konfiguracji…")
        b_wiz.clicked.connect(self._rerun_setup_wizard)
        b_pc = QPushButton("Wyczyść cache wydruku")
        b_pc.clicked.connect(self._clear_print_cache)
        br2.addWidget(b2)
        br2.addWidget(b3)
        br2.addWidget(b_wiz)
        br2.addWidget(b_pc)
        br2.addStretch()
        bk.addLayout(br2)
        bk.addStretch()
        grid.addWidget(bk_f, 2, 1)

        self._admin_cards = [sf_f, em_f, bk_f]
        self._update_settings_access()

        outer.addLayout(grid)
        outer.addStretch()
        scroll.setWidget(wrap)
        lay.addWidget(scroll, 1)

    def _update_settings_access(self):
        is_mgr = self.role == "menadzer"
        if hasattr(self, "_staff_settings_note"):
            self._staff_settings_note.setVisible(not is_mgr)
        for card in getattr(self, "_admin_cards", []):
            card.setVisible(is_mgr)

    def _sync_theme_for_current_user(self):
        emp_theme = ""
        if self.current_employee:
            emp_theme = str(self.current_employee.get("theme") or "").strip().lower()
        mode = emp_theme if emp_theme in ("dark", "light") else self.db.get_setting("theme", "dark")
        self._apply_theme(mode)
        if hasattr(self, "_theme_seg_btns") and len(self._theme_seg_btns) == 2:
            self._theme_seg_btns[0].setChecked(mode == "dark")
            self._theme_seg_btns[1].setChecked(mode == "light")
        self._update_role_ui()
        self.load_orders()

    def _toggle_theme(self, val: str):
        mode = "dark" if val == "Ciemny" else "light"
        if self.current_employee:
            self.db.set_employee_theme(self.current_employee["id"], mode)
            self.current_employee["theme"] = mode
        else:
            self.db.set_setting("theme", mode)
        self._apply_theme(mode)
        self._update_role_ui()
        self.load_orders()

    def _toggle_home_kpi(self, show: bool):
        self.db.set_setting("show_home_kpi", "1" if show else "0")
        self.kpi_container.setVisible(show)
        if show:
            self._refresh_home()

    def _save_seller(self):
        self.db.set_setting("seller_name", self.s_name.text().strip())
        self.db.set_setting("seller_nip", self.s_nip.text().strip())
        self.db.set_setting("seller_address", self.s_addr.text().strip())
        self.seller_status_lbl.setText("Zapisano dane sprzedawcy.")

    def _refresh_scanner_qr(self):
        if not hasattr(self, "scan_qr_lbl"):
            return
        try:
            import io
            import qrcode
            kp_url = self.keypad_url or f"https://{local_ip()}:8765"
            pin = self.db.get_setting("scanner_pin", "")
            full_url = f"{kp_url}/?pin={pin}" if pin else kp_url
            img = qrcode.make(full_url).resize((136, 136))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue(), "PNG")
            self.scan_qr_lbl.setPixmap(px)
        except Exception:
            self.scan_qr_lbl.setText("QR\nniedostępny")

    def _regen_pin(self):
        np = f"{random.randint(100000, 999999)}"
        self.db.set_setting("scanner_pin", np)
        self.scan_pin_lbl.setText(f"Kod parowania: {np}")
        self._refresh_scanner_qr()

    def _export_ca_cert(self):
        sw = self.module_wins["settings"]
        src = public_ca_path()
        if not src.exists():
            QMessageBox.warning(sw, "Certyfikat CA", "Publiczny certyfikat CA nie został jeszcze wygenerowany.")
            return
        dst, _ = QFileDialog.getSaveFileName(sw, "Zapisz publiczny certyfikat CA", "amperepos-ca.crt", "Certyfikat (*.crt *.pem)")
        if not dst:
            return
        shutil.copy2(src, dst)
        QMessageBox.information(sw, "Certyfikat CA", f"Zapisano publiczny certyfikat CA (bez klucza prywatnego):\n{dst}")

    def _restart_scanner_server(self):
        sw = self.module_wins["settings"]
        try:
            if self._keypad_srv:
                self._keypad_srv.shutdown()
                self._keypad_srv.server_close()
        except Exception:
            pass
        self._keypad_srv, self.keypad_url = start_keypad_server(
            lambda ev: self._bridge.received.emit(ev),
            on_lookup=self._lookup_product_threadsafe,
            get_pin=self._get_scanner_pin_threadsafe,
            terminal=self.terminal,
            get_cart_state=self._get_cart_state_threadsafe,
            force_regen_cert=True,
        )
        self.terminal_url = f"{self.keypad_url}/terminal" if self.keypad_url else ""
        self._refresh_scanner_qr()
        if hasattr(self, "sale_msg") and self.keypad_url:
            self.sale_msg.setText(f"Skaner: {self.keypad_url}  |  Terminal: {self.terminal_url}")
        QMessageBox.information(
            sw, "Skaner HTTPS",
            f"Odświeżono certyfikat serwera dla bieżącego IP.\nAdres skanera: {self.keypad_url or 'niedostępny'}",
        )

    def load_employees(self):
        if not hasattr(self, "emp_tbl"):
            return
        self.emp_tbl.setRowCount(0)
        for r in self.db.employees_list(include_inactive=True):
            row = self.emp_tbl.rowCount()
            self.emp_tbl.insertRow(row)
            self.emp_tbl.setItem(row, 0, _item(r["login"], False, user_id=r["id"]))
            self.emp_tbl.setItem(row, 1, _item(r["name"]))
            self.emp_tbl.setItem(row, 2, _item("Menadżer" if r["role"] == "menadzer" else "Sprzedawca"))
            self.emp_tbl.setItem(row, 3, _item("Aktywny" if r["active"] else "Wyłączony"))

    def _add_employee(self):
        sw = self.module_wins["settings"]
        if not self._require_manager(sw):
            return
        dlg = EmployeeFormDialog(sw, self.db)

        def _ok():
            self.load_employees()
            self.db.log_audit("PRACOWNIK", "Dodano nowego pracownika", actor=self.role)

        self._open_win_modal(dlg, on_accept=_ok)

    def _edit_employee(self):
        sw = self.module_wins["settings"]
        eid = _row_id(self.emp_tbl)
        if not eid or not self._require_manager(sw):
            return
        dlg = EmployeeFormDialog(sw, self.db, emp_id=eid)

        def _ok():
            self.load_employees()
            if self.current_employee and self.current_employee["id"] == eid:
                fresh = self.db.get_employee(eid)
                if fresh:
                    self.current_employee = dict(fresh)
                    self.role = fresh["role"]
                    self._update_role_ui()

        self._open_win_modal(dlg, on_accept=_ok)

    def _del_employee(self):
        sw = self.module_wins["settings"]
        eid = _row_id(self.emp_tbl)
        if not eid or not self._require_manager(sw):
            return
        if QMessageBox.question(sw, "Usuń pracownika", "Na pewno usunąć wybrane konto pracownika?") != QMessageBox.Yes:
            return
        try:
            self.db.delete_employee(eid)
            self.load_employees()
        except Exception as e:
            QMessageBox.warning(sw, "Błąd", str(e))

    def _reload_all_views(self):
        self.load_products()
        self.load_customers()
        self.load_orders()
        self.load_claims()
        self.load_promos()
        self.load_sales()
        self.load_audit()
        self.load_employees()
        self.s_name.setText(self.db.get_setting("seller_name"))
        self.s_nip.setText(self.db.get_setting("seller_nip"))
        self.s_addr.setText(self.db.get_setting("seller_address"))
        self.scan_pin_lbl.setText(f"Kod parowania: {self.db.get_setting('scanner_pin', '')}")
        self._refresh_scanner_qr()
        self.auto_print_cb.setChecked(self.db.get_setting("auto_print_docs", "1") == "1")
        show_kpi = self.db.get_setting("show_home_kpi", "0") == "1"
        self.home_kpi_cb.setChecked(show_kpi)
        self.kpi_container.setVisible(show_kpi)
        mode = self.db.get_setting("theme", "dark")
        self._apply_theme(mode)
        self._update_role_ui()
        self._refresh_home()

    def _backup_db(self):
        if not self.db.path:
            return
        dst, _ = QFileDialog.getSaveFileName(self.module_wins["settings"], "Backup bazy", f"amperepos_backup_{datetime.now().strftime('%Y%m%d_%H%M')}.db", "SQLite (*.db)")
        if dst:
            self.db.c.commit()
            shutil.copy2(self.db.path, dst)
            QMessageBox.information(self.module_wins["settings"], "Gotowe", f"Kopia zapisana:\n{dst}")

    def _restore_db(self):
        sw = self.module_wins["settings"]
        if not self.db.path:
            QMessageBox.warning(sw, "Przywracanie", "Baza działa w pamięci - nie można przywrócić z pliku.")
            return
        if not self._require_manager(sw):
            return
        src, _ = QFileDialog.getOpenFileName(
            sw,
            "Wybierz plik bazy danych (AmperePOS / starszy RTV-POS)",
            "",
            "Baza SQLite (*.db *.sqlite *.sqlite3);;Wszystkie pliki (*.*)",
        )
        if not src:
            return
        ans = QMessageBox.question(
            sw,
            "Przywrócić bazę?",
            f"Zastąpić obecną bazę plikiem:\n{src}\n\n"
            "Przed podmianą zostanie utworzona automatyczna kopia zapasowa (.bak_...),\n"
            "a starsze schematy RTV-POS zostaną automatycznie zaktualizowane.",
        )
        if ans != QMessageBox.Yes:
            return
        try:
            info = self.db.restore_from_file(src, actor=self.role)
            self._reload_all_views()
            bak_txt = f"\nKopia bezpieczeństwa:\n{info['backup']}" if info.get("backup") else ""
            QMessageBox.information(
                sw,
                "Przywrócono bazę",
                f"Baza została przywrócona i zmigrowana.\n\n"
                f"Produkty: {info['products']}\n"
                f"Klienci: {info['customers']}\n"
                f"Sprzedaże: {info['sales']}\n"
                f"Zamówienia: {info['orders']}{bak_txt}",
            )
        except Exception as e:
            QMessageBox.critical(sw, "Błąd przywracania", str(e))

    def _clear_print_cache(self):
        sw = self.module_wins["settings"]
        cnt, freed = clear_print_cache()
        kb = freed / 1024.0
        QMessageBox.information(
            sw,
            "Cache wydruku",
            f"Usunięto plików: {cnt}\nZwolnione miejsce: {kb:.1f} KB",
        )

    def _rerun_setup_wizard(self):
        sw = self.module_wins["settings"]
        if not self._require_manager(sw):
            return
        wiz = FirstRunWizard(sw, self.db)
        if wiz.exec():
            self._apply_theme(wiz.chosen_theme)
            self._reload_all_views()
            QMessageBox.information(sw, "Kreator", "Zapisano ustawienia z kreatora konfiguracji.")

    def _reset_db(self, demo: bool):
        if QMessageBox.question(self.module_wins["settings"], "Reset", "Na pewno zresetować bazę danych?") != QMessageBox.Yes:
            return
        self.db.clear_data(seed_demo=demo)
        self._reload_all_views()
        QMessageBox.information(self.module_wins["settings"], "Gotowe", "Baza została zresetowana.")


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("AmperePOS")
    app.setDesktopFileName("amperepos")
    app.setWindowIcon(module_icon("home"))
    db = DB()
    if db.is_first_run():
        wiz = FirstRunWizard(None, db)
        if wiz.exec() != FirstRunWizard.Accepted:
            return
    win = AmperePOSApp(db)
    win.show()
    sys.exit(app.exec())
