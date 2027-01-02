"""Wszystkie okna dialogowe PySide6 dla AmperePOS (czyste, z Esc i właściwym parentem)."""
from __future__ import annotations
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
    QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)
from rtvpos.corrections import CorrectionLineInput, compute_correction
from rtvpos.db import DB
from rtvpos.invoice import save_correction_dialog, save_invoice_dialog
from rtvpos.pricing import POINT_VALUE, Discount, fmt, parse_discount, parse_money
from rtvpos.protocols import save_claim_protocol_dialog
from rtvpos.receipt import barcode_pixmap_bytes, build_receipt_text, open_receipt_for_print
from rtvpos.terminal import TerminalState
from .icons import module_icon


def _seg_group(labels: list[str], initial: str, on_change=None):
    row = QHBoxLayout()
    row.setSpacing(6)
    grp = QButtonGroup()
    grp.setExclusive(True)
    btns: list[QPushButton] = []
    for idx, lbl in enumerate(labels):
        b = QPushButton(lbl)
        b.setObjectName("seg")
        b.setCheckable(True)
        b.setChecked(lbl == initial)
        grp.addButton(b, idx)
        row.addWidget(b)
        btns.append(b)
    if btns:
        grp.setParent(btns[0])
    if on_change:
        grp.idClicked.connect(lambda i: on_change(labels[i]))
    return row, grp, btns, (lambda: labels[grp.checkedId()] if grp.checkedId() >= 0 else labels[0])


class LoginDialog(QDialog):
    def __init__(self, parent, db: DB, title: str = "Autoryzacja menadżera", require_role: str | None = "menadzer"):
        super().__init__(parent)
        self.db = db
        self.require_role = require_role
        self.role: str | None = None
        self.employee: dict | None = None
        self.setWindowTitle(title)
        self.setWindowIcon(module_icon("home"))
        self.setFixedWidth(420)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 18, 18, 18)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 22, 24, 22)
        cl.setSpacing(10)

        t = QLabel(title)
        t.setObjectName("sectionTitle")
        t.setAlignment(Qt.AlignCenter)
        cl.addWidget(t)
        sub = QLabel(
            "Wybierz konto menadżera lub wpisz jego kod PIN:"
            if require_role == "menadzer"
            else "Wybierz pracownika i wpisz kod PIN:"
        )
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignCenter)
        sub.setWordWrap(True)
        cl.addWidget(sub)

        self.emp_cb = QComboBox()
        self._emp_logins: list[str] = [""]
        self.emp_cb.addItem("Automatycznie (po PIN-ie)")
        for e in db.employees_list(include_inactive=False):
            if require_role and e["role"] != require_role:
                continue
            self._emp_logins.append(e["login"])
            r_lbl = "Menadżer" if e["role"] == "menadzer" else "Sprzedawca"
            self.emp_cb.addItem(f"{e['name']} ({e['login']}) • {r_lbl}")
        cl.addWidget(self.emp_cb)

        self.pin_edit = QLineEdit()
        self.pin_edit.setEchoMode(QLineEdit.Password)
        self.pin_edit.setPlaceholderText("Kod PIN")
        self.pin_edit.setAlignment(Qt.AlignCenter)
        self.pin_edit.setStyleSheet("font-size:18px;padding:10px;")
        self.pin_edit.returnPressed.connect(self._check)
        cl.addWidget(self.pin_edit)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setAlignment(Qt.AlignCenter)
        self.err_lbl.setWordWrap(True)
        cl.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        ok_btn = QPushButton("Zatwierdź")
        ok_btn.setObjectName("accentBtn")
        ok_btn.setMinimumHeight(40)
        ok_btn.setDefault(True)
        ok_btn.clicked.connect(self._check)
        ca_btn = QPushButton("Anuluj (Esc)")
        ca_btn.setMinimumHeight(40)
        ca_btn.clicked.connect(self.reject)
        btns.addWidget(ok_btn, 1)
        btns.addWidget(ca_btn)
        cl.addLayout(btns)
        lay.addWidget(card)
        self.pin_edit.setFocus()

    def _check(self):
        pin = self.pin_edit.text().strip()
        if not pin:
            self.err_lbl.setText("Wpisz kod PIN.")
            return
        idx = self.emp_cb.currentIndex()
        selected_login = self._emp_logins[idx] if 0 <= idx < len(self._emp_logins) else ""
        emp = self.db.auth_employee(selected_login, pin) if selected_login else self.db.auth_by_pin(pin)
        if not emp:
            self.pin_edit.clear()
            self.err_lbl.setText("Nieprawidłowy kod PIN.")
            self.pin_edit.setFocus()
            return
        if self.require_role and emp["role"] != self.require_role:
            self.pin_edit.clear()
            self.err_lbl.setText(f"Konto „{emp['name']}” nie ma uprawnień menadżera.")
            self.pin_edit.setFocus()
            return
        self.role = emp["role"]
        self.employee = dict(emp)
        self.accept()


class EmployeeFormDialog(QDialog):
    def __init__(self, parent, db: DB, emp_id: int | None = None):
        super().__init__(parent)
        self.db = db
        self.emp_id = emp_id
        self.existing = db.get_employee(emp_id) if emp_id is not None else None
        title = f"Edytuj pracownika: {self.existing['name']}" if self.existing else "Nowy pracownik"
        self.setWindowTitle(title)
        self.setWindowIcon(module_icon("customers"))
        self.setFixedWidth(440)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(10)

        tl = QLabel(title)
        tl.setObjectName("sectionTitle")
        tl.setAlignment(Qt.AlignCenter)
        cl.addWidget(tl)

        fl = QFormLayout()
        fl.setSpacing(8)
        self.name_ed = QLineEdit(self.existing["name"] if self.existing else "")
        self.name_ed.setPlaceholderText("np. Jan Kowalski")
        self.login_ed = QLineEdit(self.existing["login"] if self.existing else "")
        self.login_ed.setPlaceholderText("Krótki login, np. JKOW, KASA2")
        self.pin_ed = QLineEdit()
        self.pin_ed.setEchoMode(QLineEdit.Password)
        self.pin_ed.setPlaceholderText("Zostaw puste, aby nie zmieniać" if self.existing else "4-8 cyfr")
        fl.addRow("Imię i nazwisko *:", self.name_ed)
        fl.addRow("Login / krótki kod *:", self.login_ed)
        fl.addRow("PIN *:" if not self.existing else "Nowy PIN:", self.pin_ed)
        cl.addLayout(fl)

        cl.addWidget(QLabel("Rola *:"))
        init_role = "Menadżer" if (self.existing and self.existing["role"] == "menadzer") else "Sprzedawca"
        r_row, _, _, self._get_role = _seg_group(["Sprzedawca", "Menadżer"], init_role)
        cl.addLayout(r_row)

        self.active_cb = QCheckBox("Konto aktywne (może się logować)")
        self.active_cb.setChecked(bool(self.existing["active"]) if self.existing else True)
        cl.addWidget(self.active_cb)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setWordWrap(True)
        cl.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        ok_b = QPushButton("Zapisz")
        ok_b.setObjectName("success")
        ok_b.setDefault(True)
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)
        self.name_ed.setFocus()

    def _save(self):
        role = "menadzer" if self._get_role() == "Menadżer" else "sprzedawca"
        try:
            if self.existing:
                self.db.update_employee(
                    self.emp_id,
                    self.name_ed.text(),
                    self.login_ed.text(),
                    role,
                    pin=self.pin_ed.text(),
                    active=1 if self.active_cb.isChecked() else 0,
                )
            else:
                self.db.add_employee(
                    self.name_ed.text(),
                    self.login_ed.text(),
                    self.pin_ed.text(),
                    role,
                )
            self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))


class DiscountDialog(QDialog):
    def __init__(self, parent, title: str, current: Discount | None = None):
        super().__init__(parent)
        self.result_val = None
        self.setWindowTitle(title)
        self.setWindowIcon(module_icon("sale"))
        self.setFixedWidth(400)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(10)

        tl = QLabel(title)
        tl.setObjectName("sectionTitle")
        tl.setAlignment(Qt.AlignCenter)
        cl.addWidget(tl)
        hint = QLabel("Wartość (tylko liczba; puste = usuń rabat):")
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignCenter)
        cl.addWidget(hint)

        init_val = f"{current.value / 100:g}".replace(".", ",") if current else ""
        self.val_edit = QLineEdit(init_val)
        self.val_edit.setAlignment(Qt.AlignCenter)
        self.val_edit.setStyleSheet("font-size:16px;padding:8px;")
        self.val_edit.returnPressed.connect(self._ok)
        cl.addWidget(self.val_edit)

        init_mode = "Procent (%)" if (not current or current.kind == "pct") else "Kwota (zł)"
        seg_row, self._grp, _, self._get_mode = _seg_group(["Procent (%)", "Kwota (zł)"], init_mode)
        cl.addLayout(seg_row)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        ok_b = QPushButton("Zatwierdź")
        ok_b.setObjectName("success")
        ok_b.clicked.connect(self._ok)
        ca_b = QPushButton("Anuluj")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)
        self.val_edit.setFocus()

    def _ok(self):
        raw = self.val_edit.text().strip().replace("%", "").replace("zł", "").strip()
        if not raw:
            self.result_val = ("clear", None)
            self.accept()
            return
        text = f"{raw}%" if self._get_mode() == "Procent (%)" else raw
        try:
            self.result_val = ("set", parse_discount(text))
            self.accept()
        except ValueError as e:
            self.err_lbl.setText(str(e))


class PointsCalcDialog(QDialog):
    def __init__(self, parent, customer, max_pts: int, current_used: int = 0):
        super().__init__(parent)
        self.customer = customer
        self.max_pts = max(0, max_pts)
        self.max_amt = self.max_pts * POINT_VALUE
        self.points_result: int | None = None
        self._computed = current_used

        self.setWindowTitle("Kalkulator punktów lojalnościowych")
        self.setWindowIcon(module_icon("customers"))
        self.setFixedWidth(440)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(10)

        t = QLabel("Kalkulator punktów")
        t.setObjectName("sectionTitle")
        t.setAlignment(Qt.AlignCenter)
        cl.addWidget(t)
        info = QLabel(
            f"{customer['name']} • Dostępne: {customer['points']} pkt ({fmt(customer['points'] * POINT_VALUE)})\n"
            f"Kurs: 1 pkt = {fmt(POINT_VALUE)} • Max: {self.max_pts} pkt ({fmt(self.max_amt)})"
        )
        info.setObjectName("muted")
        info.setAlignment(Qt.AlignCenter)
        cl.addWidget(info)

        seg_row, self._grp, _, self._get_mode = _seg_group(["Kwota (zł)", "Punkty (pkt)"], "Kwota (zł)", self._on_mode)
        cl.addLayout(seg_row)

        init_txt = f"{(current_used * POINT_VALUE) / 100:.2f}".replace(".", ",") if current_used else ""
        self.val_edit = QLineEdit(init_txt)
        self.val_edit.setAlignment(Qt.AlignCenter)
        self.val_edit.setStyleSheet("font-size:16px;padding:8px;")
        self.val_edit.textChanged.connect(self._recalc)
        self.val_edit.returnPressed.connect(self._apply)
        cl.addWidget(self.val_edit)

        self.calc_lbl = QLabel("")
        self.calc_lbl.setObjectName("success")
        self.calc_lbl.setAlignment(Qt.AlignCenter)
        self.calc_lbl.setStyleSheet("font-weight:700;")
        cl.addWidget(self.calc_lbl)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.err_lbl)

        qrow = QHBoxLayout()
        max_b = QPushButton("MAX")
        max_b.clicked.connect(self._set_max)
        clr_b = QPushButton("Wyczyść (0)")
        clr_b.clicked.connect(lambda: self.val_edit.setText(""))
        qrow.addWidget(max_b)
        qrow.addWidget(clr_b)
        cl.addLayout(qrow)

        btns = QHBoxLayout()
        ok_b = QPushButton("Zastosuj (Enter)")
        ok_b.setObjectName("success")
        ok_b.clicked.connect(self._apply)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)
        self._recalc()
        self.val_edit.setFocus()

    def _on_mode(self, mode: str):
        if self._computed is not None:
            if mode == "Kwota (zł)":
                self.val_edit.setText(f"{(self._computed * POINT_VALUE) / 100:.2f}".replace(".", ",") if self._computed else "")
            else:
                self.val_edit.setText(str(self._computed) if self._computed else "")
        self._recalc()

    def _set_max(self):
        if self._get_mode() == "Kwota (zł)":
            self.val_edit.setText(f"{self.max_amt / 100:.2f}".replace(".", ","))
        else:
            self.val_edit.setText(str(self.max_pts))

    def _recalc(self):
        raw = self.val_edit.text().strip()
        self.err_lbl.setText("")
        if not raw:
            self._computed = 0
            self.calc_lbl.setText("Do użycia: 0 pkt (rabat 0,00 zł)")
            return
        if self._get_mode() == "Kwota (zł)":
            try:
                grosze = parse_money(raw)
            except ValueError:
                self._computed = None
                self.calc_lbl.setText("")
                self.err_lbl.setText("Wpisz poprawną kwotę (np. 15,50)")
                return
            if grosze < 0:
                self._computed = None
                self.err_lbl.setText("Kwota nie może być ujemna")
                return
            pts = min(self.max_pts, round(grosze / POINT_VALUE))
            if grosze > self.max_amt:
                self.err_lbl.setText(f"Max do użycia: {fmt(self.max_amt)} ({self.max_pts} pkt)")
            self._computed = pts
            self.calc_lbl.setText(f"Wymagane: {pts} pkt -> rabat {fmt(pts * POINT_VALUE)} (zostanie {self.customer['points'] - pts} pkt)")
        else:
            try:
                pin = int(raw)
            except ValueError:
                self._computed = None
                self.calc_lbl.setText("")
                self.err_lbl.setText("Wpisz liczbę całkowitą punktów")
                return
            if pin < 0:
                self._computed = None
                self.err_lbl.setText("Liczba punktów nie może być ujemna")
                return
            pts = min(self.max_pts, pin)
            if pin > self.max_pts:
                self.err_lbl.setText(f"Max do użycia: {self.max_pts} pkt ({fmt(self.max_amt)})")
            self._computed = pts
            self.calc_lbl.setText(f"Użyjesz: {pts} pkt -> rabat {fmt(pts * POINT_VALUE)} (zostanie {self.customer['points'] - pts} pkt)")

    def _apply(self):
        if self._computed is None:
            return
        self.points_result = self._computed
        self.accept()


class PayDialog(QDialog):
    def __init__(self, parent, total: int, terminal: TerminalState | None = None, terminal_url: str = ""):
        super().__init__(parent)
        self.total = total
        self.terminal = terminal
        self.terminal_url = terminal_url
        self._term_tx_id = 0
        self.result_val = None

        self.setWindowTitle("Płatność")
        self.setWindowIcon(module_icon("sale"))
        self.setFixedWidth(480)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(300)
        self._poll_timer.timeout.connect(self._poll_terminal)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(10)

        lbl_top = QLabel("DO ZAPŁATY")
        lbl_top.setObjectName("muted")
        lbl_top.setAlignment(Qt.AlignCenter)
        cl.addWidget(lbl_top)
        amt_lbl = QLabel(fmt(total))
        amt_lbl.setObjectName("success")
        amt_lbl.setAlignment(Qt.AlignCenter)
        amt_lbl.setStyleSheet("font-size:32px;font-weight:900;")
        cl.addWidget(amt_lbl)

        m_row, self._m_grp, _, self._get_method = _seg_group(["gotówka", "karta", "BLIK", "mieszana"], "gotówka", self._on_method)
        cl.addLayout(m_row)

        self.second_wrap = QWidget()
        sw_l = QHBoxLayout(self.second_wrap)
        sw_l.setContentsMargins(0, 0, 0, 0)
        s_row, self._s_grp, _, self._get_second = _seg_group(["karta", "BLIK"], "karta", lambda _: self._update_info())
        sw_l.addLayout(s_row)
        self.second_wrap.hide()
        cl.addWidget(self.second_wrap)

        self.paid_lbl = QLabel("Otrzymano (zł) - puste = dokładnie:")
        self.paid_lbl.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.paid_lbl)

        self.paid_edit = QLineEdit()
        self.paid_edit.setAlignment(Qt.AlignCenter)
        self.paid_edit.setPlaceholderText("np. 100,00")
        self.paid_edit.setStyleSheet("font-size:17px;padding:9px;")
        self.paid_edit.textChanged.connect(self._update_info)
        self.paid_edit.returnPressed.connect(self._confirm)
        cl.addWidget(self.paid_edit)

        self.quick_wrap = QWidget()
        ql = QHBoxLayout(self.quick_wrap)
        ql.setContentsMargins(0, 0, 0, 0)
        for label, amt in [("Dokładnie", total), ("50 zł", 5000), ("100 zł", 10000), ("200 zł", 20000)]:
            qb = QPushButton(label)
            qb.clicked.connect(lambda _=False, a=amt: self.paid_edit.setText(f"{a / 100:.2f}".replace(".", ",")))
            ql.addWidget(qb)
        cl.addWidget(self.quick_wrap)

        self.info_lbl = QLabel("")
        self.info_lbl.setAlignment(Qt.AlignCenter)
        self.info_lbl.setStyleSheet("font-size:13px;font-weight:700;")
        cl.addWidget(self.info_lbl)

        self.inv_cb = QCheckBox("Wystaw / drukuj fakturę VAT po zatwierdzeniu")
        cl.addWidget(self.inv_cb)

        self.term_box = QFrame()
        self.term_box.setObjectName("summaryCard")
        tl = QVBoxLayout(self.term_box)
        tl.setContentsMargins(10, 8, 10, 8)
        self.term_btn = QPushButton("Wyślij na terminal telefoniczny (DEMO)")
        self.term_btn.setObjectName("primary")
        self.term_btn.clicked.connect(self._send_to_terminal)
        tl.addWidget(self.term_btn)
        self.term_status = QLabel(f"Terminal: {terminal_url}" if terminal_url else "")
        self.term_status.setObjectName("muted")
        self.term_status.setAlignment(Qt.AlignCenter)
        self.term_status.setWordWrap(True)
        tl.addWidget(self.term_status)
        self.term_box.hide()
        cl.addWidget(self.term_box)

        btns = QHBoxLayout()
        ok_b = QPushButton("Zatwierdź płatność")
        ok_b.setObjectName("success")
        ok_b.setMinimumHeight(40)
        ok_b.clicked.connect(self._confirm)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.setMinimumHeight(40)
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b, 2)
        btns.addWidget(ca_b, 1)
        cl.addLayout(btns)
        lay.addWidget(card)
        self._on_method("gotówka")
        self.paid_edit.setFocus()

    def reject(self):
        self._poll_timer.stop()
        if self.terminal is not None and self._term_tx_id:
            st = self.terminal.get_state()
            if st["tx_id"] == self._term_tx_id and st["status"] in ("waiting", "processing", "blik_confirm"):
                self.terminal.cancel("Anulowano na kasie")
        super().reject()

    def _on_method(self, m: str):
        if m == "mieszana":
            self.second_wrap.show()
            self.quick_wrap.hide()
            self.paid_lbl.setText(f"Część GOTÓWKĄ (reszta kartą/BLIK, max {fmt(self.total)}):")
            self.paid_edit.clear()
            if self.terminal is not None:
                self.term_box.show()
                self.term_status.setText("Wpisz część gotówkową i wyślij resztę na terminal")
        elif m == "gotówka":
            self.second_wrap.hide()
            self.quick_wrap.show()
            self.term_box.hide()
            self.paid_lbl.setText("Otrzymano (zł) - puste = dokładnie:")
            self.paid_edit.clear()
            self._poll_timer.stop()
            if self.terminal is not None and self._term_tx_id:
                self.terminal.cancel("Zmieniono na gotówkę")
                self._term_tx_id = 0
        else:
            self.second_wrap.hide()
            self.quick_wrap.hide()
            self.paid_lbl.setText(f"Kwota dla {m} (max {fmt(self.total)}):")
            self.paid_edit.setText(f"{self.total / 100:.2f}".replace(".", ","))
            if self.terminal is not None:
                self.term_box.show()
                QTimer.singleShot(80, self._send_to_terminal)
        self._update_info()

    def _send_to_terminal(self):
        if self.terminal is None:
            return
        m = self._get_method()
        if m == "gotówka":
            return
        if m == "mieszana":
            raw = self.paid_edit.text().strip()
            try:
                cash = parse_money(raw) if raw else 0
            except ValueError:
                self.term_status.setText("Błędna kwota gotówki")
                return
            if cash < 0 or cash > self.total:
                self.term_status.setText("Gotówka poza zakresem")
                return
            term_amt = self.total - cash
            term_method = self._get_second()
        else:
            term_amt = self.total
            term_method = m
        if term_amt <= 0:
            self.term_status.setText("Kwota na terminal musi być > 0 zł")
            return
        st = self.terminal.start_payment(term_amt, term_method, description=f"Zakupy {fmt(self.total)}")
        self._term_tx_id = st["tx_id"]
        self.term_status.setText(f"Wysłano {fmt(term_amt)} ({term_method}) na telefon - czekam...")
        self._poll_timer.start()

    def _poll_terminal(self):
        if self.terminal is None or not self._term_tx_id:
            return
        st = self.terminal.get_state()
        if st["tx_id"] != self._term_tx_id:
            return
        if st["status"] == "processing":
            self.term_status.setText(st["message"] or "Autoryzacja...")
        elif st["status"] == "blik_confirm":
            self.term_status.setText("Potwierdź BLIK w aplikacji banku na telefonie...")
        elif st["status"] == "approved":
            self._poll_timer.stop()
            self.term_status.setText(st["message"])
            QTimer.singleShot(300, self._confirm)
        elif st["status"] == "declined":
            self._poll_timer.stop()
            self.term_status.setText(f"ODRZUCONO: {st['message']}")
        elif st["status"] == "cancelled":
            self._poll_timer.stop()
            self.term_status.setText(st["message"] or "Anulowano na terminalu")

    def _update_info(self):
        m = self._get_method()
        raw = self.paid_edit.text().strip()
        if not raw:
            self.info_lbl.setText("")
            return
        try:
            paid = parse_money(raw)
        except ValueError:
            self.info_lbl.setText("Błędna kwota")
            return
        if m == "gotówka":
            diff = paid - self.total
            self.info_lbl.setText(f"Reszta: {fmt(diff)}" if diff >= 0 else f"Brakuje: {fmt(-diff)}")
        elif m == "mieszana":
            if paid < 0 or paid > self.total:
                self.info_lbl.setText(f"Gotówka między 0 a {fmt(self.total)}")
            else:
                self.info_lbl.setText(f"Gotówka: {fmt(paid)} + {self._get_second()}: {fmt(self.total - paid)}")
        else:
            if paid > self.total:
                self.info_lbl.setText(f"Dla {m} nie można wpisać ponad {fmt(self.total)}!")
            elif paid < self.total:
                self.info_lbl.setText(f"Dla {m} kwota musi wynosić {fmt(self.total)}")
            else:
                self.info_lbl.setText(f"Dokładna kwota: {fmt(self.total)}")

    def _confirm(self):
        m = self._get_method()
        raw = self.paid_edit.text().strip()
        try:
            paid = parse_money(raw) if raw else self.total
        except ValueError:
            return
        if m == "gotówka":
            if paid < self.total:
                self.info_lbl.setText(f"Za mało! Brakuje {fmt(self.total - paid)}")
                return
            self.result_val = ("gotówka", paid, self.inv_cb.isChecked())
        elif m == "mieszana":
            if paid < 0 or paid > self.total:
                return
            sec = self._get_second()
            self.result_val = (f"mieszana (got. {fmt(paid)} + {sec} {fmt(self.total - paid)})", self.total, self.inv_cb.isChecked())
        else:
            if paid != self.total:
                return
            self.result_val = (m, self.total, self.inv_cb.isChecked())
        self._poll_timer.stop()
        self.accept()


class SerialNumbersDialog(QDialog):
    """Popup weryfikacji / edycji numerów seryjnych (osobny S/N dla każdej sztuki)."""
    def __init__(self, parent, db: DB, serial_lines: list[tuple[int, str, int]]):
        super().__init__(parent)
        self.db = db
        self.serial_lines = serial_lines
        self.result_map: dict[int, list[str]] = {}
        self.setWindowTitle("Weryfikacja numerów seryjnych")
        self.setWindowIcon(module_icon("products"))
        self.resize(560, 480)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(10)

        tl = QLabel("Sprawdź lub zmień numery seryjne (S/N)")
        tl.setObjectName("sectionTitle")
        cl.addWidget(tl)
        sub = QLabel("Każda sztuka produktu ma własny, unikalny numer seryjny. Możesz wpisać własny S/N, zeskanować go albo zostawić wygenerowany.")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        cl.addWidget(sub)

        top_bar = QHBoxLayout()
        top_bar.addStretch()
        regen_all_b = QPushButton("Wylosuj wszystkie na nowo")
        regen_all_b.clicked.connect(self._regen_all)
        top_bar.addWidget(regen_all_b)
        cl.addLayout(top_bar)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(2, 2, 2, 2)
        wl.setSpacing(8)

        self._entries: list[tuple[int, str, QLineEdit]] = []
        self._selected_idx: int = 0
        self._target_lbl = QLabel("")
        self._target_lbl.setObjectName("accent")
        self._target_lbl.setStyleSheet("font-weight:700;font-size:12px;")
        cl.addWidget(self._target_lbl)
        used: set[str] = set()
        for line_idx, pname, qty in serial_lines:
            hdr = QLabel(f"{pname}  ({qty} szt.)")
            hdr.setStyleSheet("font-weight:700;margin-top:4px;")
            wl.addWidget(hdr)
            for unit in range(1, qty + 1):
                sn = self._unique_serial(used)
                used.add(sn)
                row = QHBoxLayout()
                lbl = QLabel(f"Szt. {unit}/{qty}:")
                lbl.setFixedWidth(68)
                lbl.setObjectName("muted")
                ed = QLineEdit(sn)
                ed.setPlaceholderText("12-znakowy numer seryjny...")
                ed.installEventFilter(self)
                rb = QPushButton("Losuj")
                rb.clicked.connect(lambda _=False, e=ed: self._regen_one(e))
                row.addWidget(lbl)
                row.addWidget(ed, 1)
                row.addWidget(rb)
                wl.addLayout(row)
                self._entries.append((line_idx, f"{pname} ({unit}/{qty})", ed))
        wl.addStretch()
        scroll.setWidget(wrap)
        cl.addWidget(scroll, 1)
        if self._entries:
            self._set_selected_idx(0)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setWordWrap(True)
        cl.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        ok_b = QPushButton("Zatwierdź i przejdź do płatności")
        ok_b.setObjectName("success")
        ok_b.setMinimumHeight(38)
        ok_b.setDefault(True)
        ok_b.clicked.connect(self._confirm)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.setMinimumHeight(38)
        ca_b.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        btns.addStretch()
        cl.addLayout(btns)
        lay.addWidget(card)

    def _unique_serial(self, used: set[str]) -> str:
        sn = self.db.generate_serial()
        while sn in used:
            sn = self.db.generate_serial()
        return sn

    def _regen_one(self, ed: QLineEdit):
        used = {e.text().strip() for _, _, e in self._entries if e is not ed and e.text().strip()}
        ed.setText(self._unique_serial(used))
        self.err_lbl.setText("")

    def _regen_all(self):
        used: set[str] = set()
        for _, _, ed in self._entries:
            sn = self._unique_serial(used)
            used.add(sn)
            ed.setText(sn)
        self.err_lbl.setText("")

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.FocusIn, QEvent.MouseButtonPress):
            for idx, (_, _, ed) in enumerate(self._entries):
                if ed is obj:
                    self._set_selected_idx(idx)
                    break
        return super().eventFilter(obj, event)

    def _set_selected_idx(self, idx: int):
        if not self._entries:
            return
        self._selected_idx = max(0, min(int(idx), len(self._entries) - 1))
        for i, (_, _, ed) in enumerate(self._entries):
            if i == self._selected_idx:
                ed.setStyleSheet("border: 2px solid #38bdf8; border-radius: 6px;")
            else:
                ed.setStyleSheet("")
        self._target_lbl.setText(f"Aktywne pole do skanowania S/N: {self._entries[self._selected_idx][1]}")

    def current_serial_target(self) -> str:
        if not self._entries:
            return ""
        idx = max(0, min(self._selected_idx, len(self._entries) - 1))
        return self._entries[idx][1]

    def receive_serial_scan(self, code: str) -> bool:
        val = (code or "").strip()
        if not val or not self._entries:
            return False
        target_idx = max(0, min(self._selected_idx, len(self._entries) - 1))
        target_ed = self._entries[target_idx][2]
        target_ed.setText(val)
        self.err_lbl.setText("")
        next_idx = min(target_idx + 1, len(self._entries) - 1)
        self._set_selected_idx(next_idx)
        self._entries[next_idx][2].setFocus()
        self._entries[next_idx][2].selectAll()
        return True

    def _confirm(self):
        seen: set[str] = set()
        res: dict[int, list[str]] = {}
        for line_idx, label, ed in self._entries:
            val = ed.text().strip()
            if not val:
                self.err_lbl.setText(f"Uzupełnij numer seryjny dla: {label}.")
                ed.setFocus()
                return
            key = val.upper()
            if key in seen:
                self.err_lbl.setText(f"Duplikat numeru seryjnego „{val}” w tym koszyku ({label}). Każda sztuka musi mieć inny S/N.")
                ed.setFocus()
                return
            exists = self.db.c.execute(
                "SELECT 1 FROM sale_items WHERE UPPER(serial_number) LIKE ? LIMIT 1",
                (f"%{key}%",),
            ).fetchone()
            if exists:
                self.err_lbl.setText(f"Numer seryjny „{val}” już istnieje w bazie sprzedaży ({label}). Wylosuj lub wpisz inny.")
                ed.setFocus()
                return
            seen.add(key)
            res.setdefault(line_idx, []).append(val)
        self.result_map = res
        self.accept()


class ReceiptEmulatorDialog(QDialog):
    """Emulator drukarki termicznej paragonów z kodem kreskowym i wydrukiem A4/PDF."""
    def __init__(self, parent, db: DB, sale_id: int):
        super().__init__(parent)
        self.db = db
        self.sale_id = sale_id
        sale = db.get_sale(sale_id)
        if not sale:
            raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
        self.doc_no = (sale["doc_number"] if "doc_number" in sale.keys() and sale["doc_number"] else f"PAR #{sale_id:04d}")
        self.receipt_text = build_receipt_text(db, sale_id, width=40)

        self.setWindowTitle(f"Emulator drukarki - {self.doc_no}")
        self.setWindowIcon(module_icon("sales"))
        self.resize(450, 680)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        lay.setSpacing(10)

        hdr = QLabel(f"Podgląd paragonu • {self.doc_no}")
        hdr.setObjectName("sectionTitle")
        hdr.setAlignment(Qt.AlignCenter)
        lay.addWidget(hdr)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setAlignment(Qt.AlignCenter)
        holder = QWidget()
        holder.setStyleSheet("background:transparent;")
        hl = QVBoxLayout(holder)
        hl.setAlignment(Qt.AlignCenter)
        hl.setContentsMargins(12, 12, 12, 12)

        # Biały papier termiczny niezależnie od motywu aplikacji (ramka wyłącznie na #receiptPaper)
        paper = QFrame()
        paper.setObjectName("receiptPaper")
        paper.setStyleSheet("QFrame#receiptPaper { background:#ffffff; color:#111111; border:1px solid #cbd5e1; border-radius:6px; }")
        pl = QVBoxLayout(paper)
        pl.setContentsMargins(20, 20, 20, 18)
        pl.setSpacing(6)

        txt_lbl = QLabel(self.receipt_text)
        txt_lbl.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        txt_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        txt_lbl.setStyleSheet('background:transparent; color:#111111; border:none; font-family:"Consolas","DejaVu Sans Mono","Courier New",monospace; font-size:11px; line-height:1.32;')
        pl.addWidget(txt_lbl, 0, Qt.AlignHCenter)

        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        sep.setFixedHeight(1)
        sep.setStyleSheet("background:transparent; border:none; border-top:1px dashed #64748b;")
        pl.addSpacing(4)
        pl.addWidget(sep)
        pl.addSpacing(4)

        bc_lbl = QLabel()
        bc_lbl.setAlignment(Qt.AlignCenter)
        bc_lbl.setStyleSheet("background:transparent; border:none;")
        px = QPixmap()
        px.loadFromData(barcode_pixmap_bytes(self.doc_no, width=260, height=48), "PNG")
        bc_lbl.setPixmap(px)
        pl.addWidget(bc_lbl, 0, Qt.AlignHCenter)

        code_lbl = QLabel(self.doc_no)
        code_lbl.setAlignment(Qt.AlignCenter)
        code_lbl.setStyleSheet('background:transparent; color:#111111; border:none; font-family:"Consolas","Courier New",monospace; font-size:11px; font-weight:700; letter-spacing:1px;')
        pl.addWidget(code_lbl, 0, Qt.AlignHCenter)

        hl.addWidget(paper, 0, Qt.AlignCenter)
        scroll.setWidget(holder)
        lay.addWidget(scroll, 1)

        btns = QHBoxLayout()
        pr_b = QPushButton("Drukuj na A4 / PDF")
        pr_b.setObjectName("primary")
        pr_b.setMinimumHeight(38)
        pr_b.clicked.connect(self._print_a4)
        cp_b = QPushButton("Kopiuj tekst")
        cp_b.setMinimumHeight(38)
        cp_b.clicked.connect(lambda: QApplication.clipboard().setText(self.receipt_text))
        cl_b = QPushButton("Zamknij (Esc)")
        cl_b.setMinimumHeight(38)
        cl_b.clicked.connect(self.accept)
        btns.addWidget(pr_b)
        btns.addWidget(cp_b)
        btns.addWidget(cl_b)
        lay.addLayout(btns)

    def _print_a4(self):
        try:
            open_receipt_for_print(self.db, self.sale_id)
        except Exception as e:
            QMessageBox.critical(self, "Błąd wydruku", str(e))


class SaleSummaryDialog(QDialog):
    def __init__(self, parent, info: dict, on_invoice, on_receipt=None):
        super().__init__(parent)
        self.on_invoice = on_invoice
        self.on_receipt = on_receipt
        self.info = info
        self.setWindowTitle(f"Podsumowanie transakcji {info['doc']}")
        self.setWindowIcon(module_icon("sale"))
        self.setMinimumWidth(560)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 20, 20, 20)
        cl.setSpacing(10)

        t = QLabel("TRANSAKCJA ZAKOŃCZONA")
        t.setObjectName("success")
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet("font-size:17px;font-weight:800;")
        cl.addWidget(t)
        doc_l = QLabel(info["doc"])
        doc_l.setObjectName("muted")
        doc_l.setAlignment(Qt.AlignCenter)
        cl.addWidget(doc_l)

        det = QFrame()
        det.setObjectName("summaryCard")
        fl = QFormLayout(det)
        fl.setContentsMargins(14, 12, 14, 12)
        fl.addRow("Pozycji / sztuk:", QLabel(f"{info['lines']} / {info['qty']}"))
        fl.addRow("Metoda płatności:", QLabel(info["method"]))
        fl.addRow("Suma do zapłaty:", QLabel(fmt(info["total"])))
        fl.addRow("Otrzymano:", QLabel(fmt(info["paid"])))
        fl.addRow("Zaoszczędzono:", QLabel(fmt(info["savings"])))
        if info["earned"] or info["used"]:
            fl.addRow("Punkty lojalnościowe:", QLabel(f"+{info['earned']} / -{info['used']} pkt"))
        cl.addWidget(det)

        if info.get("serials"):
            sn_lbl = QLabel("Wygenerowane numery seryjne:")
            sn_lbl.setObjectName("muted")
            cl.addWidget(sn_lbl)
            sn_box = QPlainTextEdit("\n".join(info["serials"]))
            sn_box.setReadOnly(True)
            sn_box.setMaximumHeight(74)
            cl.addWidget(sn_box)

        rb = QFrame()
        rb.setObjectName("totalBox")
        rl = QVBoxLayout(rb)
        rl.setContentsMargins(12, 10, 12, 10)
        res_l = QLabel(f"RESZTA: {fmt(info['change'])}")
        res_l.setObjectName("totalAmount")
        res_l.setAlignment(Qt.AlignCenter)
        res_l.setStyleSheet("font-size:22px;font-weight:900;")
        rl.addWidget(res_l)
        cl.addWidget(rb)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        if self.on_receipt:
            rc_b = QPushButton("Paragon")
            rc_b.setMinimumHeight(40)
            rc_b.setMinimumWidth(110)
            rc_b.clicked.connect(lambda: self.on_receipt(info["sale_id"]))
            btns.addWidget(rc_b)
        inv_b = QPushButton("Faktura VAT")
        inv_b.setObjectName("primary")
        inv_b.setMinimumHeight(40)
        inv_b.setMinimumWidth(130)
        inv_b.clicked.connect(lambda: (self.accept(), self.on_invoice(info["sale_id"])))
        ok_b = QPushButton("Nowa sprzedaż (Enter)")
        ok_b.setObjectName("success")
        ok_b.setMinimumHeight(40)
        ok_b.setMinimumWidth(190)
        ok_b.setDefault(True)
        ok_b.clicked.connect(self.accept)
        btns.addWidget(inv_b)
        btns.addWidget(ok_b)
        cl.addLayout(btns)
        lay.addWidget(card)


class CustomerFormDialog(QDialog):
    def __init__(self, parent, db: DB, customer_id: int | None = None):
        super().__init__(parent)
        self.db = db
        self.customer_id = customer_id
        self.saved_customer = None
        existing = db.c.execute("SELECT * FROM customers WHERE id=?", (customer_id,)).fetchone() if customer_id is not None else None
        self.existing = existing

        title = f"Edycja klienta: {existing['name']}" if existing else "Nowy klient / firma"
        self.setWindowTitle(title)
        self.setWindowIcon(module_icon("customers"))
        self.setFixedWidth(480)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(10)

        tl = QLabel(title)
        tl.setObjectName("sectionTitle")
        tl.setAlignment(Qt.AlignCenter)
        cl.addWidget(tl)
        hint = QLabel("Pola oznaczone * są wymagane")
        hint.setObjectName("muted")
        hint.setAlignment(Qt.AlignCenter)
        cl.addWidget(hint)

        init_type = (
            (existing["customer_type"] if "customer_type" in existing.keys() and existing["customer_type"] else ("firma" if existing["nip"] else "prywatny"))
            if existing else "prywatny"
        )
        t_row, _, _, self._get_type = _seg_group(["prywatny", "firma"], init_type, self._on_type_change)
        cl.addLayout(t_row)

        fl = QFormLayout()
        fl.setSpacing(8)
        self.card_ed = QLineEdit(existing["card"] if existing else db.next_card("prywatny"))
        self.name_ed = QLineEdit(existing["name"] if existing else "")
        self.phone_ed = QLineEdit(existing["phone"] if existing else "")
        self.nip_ed = QLineEdit(existing["nip"] if existing else "")
        self.addr_ed = QLineEdit(existing["address"] if existing else "")
        fl.addRow("Nr karty *:", self.card_ed)
        fl.addRow("Imię i nazwisko / Firma *:", self.name_ed)
        fl.addRow("Nr telefonu *:", self.phone_ed)
        fl.addRow("NIP (dla firm):", self.nip_ed)
        fl.addRow("Adres (na fakturę):", self.addr_ed)
        cl.addLayout(fl)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        save_b = QPushButton("Zapisz")
        save_b.setObjectName("success")
        save_b.setDefault(True)
        save_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(save_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)
        self.name_ed.setFocus()

    def _on_type_change(self, val: str):
        cur = self.card_ed.text().strip().upper()
        if not cur or cur.startswith("KL-") or cur.startswith("FR-"):
            self.card_ed.setText(self.db.next_card(val))

    def _save(self):
        ctype = self._get_type()
        card = self.card_ed.text().strip()
        name = self.name_ed.text().strip()
        phone = self.phone_ed.text().strip()
        nip = self.nip_ed.text().strip()
        addr = self.addr_ed.text().strip()
        missing = []
        if not card:
            missing.append("Nr karty")
        if not name:
            missing.append("Imię i nazwisko / Firma")
        if not phone:
            missing.append("Nr telefonu")
        if ctype == "firma" and not nip:
            missing.append("NIP (dla firmy)")
        if missing:
            self.err_lbl.setText("Uzupełnij: " + ", ".join(missing))
            return
        try:
            if self.existing:
                self.db.update_customer(self.customer_id, card, name, phone, nip, self.existing["points"], addr, ctype)
                self.saved_customer = self.db.c.execute("SELECT * FROM customers WHERE id=?", (self.customer_id,)).fetchone()
            else:
                self.db.add_customer(card, name, phone, nip, addr, ctype)
                self.saved_customer = self.db.find_customer_by_card(card) or self.db.find_customer(card)
            self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))


class CustomerPickerDialog(QDialog):
    def __init__(self, parent, db: DB):
        super().__init__(parent)
        self.db = db
        self.selected_customer = None
        self.setWindowTitle("Wybierz klienta / firmę")
        self.setWindowIcon(module_icon("customers"))
        self.resize(660, 460)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.q_ed = QLineEdit()
        self.q_ed.setPlaceholderText("Szukaj po nazwie, karcie KL/FR, telefonie lub NIP...")
        self.q_ed.textChanged.connect(self._refresh)
        top.addWidget(self.q_ed, 1)
        seg_row, _, _, self._get_flt = _seg_group(["Wszyscy", "Prywatni", "Firmy"], "Wszyscy", lambda _: self._refresh())
        top.addLayout(seg_row)
        lay.addLayout(top)

        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["Karta", "Typ", "Nazwa / Firma", "Telefon", "NIP", "Pkt"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.verticalHeader().setVisible(False)
        hh = self.tbl.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setMinimumSectionSize(44)
        hh.setStretchLastSection(True)
        self.tbl.setColumnWidth(0, 110)
        self.tbl.setColumnWidth(1, 80)
        self.tbl.setColumnWidth(2, 230)
        self.tbl.setColumnWidth(3, 120)
        self.tbl.setColumnWidth(4, 120)
        self.tbl.doubleClicked.connect(self._choose)
        lay.addWidget(self.tbl, 1)

        btns = QHBoxLayout()
        new_b = QPushButton("+ Nowy klient / firma")
        new_b.setObjectName("primary")
        new_b.clicked.connect(self._new_customer)
        btns.addWidget(new_b)
        btns.addStretch()
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        ok_b = QPushButton("Wybierz")
        ok_b.setObjectName("success")
        ok_b.setDefault(True)
        ok_b.clicked.connect(self._choose)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        lay.addLayout(btns)
        self._rows = []
        self._refresh()
        self.q_ed.setFocus()

    def _refresh(self):
        flt = self._get_flt()
        self._rows = []
        self.tbl.setRowCount(0)
        for r in self.db.customers(self.q_ed.text()):
            ctype = r["customer_type"] if "customer_type" in r.keys() else ("firma" if r["nip"] else "prywatny")
            if flt == "Prywatni" and ctype != "prywatny":
                continue
            if flt == "Firmy" and ctype != "firma":
                continue
            self._rows.append(r)
            row = self.tbl.rowCount()
            self.tbl.insertRow(row)
            self.tbl.setItem(row, 0, QTableWidgetItem(str(r["card"])))
            self.tbl.setItem(row, 1, QTableWidgetItem("Firma" if ctype == "firma" else "Prywatny"))
            self.tbl.setItem(row, 2, QTableWidgetItem(str(r["name"])))
            self.tbl.setItem(row, 3, QTableWidgetItem(str(r["phone"] or "-")))
            self.tbl.setItem(row, 4, QTableWidgetItem(str(r["nip"] or "")))
            it = QTableWidgetItem(str(r["points"]))
            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(row, 5, it)

    def _choose(self):
        row = self.tbl.currentRow()
        if 0 <= row < len(self._rows):
            self.selected_customer = self._rows[row]
            self.accept()

    def _new_customer(self):
        dlg = CustomerFormDialog(self, self.db)
        if dlg.exec() and dlg.saved_customer:
            self.selected_customer = dlg.saved_customer
            self.accept()

    def receive_scan(self, code: str, qty: int = 1) -> tuple[bool, str]:
        val = (code or "").strip()
        if not val:
            return False, "Pusty kod"
        self.q_ed.setText(val)
        cu = self.db.find_customer_by_card(val)
        if cu:
            self.selected_customer = cu
            self.accept()
            return True, f"Wybrano klienta: {cu['name']}"
        if len(self._rows) == 1:
            self.selected_customer = self._rows[0]
            self.accept()
            return True, f"Wybrano klienta: {self._rows[0]['name']}"
        return True, f"Wyszukano klienta: {val}"


class ProductFormDialog(QDialog):
    def __init__(self, parent, db: DB, product_id: int | None = None):
        super().__init__(parent)
        self.db = db
        self.product_id = product_id
        row = db.c.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone() if product_id is not None else None
        self.existing = row

        title = f"Edytuj produkt: {row['name']}" if row else "Nowy produkt"
        self.setWindowTitle(title)
        self.setWindowIcon(module_icon("products"))
        self.setFixedWidth(460)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(8)
        tl = QLabel(title)
        tl.setObjectName("sectionTitle")
        tl.setAlignment(Qt.AlignCenter)
        cl.addWidget(tl)

        fl = QFormLayout()
        self.name_ed = QLineEdit(row["name"] if row else "")
        self.cat_ed = QLineEdit(row["category"] if row else "")
        self.ean_ed = QLineEdit((row["ean"] or "") if row else "")
        self.sku_ed = QLineEdit((row["sku"] or "") if row else "")
        self.price_ed = QLineEdit(f"{row['price'] / 100:.2f}".replace(".", ",") if row else "")
        self.vat_cb = QComboBox()
        self.vat_cb.addItems(["23", "8", "5", "0"])
        self.vat_cb.setCurrentText(str(row["vat"]) if row else "23")
        self.stock_ed = QLineEdit(str(row["stock"]) if row else "0")
        self.min_ed = QLineEdit(str(row["min_stock"]) if row else "2")
        self.war_ed = QLineEdit(str(row["warranty_months"]) if row else "24")
        fl.addRow("Nazwa produktu *:", self.name_ed)
        fl.addRow("Kategoria:", self.cat_ed)
        fl.addRow("Kod EAN:", self.ean_ed)
        fl.addRow("Kod SKU (własny):", self.sku_ed)
        fl.addRow("Cena brutto (zł) *:", self.price_ed)
        fl.addRow("VAT (%):", self.vat_cb)
        fl.addRow("Stan magazynowy:", self.stock_ed)
        fl.addRow("Stan minimalny:", self.min_ed)
        fl.addRow("Gwarancja (mies.):", self.war_ed)
        cl.addLayout(fl)

        self.serial_cb = QCheckBox("Wymagaj numeru seryjnego (generuj automatycznie przy sprzedaży)")
        self.serial_cb.setChecked(bool(row["track_serial"]) if row and "track_serial" in row.keys() else False)
        cl.addWidget(self.serial_cb)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        ok_b = QPushButton("Zapisz")
        ok_b.setObjectName("success")
        ok_b.setDefault(True)
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)
        self.name_ed.setFocus()

    def _save(self):
        name = self.name_ed.text().strip()
        price_txt = self.price_ed.text().strip()
        if not name or not price_txt:
            self.err_lbl.setText("Uzupełnij nazwę i cenę brutto.")
            return
        try:
            price = parse_money(price_txt)
            vat = int(self.vat_cb.currentText())
            stock = int(self.stock_ed.text().strip() or "0")
            min_s = int(self.min_ed.text().strip() or "2")
            war = int(self.war_ed.text().strip() or "24")
            track_sn = 1 if self.serial_cb.isChecked() else 0
            if self.existing:
                self.db.update_product(self.product_id, name, self.cat_ed.text().strip(), self.ean_ed.text().strip(), price, vat, stock, war, self.sku_ed.text().strip(), min_s, track_serial=track_sn)
            else:
                self.db.add_product(name, self.cat_ed.text().strip(), self.ean_ed.text().strip(), price, vat, stock, war, self.sku_ed.text().strip(), min_s, track_serial=track_sn)
            self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))

    def receive_scan(self, code: str, qty: int = 1) -> tuple[bool, str]:
        val = (code or "").strip()
        if not val:
            return False, "Pusty kod"
        self.ean_ed.setText(val)
        self.ean_ed.setFocus()
        return True, f"Uzupełniono EAN: {val}"


class PromoFormDialog(QDialog):
    def __init__(self, parent, db: DB):
        super().__init__(parent)
        self.db = db
        self.setWindowTitle("Nowy kupon rabatowy")
        self.setWindowIcon(module_icon("promos"))
        self.setFixedWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        fl = QFormLayout()
        self.code_ed = QLineEdit()
        self.code_ed.setPlaceholderText("np. LATO10")
        self.val_ed = QLineEdit()
        self.val_ed.setPlaceholderText("np. 10% lub 50")
        self.exp_ed = QLineEdit()
        self.exp_ed.setPlaceholderText("YYYY-MM-DD (puste = bez terminu)")
        self.lim_ed = QLineEdit("0")
        fl.addRow("Kod kuponu *:", self.code_ed)
        fl.addRow("Wartość *:", self.val_ed)
        fl.addRow("Ważny do:", self.exp_ed)
        fl.addRow("Limit użyć (0=∞):", self.lim_ed)
        cl.addLayout(fl)
        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        cl.addWidget(self.err_lbl)
        btns = QHBoxLayout()
        ok_b = QPushButton("Zapisz")
        ok_b.setObjectName("success")
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)

    def _save(self):
        code = self.code_ed.text().strip()
        val = self.val_ed.text().strip()
        if not code or not val:
            self.err_lbl.setText("Kod i wartość są wymagane.")
            return
        try:
            d = parse_discount(val)
            if d:
                self.db.add_promo(code, d.kind, d.value, self.exp_ed.text().strip(), int(self.lim_ed.text().strip() or "0"))
                self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))


class InvoiceWizardDialog(QDialog):
    def __init__(self, parent, db: DB, sale_id: int):
        super().__init__(parent)
        self.db = db
        self.sale_id = sale_id
        self.selected_customer_id: int | None = None
        sale = db.get_sale(sale_id)
        self.selected_customer_id = sale["customer_id"] if sale and sale["customer_id"] else None
        doc_no = sale["doc_number"] if sale and "doc_number" in sale.keys() and sale["doc_number"] else f"#{sale_id}"
        self.setWindowTitle(f"Faktura VAT - {doc_no}")
        self.setWindowIcon(module_icon("sales"))
        self.setFixedWidth(500)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(8)
        tl = QLabel(f"Faktura VAT dla {doc_no}")
        tl.setObjectName("sectionTitle")
        cl.addWidget(tl)
        hint = QLabel("Podanie NIP firmy automatycznie zamieni paragon (PAR) na fakturę VAT (FV) w historii sprzedaży.")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size:11px;")
        cl.addWidget(hint)

        pick_row = QHBoxLayout()
        pick_b = QPushButton("Szukaj klienta / firmy z listy…")
        pick_b.setObjectName("primary")
        pick_b.clicked.connect(self._pick)
        pick_row.addWidget(pick_b)
        cl.addLayout(pick_row)

        fl = QFormLayout()
        self.name_ed = QLineEdit(sale["customer_name"] or "" if sale else "")
        self.nip_ed = QLineEdit(sale["customer_nip"] or "" if sale else "")
        self.addr_ed = QLineEdit(sale["customer_address"] or "" if sale else "")
        fl.addRow("Nabywca / Firma:", self.name_ed)
        fl.addRow("NIP (opcjonalnie):", self.nip_ed)
        fl.addRow("Adres nabywcy:", self.addr_ed)
        cl.addLayout(fl)

        btns = QHBoxLayout()
        ok_b = QPushButton("Drukuj / Zapisz PDF")
        ok_b.setObjectName("success")
        ok_b.clicked.connect(self._print)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)

    def _pick(self):
        dlg = CustomerPickerDialog(self, self.db)
        if dlg.exec() and dlg.selected_customer:
            c = dlg.selected_customer
            self.selected_customer_id = int(c["id"])
            self.name_ed.setText(c["name"])
            self.nip_ed.setText(c["nip"] or "")
            self.addr_ed.setText(c["address"] or "")

    def _print(self):
        buyer = {"name": self.name_ed.text().strip(), "nip": self.nip_ed.text().strip(), "address": self.addr_ed.text().strip()}
        try:
            self.db.convert_sale_to_invoice(self.sale_id, buyer=buyer, customer_id=self.selected_customer_id)
            save_invoice_dialog(self.db, self.sale_id, parent=self, buyer=buyer)
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "Błąd", str(e))


class ReturnDialog(QDialog):
    def __init__(self, parent, db: DB, sale_id: int, actor: str):
        super().__init__(parent)
        self.db = db
        self.sale_id = sale_id
        self.actor = actor
        sale = db.get_sale(sale_id)
        doc_no = (sale["doc_number"] if sale and "doc_number" in sale.keys() and sale["doc_number"] else f"#{sale_id}")
        self.setWindowTitle(f"Formularz zwrotu - {doc_no}")
        self.setWindowIcon(module_icon("sales"))
        self.resize(720, 610)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 16, 16, 16)
        card = QFrame()
        card.setObjectName("card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(8)

        tl = QLabel(f"Zwrot pozycji z dokumentu {doc_no}")
        tl.setObjectName("sectionTitle")
        cl.addWidget(tl)
        info = QLabel(f"Klient: {sale['customer_name'] or 'Detaliczny'}  •  Wartość dokumentu: {fmt(sale['total'])}")
        info.setObjectName("muted")
        cl.addWidget(info)

        sel_bar = QHBoxLayout()
        sel_bar.addWidget(QLabel("Zaznacz produkty i ilość do zwrotu:"))
        sel_bar.addStretch()
        b_all = QPushButton("Zaznacz wszystkie")
        b_none = QPushButton("Odznacz")
        sel_bar.addWidget(b_all)
        sel_bar.addWidget(b_none)
        cl.addLayout(sel_bar)

        self.tbl = QTableWidget(0, 5)
        self.tbl.setHorizontalHeaderLabels(["Zwróć", "Produkt / Nr seryjny", "Sprz. / Zwróc.", "Ilość zwrotu", "Kwota"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setMinimumSectionSize(44)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setColumnWidth(1, 250)
        self.tbl.setMinimumHeight(180)
        cl.addWidget(self.tbl, 1)

        already = db.returned_qty_by_item(sale_id)
        self._item_rows: list[dict] = []
        for it in db.sale_items(sale_id):
            sold_q = int(it["qty"])
            ret_q = already.get(int(it["id"]), 0)
            rem = max(0, sold_q - ret_q)
            r = self.tbl.rowCount()
            self.tbl.insertRow(r)

            cb = QCheckBox()
            cb.setChecked(rem > 0)
            cb.setEnabled(rem > 0)
            cb_wrap = QWidget()
            cbl = QHBoxLayout(cb_wrap)
            cbl.setContentsMargins(0, 0, 0, 0)
            cbl.setAlignment(Qt.AlignCenter)
            cbl.addWidget(cb)
            self.tbl.setCellWidget(r, 0, cb_wrap)

            sn = (it["serial_number"] if "serial_number" in it.keys() else "") or ""
            label = f"{it['name']}\nS/N: {sn}" if sn else it["name"]
            self.tbl.setItem(r, 1, QTableWidgetItem(label))
            self.tbl.setItem(r, 2, QTableWidgetItem(f"{sold_q} / {ret_q}"))

            sp = QSpinBox()
            sp.setMinimum(1 if rem > 0 else 0)
            sp.setMaximum(max(rem, 0))
            sp.setValue(rem if rem > 0 else 0)
            sp.setEnabled(rem > 0)
            self.tbl.setCellWidget(r, 3, sp)

            amt_item = QTableWidgetItem("0,00 zł")
            amt_item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 4, amt_item)

            cb.stateChanged.connect(self._recalc)
            sp.valueChanged.connect(self._recalc)
            self._item_rows.append({"item": it, "rem": rem, "cb": cb, "sp": sp, "amt_item": amt_item})

        b_all.clicked.connect(lambda: [x["cb"].setChecked(True) for x in self._item_rows if x["rem"] > 0])
        b_none.clicked.connect(lambda: [x["cb"].setChecked(False) for x in self._item_rows])

        self.sum_lbl = QLabel("Kwota zwrotu: 0,00 zł")
        self.sum_lbl.setObjectName("success")
        self.sum_lbl.setAlignment(Qt.AlignRight)
        self.sum_lbl.setStyleSheet("font-size:16px;font-weight:800;")
        cl.addWidget(self.sum_lbl)

        cl.addWidget(QLabel("Powód zwrotu:"))
        self.reason_cb = QComboBox()
        self.reason_cb.addItems(["Rezygnacja klienta", "Wada towaru / reklamacja", "Uszkodzenie w transporcie", "Pomyłka kasjera", "Inny"])
        cl.addWidget(self.reason_cb)

        cl.addWidget(QLabel("Dodatkowy opis / uwagi:"))
        self.note_ed = QLineEdit()
        cl.addWidget(self.note_ed)

        self.damaged_cb = QCheckBox("Towar uszkodzony / wadliwy (NIE zwracaj na magazyn)")
        self.fk_cb = QCheckBox("Otwórz od razu fakturę korygującą (FK) do druku / PDF")
        self.fk_cb.setChecked(True)
        cl.addWidget(self.damaged_cb)
        cl.addWidget(self.fk_cb)

        btns = QHBoxLayout()
        self.ok_b = QPushButton("Potwierdź zwrot")
        self.ok_b.setObjectName("success")
        self.ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(self.ok_b)
        btns.addWidget(ca_b)
        cl.addLayout(btns)
        lay.addWidget(card)
        self._recalc()

    def _recalc(self):
        total = 0
        any_sel = False
        for x in self._item_rows:
            it = x["item"]
            if x["cb"].isChecked() and x["rem"] > 0:
                any_sel = True
                q = x["sp"].value()
                amt = int(it["final"]) if q == int(it["qty"]) else round(int(it["final"]) * q / max(1, int(it["qty"])))
                x["amt_item"].setText(fmt(amt))
                total += amt
            else:
                x["amt_item"].setText("0,00 zł")
        self.sum_lbl.setText(f"Kwota zwrotu: {fmt(total)}")
        self.ok_b.setEnabled(any_sel)

    def _save(self):
        selected = [
            {"sale_item_id": int(x["item"]["id"]), "qty": int(x["sp"].value())}
            for x in self._item_rows
            if x["cb"].isChecked() and x["rem"] > 0 and x["sp"].value() > 0
        ]
        if not selected:
            QMessageBox.warning(self, "Zwrot", "Zaznacz co najmniej jedną pozycję do zwrotu.")
            return
        reason = self.reason_cb.currentText()
        if self.note_ed.text().strip():
            reason += f" ({self.note_ed.text().strip()})"
        restock = not self.damaged_cb.isChecked()
        try:
            rid = self.db.process_return(self.sale_id, reason=reason, actor=self.actor, restock=restock, selected_items=selected)
            if self.fk_cb.isChecked():
                save_correction_dialog(self.db, self.sale_id, reason=reason, parent=self)
            stock_txt = "Towar wrócił na stan." if restock else "Towar uszkodzony - NIE wrócił na magazyn."
            QMessageBox.information(self, "Zwrot zakończony", f"Zarejestrowano zwrot #{rid} ({len(selected)} poz.).\n{stock_txt}")
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "Błąd", str(e))


class SalePreviewDialog(QDialog):
    """Podgląd zakupów po zeskanowaniu kodu QR paragonu/faktury lub z Historii."""
    def __init__(self, parent, db: DB, sale_id: int, actor: str, on_receipt=None, on_invoice=None, on_return=None, on_claim=None):
        super().__init__(parent)
        self.db = db
        self.sale_id = sale_id
        self.actor = actor
        sale = db.get_sale(sale_id)
        if not sale:
            raise ValueError(f"Nie znaleziono sprzedaży #{sale_id}")
        doc_no = (sale["doc_number"] if "doc_number" in sale.keys() and sale["doc_number"] else f"#{sale_id}")
        dtype = "Faktura VAT" if (sale["doc_type"] if "doc_type" in sale.keys() else "") == "FV" else "Paragon"
        cashier = (sale["cashier_name"] if "cashier_name" in sale.keys() else "") or "-"

        self.setWindowTitle(f"Podgląd zakupów - {doc_no}")
        self.setWindowIcon(module_icon("sales"))
        self.resize(740, 520)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        hdr = QFrame()
        hdr.setObjectName("card")
        fl = QFormLayout(hdr)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(6)
        t = QLabel(f"{dtype}: {doc_no}")
        t.setObjectName("sectionTitle")
        fl.addRow(t)
        fl.addRow("Data sprzedaży:", QLabel(str(sale["ts"] or "").replace("T", " ")))
        fl.addRow("Kto sprzedawał:", QLabel(cashier))
        cust_txt = sale["customer_name"] or "Klient detaliczny"
        if sale["customer_nip"]:
            cust_txt += f"  (NIP: {sale['customer_nip']})"
        fl.addRow("Klient:", QLabel(cust_txt))
        fl.addRow("Płatność / suma:", QLabel(f"{sale['method']}  •  {fmt(sale['total'])}"))
        lay.addWidget(hdr)

        tbl = QTableWidget(0, 6)
        tbl.setHorizontalHeaderLabels(["Produkt", "Ilość", "Cena", "Rabat", "Razem", "Nr seryjny"])
        tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tbl.setAlternatingRowColors(True)
        tbl.verticalHeader().setVisible(False)
        hh = tbl.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setMinimumSectionSize(44)
        hh.setStretchLastSection(True)
        tbl.setColumnWidth(0, 230)
        for it in db.sale_items(sale_id):
            r = tbl.rowCount()
            tbl.insertRow(r)
            tbl.setItem(r, 0, QTableWidgetItem(str(it["name"])))
            tbl.setItem(r, 1, QTableWidgetItem(str(it["qty"])))
            tbl.setItem(r, 2, QTableWidgetItem(fmt(it["price"])))
            tbl.setItem(r, 3, QTableWidgetItem(str(it["discount"] or "-")))
            tbl.setItem(r, 4, QTableWidgetItem(fmt(it["final"])))
            sn = (it["serial_number"] if "serial_number" in it.keys() else "") or "-"
            tbl.setItem(r, 5, QTableWidgetItem(sn))
        lay.addWidget(tbl, 1)

        btns = QHBoxLayout()
        if on_receipt:
            b = QPushButton("Paragon")
            b.clicked.connect(lambda: on_receipt(sale_id))
            btns.addWidget(b)
        if on_invoice:
            b = QPushButton("Faktura VAT")
            b.setObjectName("primary")
            b.clicked.connect(lambda: on_invoice(sale_id))
            btns.addWidget(b)
        if on_return:
            b = QPushButton("Zwrot")
            b.clicked.connect(lambda: on_return(sale_id))
            btns.addWidget(b)
        if on_claim:
            b = QPushButton("Reklamacja")
            b.setObjectName("danger")
            b.clicked.connect(lambda: on_claim(sale_id))
            btns.addWidget(b)
        btns.addStretch()
        cl_b = QPushButton("Zamknij (Esc)")
        cl_b.clicked.connect(self.accept)
        btns.addWidget(cl_b)
        lay.addLayout(btns)


class SalePickerDialog(QDialog):
    """Wyszukiwarka paragonów i faktur (do powiązania z reklamacją itp.)."""
    def __init__(self, parent, db: DB, title: str = "Wybierz paragon / fakturę"):
        super().__init__(parent)
        self.db = db
        self.selected_sale = None
        self.setWindowTitle(title)
        self.setWindowIcon(module_icon("sales"))
        self.resize(820, 500)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        top = QHBoxLayout()
        self.q_ed = QLineEdit()
        self.q_ed.setPlaceholderText("Szukaj po numerze PAR/FV, kliencie, NIP lub nazwie produktu...")
        self.q_ed.textChanged.connect(self._refresh)
        top.addWidget(self.q_ed, 1)
        seg_row, _, _, self._get_flt = _seg_group(["Wszystkie", "Detaliczne", "Na firmę"], "Wszystkie", lambda _: self._refresh())
        top.addLayout(seg_row)
        lay.addLayout(top)

        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["Nr dokumentu", "Typ", "Data", "Klient", "Kwota", "Pozycje"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.setAlternatingRowColors(True)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setMinimumSectionSize(44)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setColumnWidth(5, 220)
        self.tbl.doubleClicked.connect(self._choose)
        lay.addWidget(self.tbl, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        ok_b = QPushButton("Wybierz dokument")
        ok_b.setObjectName("success")
        ok_b.setDefault(True)
        ok_b.clicked.connect(self._choose)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        lay.addLayout(btns)
        self._rows = []
        self._refresh()
        self.q_ed.setFocus()

    def _refresh(self):
        flt = self._get_flt()
        st = "detal" if flt == "Detaliczne" else ("firma" if flt == "Na firmę" else "")
        self._rows = self.db.search_sales(self.q_ed.text(), sale_type=st, limit=120)
        self.tbl.setRowCount(0)
        for r in self._rows:
            doc_no = (r["doc_number"] if "doc_number" in r.keys() else "") or f"#{r['id']}"
            is_firm = bool((r["doc_type"] if "doc_type" in r.keys() else "") == "FV" or (r["customer_nip"] if "customer_nip" in r.keys() else ""))
            items = self.db.sale_items(r["id"])
            preview = ", ".join(f"{it['name']} (x{it['qty']})" for it in items[:2])
            if len(items) > 2:
                preview += f" +{len(items) - 2}"
            row = self.tbl.rowCount()
            self.tbl.insertRow(row)
            self.tbl.setItem(row, 0, QTableWidgetItem(doc_no))
            self.tbl.setItem(row, 1, QTableWidgetItem("Faktura VAT" if is_firm else "Paragon"))
            self.tbl.setItem(row, 2, QTableWidgetItem(str(r["ts"] or "").replace("T", " ")[:16]))
            self.tbl.setItem(row, 3, QTableWidgetItem(str(r["customer_name"] or "-")))
            it_tot = QTableWidgetItem(fmt(r["total"]))
            it_tot.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(row, 4, it_tot)
            self.tbl.setItem(row, 5, QTableWidgetItem(preview))

    def _choose(self):
        row = self.tbl.currentRow()
        if 0 <= row < len(self._rows):
            self.selected_sale = self._rows[row]
            self.accept()

    def receive_scan(self, code: str, qty: int = 1) -> tuple[bool, str]:
        val = (code or "").strip()
        if not val:
            return False, "Pusty kod"
        self.q_ed.setText(val)
        srow = self.db.c.execute("SELECT * FROM sales WHERE UPPER(doc_number)=?", (val.upper(),)).fetchone()
        if srow:
            self.selected_sale = srow
            self.accept()
            return True, f"Wybrano dokument: {val.upper()}"
        if len(self._rows) == 1:
            self.selected_sale = self._rows[0]
            self.accept()
            return True, f"Wybrano dokument: {self._rows[0]['doc_number'] or self._rows[0]['id']}"
        return True, f"Wyszukano dokument: {val}"


class ClaimDialog(QDialog):
    def __init__(self, parent, db: DB, actor: str, sale_id: int | None = None):
        super().__init__(parent)
        self.db = db
        self.actor = actor
        self.sale_id = sale_id
        self.sale = db.get_sale(sale_id) if sale_id else None
        self.items = db.sale_items(sale_id) if sale_id else []
        self._prod_id = self.items[0]["product_id"] if self.items else None

        self.setWindowTitle("Nowa reklamacja")
        self.setWindowIcon(module_icon("claims"))
        self.resize(590, 720)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QFrame()
        inner.setObjectName("card")
        cl = QVBoxLayout(inner)
        cl.setContentsMargins(18, 16, 18, 16)
        cl.setSpacing(8)

        self.title_lbl = QLabel("Zgłoszenie reklamacyjne")
        self.title_lbl.setObjectName("sectionTitle")
        cl.addWidget(self.title_lbl)

        # --- Oryginalny dokument sprzedaży ---
        doc_box = QFrame()
        doc_box.setObjectName("kpiCard")
        dl = QVBoxLayout(doc_box)
        dl.setContentsMargins(12, 10, 12, 10)
        dl.setSpacing(6)
        dtop = QHBoxLayout()
        pick_sale_b = QPushButton("Pobierz paragon / fakturę…")
        pick_sale_b.setObjectName("primary")
        pick_sale_b.clicked.connect(self._pick_sale)
        self.clr_sale_b = QPushButton("Odłącz")
        self.clr_sale_b.clicked.connect(self._clear_sale)
        dtop.addWidget(QLabel("Dokument oryginalny:"))
        dtop.addStretch()
        dtop.addWidget(pick_sale_b)
        dtop.addWidget(self.clr_sale_b)
        dl.addLayout(dtop)
        self.orig_doc_lbl = QLabel("")
        self.orig_doc_lbl.setWordWrap(True)
        self.orig_doc_lbl.setStyleSheet("font-size:12px;font-weight:700;")
        dl.addWidget(self.orig_doc_lbl)
        cl.addWidget(doc_box)

        self.item_pick_lbl = QLabel("Wybierz pozycję z dokumentu:")
        self.item_cb = QComboBox()
        self.item_cb.currentIndexChanged.connect(self._on_item_pick)
        cl.addWidget(self.item_pick_lbl)
        cl.addWidget(self.item_cb)

        fl = QFormLayout()
        self.prod_ed = QLineEdit("")
        self.qty_ed = QLineEdit("1")
        self.cname_ed = QLineEdit("")
        self.phone_ed = QLineEdit("")
        self.refund_ed = QLineEdit("0,00")
        fl.addRow("Nazwa produktu *:", self.prod_ed)
        fl.addRow("Ilość *:", self.qty_ed)
        fl.addRow("Imię i nazwisko *:", self.cname_ed)
        fl.addRow("Nr telefonu *:", self.phone_ed)
        cl.addLayout(fl)

        cl.addWidget(QLabel("Opcja reklamacji *:"))
        res_row, _, _, self._get_res = _seg_group(["Zwrot pieniędzy", "Wymiana towaru", "Naprawa / serwis"], "Zwrot pieniędzy", lambda _: self._sync())
        cl.addLayout(res_row)

        ref_l = QFormLayout()
        ref_l.addRow("Kwota zwrotu (zł):", self.refund_ed)
        cl.addLayout(ref_l)

        self.damaged_cb = QCheckBox("Towar uszkodzony / wadliwy (NIE wraca do magazynu)")
        self.damaged_cb.setChecked(True)
        self.damaged_cb.stateChanged.connect(self._sync)
        self.restock_cb = QCheckBox("Towar sprawny - zwróć na stan magazynowy (tylko przy zwrocie)")
        cl.addWidget(self.damaged_cb)
        cl.addWidget(self.restock_cb)

        cl.addWidget(QLabel("Powód reklamacji:"))
        self.reason_cb = QComboBox()
        self.reason_cb.addItems(["Wada techniczna / uszkodzenie", "Uszkodzenie w transporcie", "Nie działa po zakupie", "Niezgodność z opisem", "Inny"])
        cl.addWidget(self.reason_cb)

        cl.addWidget(QLabel("Opis usterki / uwagi:"))
        self.note_ed = QPlainTextEdit()
        self.note_ed.setMinimumHeight(110)
        cl.addWidget(self.note_ed)

        self.proto_cb = QCheckBox("Otwórz protokół reklamacji (druk / PDF) po zapisaniu")
        self.proto_cb.setChecked(True)
        cl.addWidget(self.proto_cb)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        cl.addWidget(self.err_lbl)

        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)

        btns = QHBoxLayout()
        ok_b = QPushButton("Zapisz reklamację")
        ok_b.setObjectName("success")
        ok_b.setMinimumHeight(38)
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.setMinimumHeight(38)
        ca_b.clicked.connect(self.reject)
        btns.addStretch()
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        btns.addStretch()
        lay.addLayout(btns)
        self._apply_sale_context(autofill=True)
        self._sync()

    def _sale_doc_label(self) -> str:
        if not self.sale:
            return ""
        dno = (self.sale["doc_number"] if "doc_number" in self.sale.keys() else "") or f"#{self.sale_id}"
        return str(dno)

    def _apply_sale_context(self, autofill: bool = False):
        if self.sale and self.sale_id:
            dno = self._sale_doc_label()
            dt = str(self.sale["ts"] or "").replace("T", " ")[:16]
            dtype = "Faktura VAT" if (self.sale["doc_type"] if "doc_type" in self.sale.keys() else "") == "FV" else "Paragon"
            self.setWindowTitle(f"Nowa reklamacja - {dno}")
            self.title_lbl.setText(f"Zgłoszenie reklamacyjne ({dno})")
            self.orig_doc_lbl.setObjectName("accent")
            self.orig_doc_lbl.setText(f"{dtype}: {dno}   |   Data sprzedaży: {dt}   |   Wartość: {fmt(self.sale['total'])}")
            self.clr_sale_b.setVisible(True)
            self.item_cb.blockSignals(True)
            self.item_cb.clear()
            self.item_cb.addItems([f"{it['name']} ({it['qty']} szt., {fmt(it['final'])})" for it in self.items])
            self.item_cb.blockSignals(False)
            self.item_pick_lbl.setVisible(bool(self.items))
            self.item_cb.setVisible(bool(self.items))
            if autofill and self.items:
                self._on_item_pick(0)
            if autofill:
                self.cname_ed.setText(str(self.sale["customer_name"] or ""))
                phone_init = ""
                if self.sale["customer_id"]:
                    cu = self.db.c.execute("SELECT phone FROM customers WHERE id=?", (self.sale["customer_id"],)).fetchone()
                    if cu and cu["phone"]:
                        phone_init = cu["phone"]
                if phone_init:
                    self.phone_ed.setText(str(phone_init))
        else:
            self.setWindowTitle("Nowa reklamacja")
            self.title_lbl.setText("Zgłoszenie reklamacyjne")
            self.orig_doc_lbl.setObjectName("warn")
            self.orig_doc_lbl.setText("Nie powiązano z paragonem ani fakturą. Kliknij „Pobierz paragon / fakturę…”, aby wybrać dokument z historii.")
            self.clr_sale_b.setVisible(False)
            self.item_pick_lbl.setVisible(False)
            self.item_cb.setVisible(False)
        self.orig_doc_lbl.style().unpolish(self.orig_doc_lbl)
        self.orig_doc_lbl.style().polish(self.orig_doc_lbl)

    def load_sale_by_id(self, sale_id: int):
        self.sale_id = int(sale_id)
        self.sale = self.db.get_sale(self.sale_id)
        self.items = self.db.sale_items(self.sale_id)
        self._prod_id = self.items[0]["product_id"] if self.items else None
        self._apply_sale_context(autofill=True)

    def receive_scan(self, code: str, qty: int = 1) -> tuple[bool, str]:
        val = (code or "").strip()
        if not val:
            return False, "Pusty kod"
        up = val.upper()
        if up.startswith(("PAR/", "FV/")):
            srow = self.db.c.execute("SELECT id FROM sales WHERE UPPER(doc_number)=?", (up,)).fetchone()
            if srow:
                self.load_sale_by_id(int(srow[0]))
                return True, f"Załadowano dokument {up} do reklamacji"
            return False, f"Nie znaleziono dokumentu: {up}"
        # Wyszukiwanie po numerze seryjnym (S/N) - również gdy dokument nie jest jeszcze wybrany
        sn_hit = None
        if self.items:
            for idx, it in enumerate(self.items):
                sn_txt = (it["serial_number"] if "serial_number" in it.keys() else "") or ""
                if up in sn_txt.upper():
                    self.item_cb.setCurrentIndex(idx)
                    self._on_item_pick(idx)
                    cur_note = self.note_ed.toPlainText().strip()
                    if up not in cur_note.upper():
                        self.note_ed.setPlainText((cur_note + " | " if cur_note else "") + f"S/N: {val}")
                    return True, f"Znaleziono S/N {val}: {it['name']}"
        else:
            sn_hit = self.db.c.execute(
                "SELECT sale_id, name, serial_number FROM sale_items WHERE UPPER(serial_number) LIKE ? ORDER BY id DESC LIMIT 1",
                (f"%{up}%",),
            ).fetchone()
            if sn_hit:
                self.load_sale_by_id(int(sn_hit["sale_id"]))
                for idx, it in enumerate(self.items):
                    sn_txt = (it["serial_number"] if "serial_number" in it.keys() else "") or ""
                    if up in sn_txt.upper():
                        self.item_cb.setCurrentIndex(idx)
                        self._on_item_pick(idx)
                        break
                cur_note = self.note_ed.toPlainText().strip()
                if up not in cur_note.upper():
                    self.note_ed.setPlainText((cur_note + " | " if cur_note else "") + f"S/N: {val}")
                return True, f"Załadowano dokument dla S/N {val}: {sn_hit['name']}"
        cu = self.db.find_customer_by_card(val)
        if cu:
            self._cust_id = cu["id"]
            self.cust_ed.setText(cu["name"])
            if cu["phone"]:
                self.phone_ed.setText(cu["phone"])
            return True, f"Przypisano klienta do reklamacji: {cu['name']}"
        p = self.db.find_product(val)
        if not p:
            rows = self.db.search_products(val)
            p = rows[0] if len(rows) == 1 else None
        if p and self.items:
            for idx, it in enumerate(self.items):
                if it["product_id"] == p["id"] or (it["name"] or "").lower() == (p["name"] or "").lower():
                    self.item_cb.setCurrentIndex(idx)
                    self._on_item_pick(idx)
                    return True, f"Wybrano z paragonu: {it['name']}"
            return False, f"Produkt „{p['name']}” nie występuje na tym paragonie"
        if p:
            self._prod_id = p["id"]
            self.prod_ed.setText(p["name"])
            return True, f"Wybrano produkt: {p['name']}"
        return False, f"Nie rozpoznano kodu: {val}"

    def _pick_sale(self):
        dlg = SalePickerDialog(self, self.db)
        if dlg.exec() and dlg.selected_sale:
            self.load_sale_by_id(int(dlg.selected_sale["id"]))

    def _clear_sale(self):
        self.sale_id = None
        self.sale = None
        self.items = []
        self._prod_id = None
        self._apply_sale_context(autofill=False)

    def _on_item_pick(self, idx: int):
        if 0 <= idx < len(self.items):
            it = self.items[idx]
            self._prod_id = it["product_id"]
            self.prod_ed.setText(it["name"])
            self.qty_ed.setText("1")
            unit = it["final"] // max(1, it["qty"])
            self.refund_ed.setText(f"{unit / 100:.2f}".replace(".", ","))

    def _sync(self):
        is_ref = self._get_res() == "Zwrot pieniędzy"
        self.refund_ed.setEnabled(is_ref)
        can_restock = is_ref and not self.damaged_cb.isChecked()
        if not can_restock:
            self.restock_cb.setChecked(False)
        self.restock_cb.setEnabled(can_restock)

    def _save(self):
        pname = self.prod_ed.text().strip()
        cname = self.cname_ed.text().strip()
        phone = self.phone_ed.text().strip()
        if not pname or not cname or not phone:
            self.err_lbl.setText("Uzupełnij: produkt, imię i nazwisko, telefon.")
            return
        try:
            qty = int(self.qty_ed.text().strip())
            if qty < 1:
                raise ValueError()
        except ValueError:
            self.err_lbl.setText("Ilość musi być liczbą całkowitą >= 1.")
            return
        res_map = {"Zwrot pieniędzy": "zwrot", "Wymiana towaru": "wymiana", "Naprawa / serwis": "naprawa"}
        res = res_map[self._get_res()]
        refund_amt = 0
        if res == "zwrot":
            try:
                refund_amt = parse_money(self.refund_ed.text().strip() or "0")
            except ValueError:
                self.err_lbl.setText("Błędna kwota zwrotu.")
                return
        try:
            cid = self.db.add_claim(
                sale_id=self.sale_id, product_id=self._prod_id, product_name=pname, qty=qty,
                customer_id=self.sale["customer_id"] if self.sale else None,
                customer_name=cname, phone=phone, damaged=self.damaged_cb.isChecked(),
                return_to_stock=self.restock_cb.isChecked(), resolution=res,
                refund_amount=refund_amt, reason=self.reason_cb.currentText(),
                note=self.note_ed.toPlainText().strip(), actor=self.actor,
            )
            if self.proto_cb.isChecked():
                save_claim_protocol_dialog(self.db, cid, parent=self)
            QMessageBox.information(self, "Reklamacja zapisana", f"Zarejestrowano reklamację #{cid} ({self._get_res()}).")
            self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))


class CorrectionWizardDialog(QDialog):
    def __init__(self, parent, db: DB, sale_id: int, actor: str):
        super().__init__(parent)
        self.db = db
        self.sale_id = sale_id
        self.actor = actor
        self.sale = db.get_sale(sale_id)
        self.state = db.current_sale_state(sale_id)
        self.setWindowTitle(f"Kreator korekty #{sale_id}")
        self.setWindowIcon(module_icon("sales"))
        self.resize(900, 620)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)
        tl = QLabel(f"Korekta do dokumentu #{sale_id} (kolejny numer: {db.next_correction_number()})")
        tl.setObjectName("sectionTitle")
        lay.addWidget(tl)

        self.tbl = QTableWidget(len(self.state), 6)
        self.tbl.setHorizontalHeaderLabels(["Produkt", "Obecnie", "Nowa il.", "Nowa cena (zł)", "VAT %", "Magazyn"])
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setMinimumSectionSize(44)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setColumnWidth(0, 240)
        self._ctrls = []
        for idx, s in enumerate(self.state):
            self.tbl.setItem(idx, 0, QTableWidgetItem(s["name"]))
            self.tbl.setItem(idx, 1, QTableWidgetItem(f"{s['current_qty']} szt. / {fmt(s['current_price'])} / {s['current_vat']}%"))
            qe = QLineEdit(str(s["current_qty"]))
            pe = QLineEdit(f"{s['current_price'] / 100:.2f}".replace(".", ","))
            vc = QComboBox()
            vc.addItems(["0", "5", "8", "23"])
            vc.setCurrentText(str(s["current_vat"]))
            rc = QCheckBox("Zwrot")
            self.tbl.setCellWidget(idx, 2, qe)
            self.tbl.setCellWidget(idx, 3, pe)
            self.tbl.setCellWidget(idx, 4, vc)
            self.tbl.setCellWidget(idx, 5, rc)
            self._ctrls.append((s, qe, pe, vc, rc))
        lay.addWidget(self.tbl, 1)

        meta = QFrame()
        meta.setObjectName("card")
        ml = QFormLayout(meta)
        ml.setContentsMargins(14, 12, 14, 12)
        self.reason_ed = QLineEdit("Zwrot częściowy / korekta")
        self.method_cb = QComboBox()
        self.method_cb.addItems(["gotówka", "karta", "BLIK", "przelew"])
        if self.sale and self.sale["method"] in ("gotówka", "karta", "BLIK", "przelew"):
            self.method_cb.setCurrentText(self.sale["method"])
        self.note_ed = QLineEdit()
        ml.addRow("Przyczyna korekty *:", self.reason_ed)
        ml.addRow("Metoda rozliczenia:", self.method_cb)
        ml.addRow("Uwagi:", self.note_ed)
        lay.addWidget(meta)

        self.preview_lbl = QLabel("Kliknij 'Przelicz podgląd', aby sprawdzić różnicę netto / VAT / brutto.")
        self.preview_lbl.setStyleSheet("font-weight:700;")
        lay.addWidget(self.preview_lbl)

        btns = QHBoxLayout()
        self.html_cb = QCheckBox("Otwórz FK do druku / PDF po zatwierdzeniu")
        self.html_cb.setChecked(True)
        btns.addWidget(self.html_cb)
        btns.addStretch()
        prev_b = QPushButton("Przelicz podgląd")
        prev_b.clicked.connect(self._preview)
        ok_b = QPushButton("Zapisz korektę")
        ok_b.setObjectName("success")
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(prev_b)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        lay.addLayout(btns)

    def _collect(self):
        changes, inputs, max_red = [], [], {}
        for s, qe, pe, vc, rc in self._ctrls:
            nq = int(qe.text().strip())
            np = parse_money(pe.text().strip())
            nv = int(vc.currentText())
            changes.append({"sale_item_id": s["sale_item_id"], "new_qty": nq, "new_price": np, "new_vat": nv, "restock": rc.isChecked()})
            max_red[s["sale_item_id"]] = s["current_qty"]
            inputs.append(CorrectionLineInput(s["sale_item_id"], s["product_id"], s["name"], s["current_qty"], s["current_price"], s["current_vat"], s["current_final"], nq, np, nv, rc.isChecked()))
        return changes, inputs, max_red

    def _preview(self):
        try:
            _, inputs, max_red = self._collect()
            plan = compute_correction(inputs, reason=self.reason_ed.text(), max_reducible_by_item=max_red)
            mode_lbl = {"zwrot": "ZWROT", "doplata": "DOPŁATA", "bez_zmian": "BEZ ZMIAN"}[plan.settlement_mode]
            self.preview_lbl.setText(
                f"Przed: {fmt(plan.before_gross)} (netto {fmt(plan.before_net)}, VAT {fmt(plan.before_vat)}) | "
                f"Po: {fmt(plan.after_gross)} (netto {fmt(plan.after_net)}, VAT {fmt(plan.after_vat)}) | "
                f"Różnica [{mode_lbl}]: {'+' if plan.delta_gross > 0 else ''}{fmt(plan.delta_gross)}"
            )
        except Exception as e:
            self.preview_lbl.setText(f"Błąd: {e}")

    def _save(self):
        try:
            changes, _, _ = self._collect()
            cid = self.db.create_correction(
                sale_id=self.sale_id, changes=changes, reason=self.reason_ed.text(),
                settlement_method=self.method_cb.currentText(), actor=self.actor, note=self.note_ed.text(),
            )
            corr = self.db.get_correction(cid)
            if self.html_cb.isChecked():
                save_correction_dialog(self.db, self.sale_id, reason=corr["reason"], parent=self, correction_id=cid)
            QMessageBox.information(self, "Korekta zapisana", f"Utworzono korektę {corr['number']}.")
            self.accept()
        except Exception as e:
            QMessageBox.critical(self, "Błąd korekty", str(e))


class OrderDialog(QDialog):
    def __init__(self, parent, db: DB, order_id: int | None = None, initial_customer=None, initial_items: list[dict] | None = None):
        super().__init__(parent)
        self.db = db
        self.order_id = order_id
        self.existing = db.get_order(order_id) if order_id is not None else None
        self.initial_customer = initial_customer
        self.selected_customer_id: int | None = (
            self.existing["customer_id"] if self.existing and self.existing["customer_id"] else (
                initial_customer["id"] if initial_customer else None
            )
        )
        self.order_items: list[dict] = []
        if self.existing:
            for it in db.order_items_list(order_id):
                self.order_items.append({"product_id": it["product_id"], "product_name": it["product_name"], "qty": int(it["qty"] or 1)})
        elif initial_items:
            for it in initial_items:
                self.order_items.append({"product_id": it.get("product_id"), "product_name": str(it.get("product_name", "")).strip(), "qty": max(1, int(it.get("qty", 1) or 1))})

        self.setWindowTitle(f"Edycja zamówienia #{order_id}" if self.existing else "Nowe zamówienie klienta")
        self.setWindowIcon(module_icon("orders"))
        self.resize(740, 620)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        cust_f = QFrame()
        cust_f.setObjectName("card")
        cf = QFormLayout(cust_f)
        cf.setContentsMargins(14, 12, 14, 12)
        self.cust_ed = QLineEdit(self.existing["customer_name"] if self.existing else (initial_customer["name"] if initial_customer else ""))
        self.cust_ed.setPlaceholderText("Imię i nazwisko lub nazwa firmy")
        self.phone_ed = QLineEdit(self.existing["phone"] if self.existing else (initial_customer["phone"] if initial_customer else ""))
        self.phone_ed.setPlaceholderText("np. 600 123 456")
        self.email_ed = QLineEdit((self.existing["email"] if self.existing and "email" in self.existing.keys() and self.existing["email"] else ""))
        self.email_ed.setPlaceholderText("Opcjonalnie, np. jan@example.pl")
        self.note_ed = QLineEdit(self.existing["note"] if self.existing else "")
        self.note_ed.setPlaceholderText("Dodatkowe informacje...")
        self.status_cb = QComboBox()
        self.status_cb.setMinimumWidth(190)
        self.status_cb.addItems(["oczekuje", "zamówione", "oczekuje na odbiór", "zakończone/rozliczone", "anulowane"])
        if self.existing:
            self.status_cb.setCurrentText(self.existing["status"])

        r1 = QHBoxLayout()
        r1.setSpacing(8)
        r1.addWidget(self.cust_ed, 1)
        pick_cb = QPushButton("Z bazy…")
        pick_cb.setObjectName("primary")
        pick_cb.clicked.connect(self._pick_customer)
        clr_cb = QPushButton("Wyczyść")
        clr_cb.clicked.connect(self._clear_customer)
        r1.addWidget(pick_cb)
        r1.addWidget(clr_cb)
        cf.addRow("Klient *:", r1)

        self.cust_link_lbl = QLabel("")
        self.cust_link_lbl.setObjectName("muted")
        self.cust_link_lbl.setStyleSheet("font-size:11px;")
        cf.addRow("", self.cust_link_lbl)
        self._update_cust_link()

        r2 = QHBoxLayout()
        r2.setSpacing(8)
        r2.addWidget(self.phone_ed, 1)
        r2.addWidget(QLabel("E-mail:"))
        r2.addWidget(self.email_ed, 1)
        cf.addRow("Telefon *:", r2)

        r3 = QHBoxLayout()
        r3.setSpacing(8)
        r3.addWidget(self.status_cb)
        r3.addWidget(QLabel("Uwagi:"))
        r3.addWidget(self.note_ed, 1)
        cf.addRow("Status:", r3)
        lay.addWidget(cust_f)

        add_f = QFrame()
        add_f.setObjectName("card")
        al = QVBoxLayout(add_f)
        al.setContentsMargins(14, 10, 14, 10)
        ar = QHBoxLayout()
        self.prod_ed = QLineEdit()
        self.prod_ed.setPlaceholderText("Szukaj produktu z bazy (nazwa, EAN, SKU) lub wpisz ręcznie...")
        self.prod_ed.textChanged.connect(self._refresh_sugg)
        self.qty_ed = QLineEdit("1")
        self.qty_ed.setFixedWidth(56)
        self.qty_ed.setAlignment(Qt.AlignCenter)
        add_b = QPushButton("+ Dodaj pozycję")
        add_b.setObjectName("success")
        add_b.clicked.connect(lambda: self._add_item())
        ar.addWidget(self.prod_ed, 1)
        ar.addWidget(QLabel("Il.:"))
        ar.addWidget(self.qty_ed)
        ar.addWidget(add_b)
        al.addLayout(ar)
        self.sugg_lay = QVBoxLayout()
        al.addLayout(self.sugg_lay)
        lay.addWidget(add_f)

        ibar = QHBoxLayout()
        ibar.addWidget(QLabel("Pozycje zamówienia:"))
        ibar.addStretch()
        p1 = QPushButton("+1")
        p1.clicked.connect(lambda: self._chg_qty(1))
        m1 = QPushButton("-1")
        m1.clicked.connect(lambda: self._chg_qty(-1))
        dl = QPushButton("Usuń poz.")
        dl.setObjectName("danger")
        dl.clicked.connect(self._del_item)
        ibar.addWidget(p1)
        ibar.addWidget(m1)
        ibar.addWidget(dl)
        lay.addLayout(ibar)

        self.tbl = QTableWidget(0, 3)
        self.tbl.setHorizontalHeaderLabels(["Produkt", "Ilość", "Źródło"])
        self.tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setMinimumSectionSize(44)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setColumnWidth(0, 240)
        lay.addWidget(self.tbl, 1)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        lay.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        btns.addStretch()
        ok_b = QPushButton("Zapisz zamówienie")
        ok_b.setObjectName("success")
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        btns.addStretch()
        lay.addLayout(btns)
        self._refresh_tbl()

    def _update_cust_link(self):
        if self.selected_customer_id:
            row = self.db.c.execute("SELECT name, card FROM customers WHERE id=?", (self.selected_customer_id,)).fetchone()
            if row:
                self.cust_link_lbl.setText(f"Powiązany klient z bazy: {row['name']} ({row['card']})")
                return
        self.cust_link_lbl.setText("Brak powiązania z bazą klientów (dane wpisane ręcznie).")

    def _apply_customer(self, cu):
        self.selected_customer_id = cu["id"]
        self.cust_ed.setText(str(cu["name"] or ""))
        self.phone_ed.setText(str(cu["phone"] or ""))
        if "email" in cu.keys() and cu["email"]:
            self.email_ed.setText(str(cu["email"]))
        self._update_cust_link()

    def _pick_customer(self):
        dlg = CustomerPickerDialog(self, self.db)
        if dlg.exec() and dlg.selected_customer:
            self._apply_customer(dlg.selected_customer)

    def _clear_customer(self):
        self.selected_customer_id = None
        self.cust_ed.clear()
        self.phone_ed.clear()
        self.email_ed.clear()
        self._update_cust_link()

    def _clear_sugg(self):
        while self.sugg_lay.count():
            item = self.sugg_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _refresh_sugg(self):
        self._clear_sugg()
        q = self.prod_ed.text().strip()
        if not q:
            return
        for r in self.db.search_products(q)[:4]:
            b = QPushButton(f"+ {r['name']}   |   {fmt(r['price'])}   (stan: {r['stock']})")
            b.clicked.connect(lambda _=False, row=r: self._add_item(row["id"], row["name"]))
            self.sugg_lay.addWidget(b)

    def _add_item(self, pid=None, pname=None):
        name = (pname if pname is not None else self.prod_ed.text()).strip()
        if not name:
            return
        try:
            q = max(1, int(self.qty_ed.text().strip() or "1"))
        except ValueError:
            self.err_lbl.setText("Ilość musi być liczbą całkowitą >= 1.")
            return
        for it in self.order_items:
            if (pid and it["product_id"] == pid) or (not pid and it["product_name"].lower() == name.lower()):
                it["qty"] += q
                break
        else:
            self.order_items.append({"product_id": pid, "product_name": name, "qty": q})
        self.prod_ed.clear()
        self.qty_ed.setText("1")
        self._clear_sugg()
        self._refresh_tbl()

    def _refresh_tbl(self):
        self.tbl.setRowCount(0)
        for it in self.order_items:
            r = self.tbl.rowCount()
            self.tbl.insertRow(r)
            self.tbl.setItem(r, 0, QTableWidgetItem(it["product_name"]))
            self.tbl.setItem(r, 1, QTableWidgetItem(str(it["qty"])))
            self.tbl.setItem(r, 2, QTableWidgetItem("Z bazy" if it["product_id"] else "Ręczne"))

    def _chg_qty(self, d: int):
        r = self.tbl.currentRow()
        if 0 <= r < len(self.order_items):
            self.order_items[r]["qty"] = max(1, self.order_items[r]["qty"] + d)
            self._refresh_tbl()
            self.tbl.selectRow(r)

    def _del_item(self):
        r = self.tbl.currentRow()
        if 0 <= r < len(self.order_items):
            del self.order_items[r]
            self._refresh_tbl()

    def _save(self):
        cn = self.cust_ed.text().strip()
        ph = self.phone_ed.text().strip()
        em = self.email_ed.text().strip()
        if not cn or not ph:
            self.err_lbl.setText("Uzupełnij: Klient i Telefon.")
            return
        if em and "@" not in em:
            self.err_lbl.setText("Podaj poprawny e-mail albo zostaw puste pole.")
            return
        if not self.order_items:
            self.err_lbl.setText("Dodaj co najmniej jedną pozycję.")
            return
        try:
            if self.existing:
                self.db.update_order(self.order_id, cn, ph, em, self.status_cb.currentText(), self.note_ed.text().strip(), self.order_items, self.selected_customer_id)
            else:
                oid = self.db.add_order(None, "", 1, self.selected_customer_id, cn, ph, self.note_ed.text().strip(), em, items=self.order_items)
                if self.status_cb.currentText() != "oczekuje":
                    self.db.update_order_status(oid, self.status_cb.currentText())
            self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))

    def receive_scan(self, code: str, qty: int = 1) -> tuple[bool, str]:
        val = (code or "").strip()
        if not val:
            return False, "Pusty kod"
        cu = self.db.find_customer_by_card(val)
        if cu:
            self._apply_customer(cu)
            return True, f"Klient zamówienia: {cu['name']}"
        p = self.db.find_product(val)
        if not p:
            rows = self.db.search_products(val)
            p = rows[0] if len(rows) == 1 else None
        if p:
            self.qty_ed.setText(str(max(1, int(qty or 1))))
            self._add_item(p["id"], p["name"])
            return True, f"Dodano do zamówienia: {p['name']} x{max(1, int(qty or 1))}"
        return False, f"Nie znaleziono produktu: {val}"


class CashOpDialog(QDialog):
    """Formularz operacji kasowej KP (wpłata / zaliczka do zamówienia) lub KW (wypłata)."""

    def __init__(self, parent, db: DB, kind: str = "KP", actor: str = "", role: str = "", order_id: int | None = None):
        super().__init__(parent)
        self.db = db
        self.kind = "KW" if kind.upper() == "KW" else "KP"
        self.actor = actor
        self.role = role
        self.saved_op_id: int | None = None
        self.setWindowTitle(f"Operacja kasowa - {'Wpłata KP (w tym zaliczka)' if self.kind == 'KP' else 'Wypłata KW'}")
        self.setWindowIcon(module_icon("sales"))
        self.resize(480, 320)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        hdr = QLabel("Kasa Przyjmie (KP)" if self.kind == "KP" else "Kasa Wyda (KW)")
        hdr.setObjectName("success" if self.kind == "KP" else "danger")
        hdr.setStyleSheet("font-size:18px;font-weight:800;")
        lay.addWidget(hdr)

        form = QFormLayout()
        form.setSpacing(8)
        self.amount_ed = QLineEdit()
        self.amount_ed.setPlaceholderText("np. 200,00")
        form.addRow("Kwota (zł) *:", self.amount_ed)

        self.reason_ed = QLineEdit()
        self.reason_ed.setPlaceholderText("np. Zaliczka do zamówienia" if self.kind == "KP" else "np. Odprowadzenie gotówki do banku")
        form.addRow("Tytułem / powód *:", self.reason_ed)

        self.order_cb = QComboBox()
        self.order_cb.addItem("(brak - zwykła operacja kasowa)", None)
        if self.kind == "KP":
            for o in self.db.orders_list(""):
                if o["status"] in ("anulowane", "zakończone/rozliczone", "odebrane"):
                    continue
                dep = self.db.order_deposit_total(int(o["id"]))
                dep_txt = f" [zal.: {fmt(dep)}]" if dep else ""
                self.order_cb.addItem(f"#{o['id']} • {o['customer_name']} • {o['product_name'][:32]}{dep_txt}", int(o["id"]))
            if order_id is not None:
                idx = self.order_cb.findData(int(order_id))
                if idx >= 0:
                    self.order_cb.setCurrentIndex(idx)
                    if not self.reason_ed.text():
                        self.reason_ed.setText(f"Zaliczka do zamówienia #{order_id}")
            form.addRow("Powiązane zamówienie:", self.order_cb)

        self.print_cb = QCheckBox("Otwórz dowód KP/KW do druku po zapisaniu")
        self.print_cb.setChecked(True)
        lay.addLayout(form)
        lay.addWidget(self.print_cb)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setWordWrap(True)
        lay.addWidget(self.err_lbl)
        lay.addStretch()

        btns = QHBoxLayout()
        btns.addStretch()
        ok_b = QPushButton(f"Zapisz {self.kind}")
        ok_b.setObjectName("success" if self.kind == "KP" else "danger")
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        lay.addLayout(btns)
        self.amount_ed.setFocus()

    def _save(self):
        raw = self.amount_ed.text().strip().replace(" ", "").replace(",", ".")
        try:
            amt = int(round(float(raw) * 100))
        except ValueError:
            self.err_lbl.setText("Podaj poprawną kwotę (np. 150,00).")
            return
        if amt <= 0:
            self.err_lbl.setText("Kwota musi być większa od 0.")
            return
        reason = self.reason_ed.text().strip()
        if not reason:
            self.err_lbl.setText("Podaj powód / tytuł operacji.")
            return
        oid = self.order_cb.currentData() if self.kind == "KP" else None
        try:
            op_id = self.db.add_cash_op(self.kind, amt, reason, actor=self.actor, role=self.role, order_id=oid)
            self.saved_op_id = op_id
            if self.print_cb.isChecked():
                from rtvpos.shift_report import open_cash_op_print
                open_cash_op_print(self.db, op_id)
            self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))


class ShiftDialog(QDialog):
    """Panel zarządzania zmianą kasową, operacjami KP/KW oraz raportami X/Z."""

    def __init__(self, parent, db: DB, actor: str, role: str, require_manager_cb):
        super().__init__(parent)
        self.db = db
        self.actor = actor
        self.role = role
        self._require_manager = require_manager_cb
        self.setWindowTitle("Zmiana kasowa i raporty X / Z")
        self.setWindowIcon(module_icon("sales"))
        self.resize(860, 620)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("font-size:15px;font-weight:800;")
        lay.addWidget(self.status_lbl)

        self.sum_lbl = QLabel("")
        self.sum_lbl.setWordWrap(True)
        self.sum_lbl.setStyleSheet("font-size:13px;padding:10px;border:1px solid #334155;border-radius:8px;")
        lay.addWidget(self.sum_lbl)

        btns = QHBoxLayout()
        self.open_b = QPushButton("Otwórz zmianę")
        self.open_b.setObjectName("success")
        self.open_b.clicked.connect(self._open_shift)
        self.kp_b = QPushButton("Wpłata KP (zaliczka)")
        self.kp_b.setObjectName("primary")
        self.kp_b.clicked.connect(lambda: self._cash_op("KP"))
        self.kw_b = QPushButton("Wypłata KW")
        self.kw_b.setObjectName("danger")
        self.kw_b.clicked.connect(lambda: self._cash_op("KW"))
        self.rx_b = QPushButton("Raport X (podgląd)")
        self.rx_b.clicked.connect(self._print_x)
        self.rz_b = QPushButton("Zamknij zmianę (Raport Z)")
        self.rz_b.setObjectName("accentBtn")
        self.rz_b.clicked.connect(self._close_shift)
        for b in (self.open_b, self.kp_b, self.kw_b, self.rx_b, self.rz_b):
            btns.addWidget(b)
        lay.addLayout(btns)

        lay.addWidget(QLabel("Operacje KP / KW bieżącej zmiany (lub ostatnie):"))
        self.ops_tbl = QTableWidget(0, 6)
        self.ops_tbl.setHorizontalHeaderLabels(["Dok.", "Data", "Tytułem", "Zam.", "Wystawił", "Kwota"])
        self.ops_tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.ops_tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.ops_tbl.verticalHeader().setVisible(False)
        self.ops_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.ops_tbl.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.ops_tbl, 1)

        sh_row = QHBoxLayout()
        sh_row.addWidget(QLabel("Historia zmian (Raporty Z):"))
        sh_row.addStretch()
        reprint_b = QPushButton("Drukuj wybrany raport Z")
        reprint_b.clicked.connect(self._reprint_selected_z)
        sh_row.addWidget(reprint_b)
        lay.addLayout(sh_row)

        self.sh_tbl = QTableWidget(0, 7)
        self.sh_tbl.setHorizontalHeaderLabels(["#", "Otwarto", "Zamknięto", "Status", "Oczekiwana", "Policzona", "Różnica"])
        self.sh_tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.sh_tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.sh_tbl.verticalHeader().setVisible(False)
        self.sh_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.sh_tbl.horizontalHeader().setStretchLastSection(True)
        lay.addWidget(self.sh_tbl, 1)

        foot = QHBoxLayout()
        foot.addStretch()
        cl = QPushButton("Zamknij (Esc)")
        cl.clicked.connect(self.accept)
        foot.addWidget(cl)
        lay.addLayout(foot)

        self.refresh()

    def refresh(self):
        sh = self.db.current_shift()
        if sh:
            s = self.db.shift_summary(int(sh["id"]))
            self.status_lbl.setText(f"OTWARTA ZMIANA #{sh['id']}  •  Otwarto: {sh['opened_at'].replace('T', ' ')} ({sh['opened_by'] or '-'})")
            self.status_lbl.setObjectName("success")
            self.sum_lbl.setText(
                f"Pogotowie: {fmt(int(sh['opening_float'] or 0))}   |   "
                f"Transakcji: {s['sales_count']} ({fmt(s['sales_total'])})   |   "
                f"Sprzedaż got.: {fmt(s['cash_sales'])}\n"
                f"KP: +{fmt(s['kp_total'])}   |   "
                f"KW: -{fmt(s['kw_total'])}   |   "
                f"Zwroty: -{fmt(s['returns_total'])}   |   "
                f"Oczekiwana gotówka w szufladzie: {fmt(s['expected_cash'])}"
            )
            self.open_b.setEnabled(False)
            self.rx_b.setEnabled(True)
            self.rz_b.setEnabled(True)
            ops = s["ops"]
        else:
            self.status_lbl.setText("Brak otwartej zmiany kasowej.")
            self.status_lbl.setObjectName("warn")
            self.sum_lbl.setText("Otwórz zmianę, aby rejestrować raporty X/Z oraz stan szuflady. (Wpłatę KP możesz dodać również poza zmianą.)")
            self.open_b.setEnabled(True)
            self.rx_b.setEnabled(False)
            self.rz_b.setEnabled(False)
            ops = [dict(o) for o in self.db.cash_ops_list(limit=30)]

        self.status_lbl.style().unpolish(self.status_lbl)
        self.status_lbl.style().polish(self.status_lbl)

        self.ops_tbl.setRowCount(0)
        for op in ops:
            r = self.ops_tbl.rowCount()
            self.ops_tbl.insertRow(r)
            sign = "+" if op["kind"] == "KP" else "-"
            self.ops_tbl.setItem(r, 0, QTableWidgetItem(f"{op['kind']} #{op['id']}"))
            self.ops_tbl.setItem(r, 1, QTableWidgetItem(op["ts"].replace("T", " ")))
            self.ops_tbl.setItem(r, 2, QTableWidgetItem(op["reason"] or "-"))
            self.ops_tbl.setItem(r, 3, QTableWidgetItem(f"#{op['order_id']}" if op.get("order_id") else "-"))
            self.ops_tbl.setItem(r, 4, QTableWidgetItem(op["actor"] or "-"))
            it = QTableWidgetItem(f"{sign}{fmt(int(op['amount'] or 0))}")
            it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.ops_tbl.setItem(r, 5, it)

        self.sh_tbl.setRowCount(0)
        for row_s in self.db.shifts_list(50):
            r = self.sh_tbl.rowCount()
            self.sh_tbl.insertRow(r)
            it0 = QTableWidgetItem(str(row_s["id"]))
            it0.setData(Qt.UserRole, int(row_s["id"]))
            self.sh_tbl.setItem(r, 0, it0)
            self.sh_tbl.setItem(r, 1, QTableWidgetItem(row_s["opened_at"].replace("T", " ")))
            self.sh_tbl.setItem(r, 2, QTableWidgetItem(row_s["closed_at"].replace("T", " ") if row_s["closed_at"] else "-"))
            self.sh_tbl.setItem(r, 3, QTableWidgetItem("Otwarta" if row_s["status"] == "open" else "Zamknięta"))
            for ci, val in ((4, row_s["expected_cash"]), (5, row_s["counted_cash"]), (6, row_s["diff_cash"])):
                it = QTableWidgetItem(fmt(int(val or 0)) if row_s["status"] == "closed" else "-")
                it.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.sh_tbl.setItem(r, ci, it)

    def _open_shift(self):
        val, ok = QInputDialog.getDouble(self, "Otwarcie zmiany", "Pogotowie kasowe w szufladzie (zł):", 0.0, 0.0, 100000.0, 2)
        if not ok:
            return
        self.db.open_shift(int(round(val * 100)), actor=self.actor)
        self.refresh()

    def _cash_op(self, kind: str):
        if kind == "KW" and not self._require_manager(self):
            return
        dlg = CashOpDialog(self, self.db, kind=kind, actor=self.actor, role=self.role)
        if dlg.exec():
            self.refresh()

    def _print_x(self):
        sh = self.db.current_shift()
        if not sh:
            return
        from rtvpos.shift_report import open_shift_report_print
        open_shift_report_print(self.db, int(sh["id"]), "X")

    def _close_shift(self):
        sh = self.db.current_shift()
        if not sh:
            return
        if not self._require_manager(self):
            return
        s = self.db.shift_summary(int(sh["id"]))
        exp_pln = s["expected_cash"] / 100.0
        counted, ok = QInputDialog.getDouble(
            self,
            "Zamknięcie zmiany (Raport Z)",
            f"Oczekiwana gotówka: {fmt(s['expected_cash'])}\nPodaj policzoną gotówkę w szufladzie (zł):",
            exp_pln,
            0.0,
            500000.0,
            2,
        )
        if not ok:
            return
        self.db.close_shift(int(sh["id"]), int(round(counted * 100)), actor=self.actor)
        from rtvpos.shift_report import open_shift_report_print
        open_shift_report_print(self.db, int(sh["id"]), "Z")
        self.refresh()

    def _reprint_selected_z(self):
        r = self.sh_tbl.currentRow()
        if r < 0:
            return
        it = self.sh_tbl.item(r, 0)
        if not it:
            return
        sid = it.data(Qt.UserRole)
        if sid:
            from rtvpos.shift_report import open_shift_report_print
            sh = self.db.get_shift(int(sid))
            rtype = "Z" if sh and sh["status"] == "closed" else "X"
            open_shift_report_print(self.db, int(sid), rtype)


class ParkedCartsDialog(QDialog):
    """Lista trwałych odłożonych koszyków zapisanych w bazie SQLite."""

    def __init__(self, parent, db: DB):
        super().__init__(parent)
        self.db = db
        self.restore_id: int | None = None
        self.setWindowTitle("Odłożone koszyki")
        self.setWindowIcon(module_icon("sale"))
        self.resize(760, 420)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["#", "Data", "Etykieta", "Klient", "Pozycji", "Suma"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.doubleClicked.connect(self._restore)
        lay.addWidget(self.tbl, 1)

        btns = QHBoxLayout()
        del_b = QPushButton("Usuń zaznaczony")
        del_b.setObjectName("danger")
        del_b.clicked.connect(self._delete)
        btns.addWidget(del_b)
        btns.addStretch()
        res_b = QPushButton("Przywróć koszyk")
        res_b.setObjectName("success")
        res_b.clicked.connect(self._restore)
        ca_b = QPushButton("Zamknij (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(res_b)
        btns.addWidget(ca_b)
        lay.addLayout(btns)

        self.refresh()

    def refresh(self):
        self.tbl.setRowCount(0)
        for row in self.db.parked_carts_list():
            r = self.tbl.rowCount()
            self.tbl.insertRow(r)
            it0 = QTableWidgetItem(str(row["id"]))
            it0.setData(Qt.UserRole, int(row["id"]))
            self.tbl.setItem(r, 0, it0)
            self.tbl.setItem(r, 1, QTableWidgetItem(row["ts"].replace("T", " ")))
            self.tbl.setItem(r, 2, QTableWidgetItem(row["label"] or "-"))
            self.tbl.setItem(r, 3, QTableWidgetItem(row["customer_name"] or "-"))
            it_cnt = QTableWidgetItem(str(row["items_count"]))
            it_cnt.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 4, it_cnt)
            it_tot = QTableWidgetItem(fmt(int(row["total"] or 0)))
            it_tot.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 5, it_tot)

        if self.tbl.rowCount() > 0:
            self.tbl.selectRow(0)

    def _sel_id(self) -> int | None:
        r = self.tbl.currentRow()
        if r < 0 and self.tbl.rowCount() > 0:
            r = 0
        if r < 0:
            return None
        it = self.tbl.item(r, 0)
        return int(it.data(Qt.UserRole)) if it else None

    def _restore(self):
        pid = self._sel_id()
        if pid is None:
            QMessageBox.information(self, "Odłożone koszyki", "Brak odłożonych koszyków do przywrócenia.")
            return
        self.restore_id = pid
        self.accept()

    def _delete(self):
        pid = self._sel_id()
        if pid is not None and QMessageBox.question(self, "Usuń koszyk", "Usunąć odłożony koszyk?") == QMessageBox.Yes:
            self.db.parked_cart_delete(pid)
            self.refresh()


class FirstRunWizard(QDialog):
    """3-krokowy kreator pierwszego uruchomienia AmperePOS."""

    def __init__(self, parent, db: DB):
        super().__init__(parent)
        self.db = db
        self.loaded_demo = False
        self.chosen_theme = db.get_setting("theme", "dark")
        self.setWindowTitle("AmperePOS - Kreator pierwszego uruchomienia")
        self.setWindowIcon(module_icon("home"))
        self.resize(620, 440)
        self.setModal(True)

        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        hdr = QLabel("Witamy w AmperePOS!")
        hdr.setObjectName("accent")
        hdr.setStyleSheet("font-size:20px;font-weight:800;")
        lay.addWidget(hdr)

        self.step_lbl = QLabel("Krok 1 z 3 - Dane firmy (sprzedawca)")
        self.step_lbl.setObjectName("muted")
        self.step_lbl.setStyleSheet("font-size:12px;font-weight:700;")
        lay.addWidget(self.step_lbl)

        self.stack = QStackedWidget()
        lay.addWidget(self.stack, 1)

        # Krok 1: Dane firmy
        p1 = QFrame()
        p1.setObjectName("card")
        f1 = QFormLayout(p1)
        f1.setContentsMargins(16, 16, 16, 16)
        f1.setSpacing(10)
        self.w_name = QLineEdit(db.get_setting("seller_name", "RTV Elektronik Sp. z o.o."))
        self.w_nip = QLineEdit(db.get_setting("seller_nip", ""))
        self.w_nip.setPlaceholderText("np. 123-456-78-90")
        self.w_addr = QLineEdit(db.get_setting("seller_address", ""))
        self.w_addr.setPlaceholderText("ul. Przykładowa 1, 00-001 Warszawa")
        f1.addRow("Nazwa firmy / sklepu *:", self.w_name)
        f1.addRow("NIP:", self.w_nip)
        f1.addRow("Adres:", self.w_addr)
        note1 = QLabel("Dane pojawią się na paragonach, fakturach VAT, korektach i raportach.")
        note1.setObjectName("muted")
        note1.setWordWrap(True)
        f1.addRow("", note1)
        self.stack.addWidget(p1)

        # Krok 2: Konta i motyw
        p2 = QFrame()
        p2.setObjectName("card")
        f2 = QFormLayout(p2)
        f2.setContentsMargins(16, 16, 16, 16)
        f2.setSpacing(10)
        self.w_admin_pin = QLineEdit()
        self.w_admin_pin.setEchoMode(QLineEdit.Password)
        self.w_admin_pin.setPlaceholderText("Zostaw puste, aby tymczasowo zostawić 1234")
        self.w_cashier_pin = QLineEdit()
        self.w_cashier_pin.setEchoMode(QLineEdit.Password)
        self.w_cashier_pin.setPlaceholderText("Zostaw puste, aby tymczasowo zostawić 0000")
        f2.addRow("Nowy PIN Menadżera (ADMIN):", self.w_admin_pin)
        f2.addRow("Nowy PIN Sprzedawcy (KASA1):", self.w_cashier_pin)
        seg_row, _, _, self._get_w_theme = _seg_group(
            ["Ciemny", "Jasny"],
            "Ciemny" if self.chosen_theme == "dark" else "Jasny",
        )
        f2.addRow("Domyślny motyw interfejsu:", seg_row)
        warn2 = QLabel("Ze względów bezpieczeństwa zalecamy ustawienie własnych 4-8 cyfrowych PIN-ów.")
        warn2.setObjectName("warn")
        warn2.setWordWrap(True)
        f2.addRow("", warn2)
        self.stack.addWidget(p2)

        # Krok 3: Baza startowa
        p3 = QFrame()
        p3.setObjectName("card")
        l3 = QVBoxLayout(p3)
        l3.setContentsMargins(16, 16, 16, 16)
        l3.setSpacing(10)
        l3.addWidget(QLabel("Wybierz zawartość startową bazy danych:"))
        self.w_demo_cb = QCheckBox("Załaduj przykładowe dane demo (produkty RTV i 2 klientów)")
        self.w_demo_cb.setChecked(False)
        l3.addWidget(self.w_demo_cb)
        from rtvpos.config import user_data_dir
        path_info = QLabel(
            f"Dane aplikacji (baza SQLite, backupy, certyfikaty skanera) są zapisywane w:\n{user_data_dir()}"
        )
        path_info.setObjectName("muted")
        path_info.setWordWrap(True)
        path_info.setStyleSheet("font-size:12px;")
        l3.addWidget(path_info)
        l3.addStretch()
        self.stack.addWidget(p3)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        self.err_lbl.setWordWrap(True)
        lay.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        self.back_b = QPushButton("← Wstecz")
        self.back_b.clicked.connect(self._prev)
        self.back_b.setEnabled(False)
        btns.addWidget(self.back_b)
        btns.addStretch()
        self.next_b = QPushButton("Dalej →")
        self.next_b.setObjectName("primary")
        self.next_b.clicked.connect(self._next)
        btns.addWidget(self.next_b)
        lay.addLayout(btns)

    def _update_nav(self):
        idx = self.stack.currentIndex()
        titles = [
            "Krok 1 z 3 - Dane firmy (sprzedawca)",
            "Krok 2 z 3 - Konta i motyw interfejsu",
            "Krok 3 z 3 - Baza startowa",
        ]
        self.step_lbl.setText(titles[idx])
        self.back_b.setEnabled(idx > 0)
        if idx == 2:
            self.next_b.setText("Zakończ konfigurację")
            self.next_b.setObjectName("success")
        else:
            self.next_b.setText("Dalej →")
            self.next_b.setObjectName("primary")
        self.next_b.style().unpolish(self.next_b)
        self.next_b.style().polish(self.next_b)

    def _prev(self):
        self.err_lbl.setText("")
        idx = self.stack.currentIndex()
        if idx > 0:
            self.stack.setCurrentIndex(idx - 1)
            self._update_nav()

    def _next(self):
        self.err_lbl.setText("")
        idx = self.stack.currentIndex()
        if idx == 0:
            if not self.w_name.text().strip():
                self.err_lbl.setText("Podaj nazwę firmy / sklepu.")
                return
            self.stack.setCurrentIndex(1)
            self._update_nav()
            return
        if idx == 1:
            ap = self.w_admin_pin.text().strip()
            cp = self.w_cashier_pin.text().strip()
            if ap and (not ap.isdigit() or not (4 <= len(ap) <= 8)):
                self.err_lbl.setText("PIN Menadżera musi zawierać 4-8 cyfr.")
                return
            if cp and (not cp.isdigit() or not (4 <= len(cp) <= 8)):
                self.err_lbl.setText("PIN Sprzedawcy musi zawierać 4-8 cyfr.")
                return
            self.stack.setCurrentIndex(2)
            self._update_nav()
            return
        # Krok 3: zapisz wszystko
        self.db.set_setting("seller_name", self.w_name.text().strip())
        self.db.set_setting("seller_nip", self.w_nip.text().strip())
        self.db.set_setting("seller_address", self.w_addr.text().strip())
        mode = "dark" if self._get_w_theme() == "Ciemny" else "light"
        self.chosen_theme = mode
        self.db.set_setting("theme", mode)

        ap = self.w_admin_pin.text().strip()
        cp = self.w_cashier_pin.text().strip()
        from rtvpos.db import hash_pin
        if ap:
            self.db.set_setting("admin_pin", ap)
            self.db.c.execute("UPDATE employees SET pin=? WHERE UPPER(login)='ADMIN'", (hash_pin(ap),))
        if cp:
            self.db.set_setting("cashier_pin", cp)
            self.db.c.execute("UPDATE employees SET pin=? WHERE UPPER(login)='KASA1'", (hash_pin(cp),))
        if self.w_demo_cb.isChecked():
            self.db.seed_demo()
            self.loaded_demo = True
        self.db.set_setting("setup_completed", "1")
        self.db.log_audit("KONFIGURACJA", "Zakończono kreator pierwszego uruchomienia", actor="ADMIN")
        self.db.c.commit()
        self.accept()


class DeliveryDialog(QDialog):
    """Tryb przyjęcia dostawy (+stan) współpracujący kontekstowo z mobilnym skanerem."""

    def __init__(self, parent, db: DB, actor: str = "", on_stock_change=None):
        super().__init__(parent)
        self.db = db
        self.actor = actor
        self._on_stock_change = on_stock_change
        self.entries: list[dict] = []
        self.setWindowTitle("Przyjęcie dostawy (tryb skanera)")
        self.setWindowIcon(module_icon("products"))
        self.resize(740, 480)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)

        info = QLabel("Skaner na telefonie automatycznie przełączył się w TRYB DOSTAWY (+stan na magazyn).\nMożesz skanować produkty telefonem lub dodawać je ręcznie poniżej.")
        info.setObjectName("accent")
        info.setWordWrap(True)
        lay.addWidget(info)

        row = QHBoxLayout()
        self.code_ed = QLineEdit()
        self.code_ed.setPlaceholderText("EAN / SKU / nazwa produktu...")
        self.code_ed.returnPressed.connect(self._manual_add)
        self.qty_sp = QSpinBox()
        self.qty_sp.setRange(1, 9999)
        self.qty_sp.setValue(1)
        self.qty_sp.setFixedWidth(74)
        add_b = QPushButton("+ Przyjmij na stan")
        add_b.setObjectName("success")
        add_b.clicked.connect(self._manual_add)
        row.addWidget(self.code_ed, 1)
        row.addWidget(QLabel("Ilość:"))
        row.addWidget(self.qty_sp)
        row.addWidget(add_b)
        lay.addLayout(row)

        self.tbl = QTableWidget(0, 4)
        self.tbl.setHorizontalHeaderLabels(["Produkt", "EAN / SKU", "Dodano", "Stan po przyjęciu"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setColumnWidth(0, 320)
        self.tbl.setColumnWidth(1, 140)
        self.tbl.setColumnWidth(2, 90)
        lay.addWidget(self.tbl, 1)

        self.sum_lbl = QLabel("Łącznie przyjęto: 0 operacji / 0 szt.")
        self.sum_lbl.setStyleSheet("font-weight:700;")
        lay.addWidget(self.sum_lbl)

        self.msg_lbl = QLabel("")
        self.msg_lbl.setObjectName("muted")
        lay.addWidget(self.msg_lbl)

        btns = QHBoxLayout()
        self.undo_b = QPushButton("↩ Cofnij ostatnie")
        self.undo_b.clicked.connect(self._undo_btn)
        self.undo_b.setEnabled(False)
        btns.addWidget(self.undo_b)
        btns.addStretch()
        cl_b = QPushButton("Zakończ przyjęcie (Esc)")
        cl_b.setObjectName("primary")
        cl_b.clicked.connect(self.accept)
        btns.addWidget(cl_b)
        lay.addLayout(btns)
        self.code_ed.setFocus()

    def _manual_add(self):
        code = self.code_ed.text().strip()
        if not code:
            return
        ok, msg = self.receive_scan(code, qty=self.qty_sp.value())
        self.msg_lbl.setText(msg)
        if ok:
            self.code_ed.clear()
            self.qty_sp.setValue(1)
        self.code_ed.setFocus()

    def _refresh(self):
        self.tbl.setRowCount(0)
        for e in reversed(self.entries):
            r = self.tbl.rowCount()
            self.tbl.insertRow(r)
            self.tbl.setItem(r, 0, QTableWidgetItem(e["name"]))
            self.tbl.setItem(r, 1, QTableWidgetItem(e["code"]))
            it_q = QTableWidgetItem(f"+{e['qty']}")
            it_q.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 2, it_q)
            it_s = QTableWidgetItem(str(e["new_stock"]))
            it_s.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 3, it_s)
        total_qty = sum(e["qty"] for e in self.entries)
        self.sum_lbl.setText(f"Łącznie przyjęto: {len(self.entries)} operacji / {total_qty} szt.")
        self.undo_b.setEnabled(bool(self.entries))

    def receive_scan(self, code: str, qty: int = 1) -> tuple[bool, str]:
        val = (code or "").strip()
        if not val:
            return False, "Pusty kod."
        q = max(1, int(qty or 1))
        p = self.db.find_product(val)
        if not p:
            rows = self.db.search_products(val)
            p = rows[0] if len(rows) == 1 else None
        if not p:
            self.msg_lbl.setText(f"Nie znaleziono produktu: {val}")
            return False, f"Nie znaleziono produktu: {val}"
        self.db.adjust_stock(p["id"], q)
        new_stock = int(self.db.c.execute("SELECT stock FROM products WHERE id=?", (p["id"],)).fetchone()[0])
        self.db.log_audit("DOSTAWA_SKANER", f"+{q} szt. -> {p['name']} (stan: {new_stock})", actor=self.actor)
        self.entries.append({
            "product_id": p["id"],
            "name": p["name"],
            "code": (p["ean"] or p["sku"] or val),
            "qty": q,
            "new_stock": new_stock,
        })
        self._refresh()
        msg = f"Przyjęto +{q} szt.: {p['name']} (stan: {new_stock})"
        self.msg_lbl.setText(msg)
        if self._on_stock_change:
            self._on_stock_change()
        return True, msg

    def undo_last(self, code: str = "", qty: int | None = None) -> tuple[bool, str]:
        if not self.entries:
            return False, "Brak wpisów do cofnięcia."
        e = self.entries.pop()
        q = int(e["qty"])
        self.db.adjust_stock(e["product_id"], -q)
        new_stock = int(self.db.c.execute("SELECT stock FROM products WHERE id=?", (e["product_id"],)).fetchone()[0])
        self.db.log_audit("DOSTAWA_COFN", f"-{q} szt. -> {e['name']} (stan: {new_stock})", actor=self.actor)
        self._refresh()
        msg = f"Cofnięto -{q} szt.: {e['name']} (stan: {new_stock})"
        self.msg_lbl.setText(msg)
        if self._on_stock_change:
            self._on_stock_change()
        return True, msg

    def _undo_btn(self):
        self.undo_last()


class StockMovementsDialog(QDialog):
    """Historia ruchów magazynowych (PZ, korekty, dostawy skanerem, import CSV)."""

    def __init__(self, parent, db: DB, product_id: int | None = None):
        super().__init__(parent)
        self.db = db
        self.product_id = product_id
        self.setWindowTitle("Historia ruchów magazynowych")
        self.setWindowIcon(module_icon("products"))
        self.resize(820, 480)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        top = QHBoxLayout()
        self.flt_cb = QComboBox()
        self.flt_cb.addItem("Wszystkie produkty", None)
        for p in self.db.search_products(""):
            self.flt_cb.addItem(f"{p['name']} (stan: {p['stock']})", int(p["id"]))
        if product_id is not None:
            idx = self.flt_cb.findData(int(product_id))
            if idx >= 0:
                self.flt_cb.setCurrentIndex(idx)
        self.flt_cb.currentIndexChanged.connect(self.refresh)
        top.addWidget(QLabel("Filtr:"))
        top.addWidget(self.flt_cb, 1)
        lay.addLayout(top)

        self.tbl = QTableWidget(0, 6)
        self.tbl.setHorizontalHeaderLabels(["Data", "Produkt", "Zmiana", "Stan po", "Powód / dokument", "Użytkownik"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setColumnWidth(0, 140)
        self.tbl.setColumnWidth(1, 220)
        self.tbl.setColumnWidth(2, 75)
        self.tbl.setColumnWidth(3, 75)
        lay.addWidget(self.tbl, 1)

        btns = QHBoxLayout()
        btns.addStretch()
        cl = QPushButton("Zamknij (Esc)")
        cl.clicked.connect(self.accept)
        btns.addWidget(cl)
        lay.addLayout(btns)
        self.refresh()

    def refresh(self):
        pid = self.flt_cb.currentData()
        self.tbl.setRowCount(0)
        for r in self.db.stock_movements_list(product_id=pid, limit=300):
            row = self.tbl.rowCount()
            self.tbl.insertRow(row)
            d = int(r["delta"] or 0)
            self.tbl.setItem(row, 0, QTableWidgetItem(str(r["ts"] or "").replace("T", " ")))
            self.tbl.setItem(row, 1, QTableWidgetItem(str(r["product_name"] or "")))
            it_d = QTableWidgetItem(f"+{d}" if d > 0 else str(d))
            it_d.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(row, 2, it_d)
            it_s = QTableWidgetItem(str(r["new_stock"]))
            it_s.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(row, 3, it_s)
            self.tbl.setItem(row, 4, QTableWidgetItem(str(r["reason"] or "-")))
            self.tbl.setItem(row, 5, QTableWidgetItem(str(r["actor"] or "-")))


class PzDialog(QDialog):
    """Kreator dokumentu przyjęcia zewnętrznego (PZ) z historią i wydrukiem A4."""

    def __init__(self, parent, db: DB, actor: str = ""):
        super().__init__(parent)
        self.db = db
        self.actor = actor
        self.pz_items_list: list[dict] = []
        self.saved_pz_id: int | None = None
        self.setWindowTitle("Dokument przyjęcia zewnętrznego (PZ)")
        self.setWindowIcon(module_icon("products"))
        self.resize(820, 560)

        lay = QVBoxLayout(self)
        lay.setSpacing(8)

        form = QFormLayout()
        self.supplier_ed = QLineEdit()
        self.supplier_ed.setPlaceholderText("np. Hurtownia RTV Sp. z o.o.")
        self.inv_ref_ed = QLineEdit()
        self.inv_ref_ed.setPlaceholderText("np. FZ/2026/123 (opcjonalnie)")
        self.note_ed = QLineEdit()
        self.note_ed.setPlaceholderText("Uwagi do dostawy (opcjonalnie)")
        form.addRow("Dostawca:", self.supplier_ed)
        form.addRow("Nr faktury dostawcy:", self.inv_ref_ed)
        form.addRow("Uwagi:", self.note_ed)
        lay.addLayout(form)

        add_row = QHBoxLayout()
        self.prod_cb = QComboBox()
        for p in self.db.search_products(""):
            self.prod_cb.addItem(f"{p['name']} [stan: {p['stock']}]", dict(p))
        self.qty_sp = QSpinBox()
        self.qty_sp.setRange(1, 9999)
        self.qty_sp.setValue(1)
        self.qty_sp.setFixedWidth(74)
        self.cost_ed = QLineEdit("0,00")
        self.cost_ed.setFixedWidth(96)
        self.cost_ed.setPlaceholderText("Cena zakupu")
        add_b = QPushButton("+ Dodaj pozycję")
        add_b.setObjectName("primary")
        add_b.clicked.connect(self._add_line)
        add_row.addWidget(self.prod_cb, 1)
        add_row.addWidget(QLabel("Il.:"))
        add_row.addWidget(self.qty_sp)
        add_row.addWidget(QLabel("Cena zak.:"))
        add_row.addWidget(self.cost_ed)
        add_row.addWidget(add_b)
        lay.addLayout(add_row)

        self.tbl = QTableWidget(0, 4)
        self.tbl.setHorizontalHeaderLabels(["Produkt", "Ilość", "Cena zakupu", "Wartość"])
        self.tbl.setEditTriggers(QTableWidget.NoEditTriggers)
        self.tbl.setSelectionBehavior(QTableWidget.SelectRows)
        self.tbl.verticalHeader().setVisible(False)
        self.tbl.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.tbl.horizontalHeader().setStretchLastSection(True)
        self.tbl.setColumnWidth(0, 380)
        lay.addWidget(self.tbl, 1)

        self.tot_lbl = QLabel("Razem wartość PZ: 0,00 zł")
        self.tot_lbl.setStyleSheet("font-size:14px;font-weight:800;")
        lay.addWidget(self.tot_lbl)

        self.print_cb = QCheckBox("Otwórz dokument PZ do druku / PDF po zapisaniu")
        self.print_cb.setChecked(True)
        lay.addWidget(self.print_cb)

        self.err_lbl = QLabel("")
        self.err_lbl.setObjectName("danger")
        lay.addWidget(self.err_lbl)

        btns = QHBoxLayout()
        rm_b = QPushButton("Usuń poz.")
        rm_b.clicked.connect(self._rm_line)
        hist_b = QPushButton("Drukuj ostatnie PZ")
        hist_b.clicked.connect(self._print_last_pz)
        btns.addWidget(rm_b)
        btns.addWidget(hist_b)
        btns.addStretch()
        ok_b = QPushButton("Zapisz PZ i przyjmij na stan")
        ok_b.setObjectName("success")
        ok_b.clicked.connect(self._save)
        ca_b = QPushButton("Anuluj (Esc)")
        ca_b.clicked.connect(self.reject)
        btns.addWidget(ok_b)
        btns.addWidget(ca_b)
        lay.addLayout(btns)

    def _add_line(self):
        p = self.prod_cb.currentData()
        if not p:
            return
        try:
            cost = parse_money(self.cost_ed.text().strip() or "0")
        except Exception:
            self.err_lbl.setText("Podaj poprawną cenę zakupu (np. 120,00).")
            return
        self.err_lbl.setText("")
        qty = self.qty_sp.value()
        for it in self.pz_items_list:
            if it["product_id"] == p["id"] and it["unit_cost"] == cost:
                it["qty"] += qty
                break
        else:
            self.pz_items_list.append({
                "product_id": p["id"],
                "product_name": p["name"],
                "qty": qty,
                "unit_cost": cost,
            })
        self._refresh()

    def _rm_line(self):
        r = self.tbl.currentRow()
        if 0 <= r < len(self.pz_items_list):
            del self.pz_items_list[r]
            self._refresh()

    def _refresh(self):
        self.tbl.setRowCount(0)
        total = 0
        for it in self.pz_items_list:
            r = self.tbl.rowCount()
            self.tbl.insertRow(r)
            lc = it["qty"] * it["unit_cost"]
            total += lc
            self.tbl.setItem(r, 0, QTableWidgetItem(it["product_name"]))
            iq = QTableWidgetItem(str(it["qty"]))
            iq.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 1, iq)
            iu = QTableWidgetItem(fmt(it["unit_cost"]))
            iu.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 2, iu)
            il = QTableWidgetItem(fmt(lc))
            il.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
            self.tbl.setItem(r, 3, il)
        self.tot_lbl.setText(f"Razem wartość PZ: {fmt(total)}")

    def _print_last_pz(self):
        rows = self.db.pz_list(1)
        if not rows:
            QMessageBox.information(self, "Dokumenty PZ", "Nie wystawiono jeszcze żadnego dokumentu PZ.")
            return
        from rtvpos.shelf_labels import open_pz_print
        open_pz_print(self.db, int(rows[0]["id"]))

    def _save(self):
        if not self.pz_items_list:
            self.err_lbl.setText("Dodaj co najmniej jedną pozycję do dokumentu PZ.")
            return
        try:
            pz_id = self.db.create_pz(
                self.supplier_ed.text(),
                self.inv_ref_ed.text(),
                self.pz_items_list,
                actor=self.actor,
                note=self.note_ed.text(),
            )
            self.saved_pz_id = pz_id
            if self.print_cb.isChecked():
                from rtvpos.shelf_labels import open_pz_print
                open_pz_print(self.db, pz_id)
            self.accept()
        except Exception as e:
            self.err_lbl.setText(str(e))
