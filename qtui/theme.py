"""Nowoczesne motywy QSS (ciemny i jasny) dla AmperePOS (PySide6)."""
from __future__ import annotations
from PySide6.QtGui import QColor, QPalette

DARK_QSS = """
QWidget {
    background-color: #090d16;
    color: #f1f5f9;
    font-family: "Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog, QMessageBox {
    background-color: #090d16;
}
QFrame#card, QFrame#kpiCard, QFrame#lockCard, QFrame#summaryCard {
    background-color: #111827;
    border: 1px solid #243247;
    border-radius: 14px;
}
QFrame#topBar {
    background-color: #0d1526;
    border-bottom: 1px solid #1e293b;
}
QFrame#logoBadge {
    background-color: #162032;
    border: 1px solid #38bdf8;
    border-radius: 10px;
}
QFrame#lockPill {
    background-color: #3b1d06;
    border: 1px solid #92400e;
    border-radius: 14px;
}
QFrame#totalBox {
    background-color: #052e16;
    border: 2px solid #16a34a;
    border-radius: 12px;
}
QLabel {
    background-color: transparent;
    color: #f1f5f9;
}
QLabel#muted {
    color: #94a3b8;
}
QLabel#accent {
    color: #38bdf8;
}
QLabel#success {
    color: #4ade80;
}
QLabel#danger {
    color: #f87171;
}
QLabel#warn {
    color: #fbbf24;
}
QLabel#totalHeader {
    color: #86efac;
}
QLabel#totalAmount {
    color: #4ade80;
}
QLabel#roleBadgeManager {
    background-color: #052e16;
    color: #4ade80;
    border: 1px solid #16a34a;
    border-radius: 8px;
    padding: 2px 12px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#roleBadgeStaff {
    background-color: #162032;
    color: #38bdf8;
    border: 1px solid #243247;
    border-radius: 8px;
    padding: 2px 12px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#sectionTitle {
    color: #38bdf8;
    font-size: 15px;
    font-weight: 700;
}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {
    background-color: #0b1120;
    color: #f8fafc;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    background-color: #0f172a;
    color: #64748b;
    border-color: #1e293b;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #38bdf8;
}
QComboBox {
    padding-right: 30px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 28px;
    border-left: 1px solid #334155;
    border-top-right-radius: 8px;
    border-bottom-right-radius: 8px;
    background-color: #162032;
}
QComboBox::down-arrow {
    width: 0;
    height: 0;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #cbd5e1;
}
QComboBox QAbstractItemView {
    background-color: #111827;
    color: #f8fafc;
    border: 1px solid #334155;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
}
QPushButton {
    background-color: #1e293b;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #334155;
    border-color: #475569;
}
QPushButton:pressed {
    background-color: #0f172a;
}
QPushButton:disabled {
    background-color: #111827;
    color: #64748b;
    border-color: #1e293b;
}
QPushButton#primary {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #0ea5e9;
}
QPushButton#primary:hover {
    background-color: #0369a1;
}
QPushButton#success {
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #22c55e;
}
QPushButton#success:hover {
    background-color: #15803d;
}
QPushButton#danger {
    background-color: #7f1d1d;
    color: #fee2e2;
    border: 1px solid #991b1b;
}
QPushButton#danger:hover {
    background-color: #b91c1c;
}
QPushButton#accentBtn {
    background-color: #38bdf8;
    color: #090d16;
    border: 1px solid #7dd3fc;
    font-weight: 700;
}
QPushButton#accentBtn:hover {
    background-color: #0ea5e9;
}
QPushButton#tile {
    background-color: #162032;
    color: #f8fafc;
    border: 1px solid #243247;
    border-radius: 16px;
    padding: 18px;
    font-size: 15px;
    font-weight: 700;
}
QPushButton#tile:hover {
    background-color: #1e3a5f;
    border-color: #38bdf8;
}
QPushButton#tileSale {
    background-color: #052e16;
    color: #f0fdf4;
    border: 1px solid #16a34a;
    border-radius: 16px;
    padding: 18px;
    font-size: 15px;
    font-weight: 700;
}
QPushButton#tileSale:hover {
    background-color: #14532d;
    border-color: #4ade80;
}
QPushButton#seg {
    background-color: #1e293b;
    color: #cbd5e1;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 6px 12px;
}
QPushButton#seg:hover {
    background-color: #334155;
}
QPushButton#seg:checked {
    background-color: #0284c7;
    color: #ffffff;
    border-color: #38bdf8;
}
QTableWidget, QListWidget {
    background-color: #0b1120;
    color: #f8fafc;
    gridline-color: #1e293b;
    border: 1px solid #243247;
    border-radius: 10px;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
    alternate-background-color: #0f172a;
}
QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #0284c7;
    color: #ffffff;
}
QTableCornerButton::section {
    background-color: #162032;
    border: none;
    border-bottom: 1px solid #243247;
}
QHeaderView::section {
    background-color: #162032;
    color: #cbd5e1;
    border: none;
    border-bottom: 1px solid #243247;
    padding: 8px 10px;
    font-weight: 700;
}
QCheckBox, QRadioButton {
    spacing: 8px;
    background-color: transparent;
    color: #f1f5f9;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #64748b;
    border-radius: 4px;
    background-color: #0b1120;
}
QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
}
QGroupBox {
    border: 1px solid #243247;
    border-radius: 10px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: 700;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: #38bdf8;
}
QMenu {
    background-color: #111827;
    color: #f1f5f9;
    border: 1px solid #334155;
    padding: 4px;
}
QMenu::item:selected {
    background-color: #0284c7;
    color: #ffffff;
}
QToolTip {
    background-color: #1e293b;
    color: #f8fafc;
    border: 1px solid #334155;
    padding: 5px 8px;
    border-radius: 6px;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: #0b1120;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #475569;
}
QScrollBar:horizontal {
    background: #0b1120;
    height: 10px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #334155;
    border-radius: 5px;
    min-width: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0;
    width: 0;
}
"""

LIGHT_QSS = """
QWidget {
    background-color: #f1f5f9;
    color: #0f172a;
    font-family: "Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QMainWindow, QDialog, QMessageBox {
    background-color: #f1f5f9;
}
QFrame#card, QFrame#kpiCard, QFrame#lockCard, QFrame#summaryCard {
    background-color: #ffffff;
    border: 1px solid #cbd5e1;
    border-radius: 14px;
}
QFrame#topBar {
    background-color: #ffffff;
    border-bottom: 1px solid #cbd5e1;
}
QFrame#logoBadge {
    background-color: #e0f2fe;
    border: 1px solid #0284c7;
    border-radius: 10px;
}
QFrame#lockPill {
    background-color: #fef3c7;
    border: 1px solid #f59e0b;
    border-radius: 14px;
}
QFrame#totalBox {
    background-color: #dcfce7;
    border: 2px solid #16a34a;
    border-radius: 12px;
}
QLabel {
    background-color: transparent;
    color: #0f172a;
}
QLabel#muted {
    color: #475569;
}
QLabel#accent {
    color: #0284c7;
}
QLabel#success {
    color: #15803d;
}
QLabel#danger {
    color: #dc2626;
}
QLabel#warn {
    color: #b45309;
}
QLabel#totalHeader {
    color: #166534;
}
QLabel#totalAmount {
    color: #14532d;
}
QLabel#roleBadgeManager {
    background-color: #dcfce7;
    color: #15803d;
    border: 1px solid #16a34a;
    border-radius: 8px;
    padding: 2px 12px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#roleBadgeStaff {
    background-color: #e0f2fe;
    color: #0369a1;
    border: 1px solid #38bdf8;
    border-radius: 8px;
    padding: 2px 12px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#sectionTitle {
    color: #0284c7;
    font-size: 15px;
    font-weight: 700;
}
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 7px 10px;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
}
QLineEdit:disabled, QPlainTextEdit:disabled, QTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    background-color: #e2e8f0;
    color: #64748b;
    border-color: #cbd5e1;
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1px solid #0284c7;
}
QComboBox {
    padding-right: 30px;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 28px;
    border-left: 1px solid #cbd5e1;
    border-top-right-radius: 8px;
    border-bottom-right-radius: 8px;
    background-color: #f1f5f9;
}
QComboBox::down-arrow {
    width: 0;
    height: 0;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 6px solid #334155;
}
QComboBox QAbstractItemView {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
}
QPushButton {
    background-color: #e2e8f0;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #cbd5e1;
    border-color: #94a3b8;
}
QPushButton:pressed {
    background-color: #94a3b8;
}
QPushButton:disabled {
    background-color: #f1f5f9;
    color: #94a3b8;
    border-color: #e2e8f0;
}
QPushButton#primary {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #0284c7;
}
QPushButton#primary:hover {
    background-color: #0369a1;
}
QPushButton#success {
    background-color: #16a34a;
    color: #ffffff;
    border: 1px solid #16a34a;
}
QPushButton#success:hover {
    background-color: #15803d;
}
QPushButton#danger {
    background-color: #dc2626;
    color: #ffffff;
    border: 1px solid #dc2626;
}
QPushButton#danger:hover {
    background-color: #b91c1c;
}
QPushButton#accentBtn {
    background-color: #0284c7;
    color: #ffffff;
    border: 1px solid #0284c7;
    font-weight: 700;
}
QPushButton#accentBtn:hover {
    background-color: #0369a1;
}
QPushButton#tile {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    border-radius: 16px;
    padding: 18px;
    font-size: 15px;
    font-weight: 700;
}
QPushButton#tile:hover {
    background-color: #e0f2fe;
    border-color: #0284c7;
}
QPushButton#tileSale {
    background-color: #dcfce7;
    color: #14532d;
    border: 1px solid #16a34a;
    border-radius: 16px;
    padding: 18px;
    font-size: 15px;
    font-weight: 700;
}
QPushButton#tileSale:hover {
    background-color: #bbf7d0;
    border-color: #15803d;
}
QPushButton#seg {
    background-color: #e2e8f0;
    color: #334155;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    padding: 6px 12px;
}
QPushButton#seg:hover {
    background-color: #cbd5e1;
}
QPushButton#seg:checked {
    background-color: #0284c7;
    color: #ffffff;
    border-color: #0284c7;
}
QTableWidget, QListWidget {
    background-color: #ffffff;
    color: #0f172a;
    gridline-color: #e2e8f0;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    selection-background-color: #0284c7;
    selection-color: #ffffff;
    alternate-background-color: #f8fafc;
}
QTableWidget::item:selected, QListWidget::item:selected {
    background-color: #0284c7;
    color: #ffffff;
}
QTableCornerButton::section {
    background-color: #e2e8f0;
    border: none;
    border-bottom: 1px solid #cbd5e1;
}
QHeaderView::section {
    background-color: #e2e8f0;
    color: #0f172a;
    border: none;
    border-bottom: 1px solid #cbd5e1;
    padding: 8px 10px;
    font-weight: 700;
}
QCheckBox, QRadioButton {
    spacing: 8px;
    background-color: transparent;
    color: #0f172a;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #64748b;
    border-radius: 4px;
    background-color: #ffffff;
}
QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #0284c7;
}
QGroupBox {
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    margin-top: 10px;
    padding-top: 10px;
    font-weight: 700;
    color: #0f172a;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 6px;
    color: #0284c7;
}
QMenu {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    padding: 4px;
}
QMenu::item:selected {
    background-color: #0284c7;
    color: #ffffff;
}
QToolTip {
    background-color: #ffffff;
    color: #0f172a;
    border: 1px solid #cbd5e1;
    padding: 5px 8px;
    border-radius: 6px;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QScrollBar:vertical {
    background: #e2e8f0;
    width: 10px;
    border-radius: 5px;
}
QScrollBar::handle:vertical {
    background: #94a3b8;
    border-radius: 5px;
    min-height: 24px;
}
QScrollBar::handle:vertical:hover {
    background: #64748b;
}
QScrollBar:horizontal {
    background: #e2e8f0;
    height: 10px;
    border-radius: 5px;
}
QScrollBar::handle:horizontal {
    background: #94a3b8;
    border-radius: 5px;
    min-width: 24px;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    height: 0;
    width: 0;
}
"""


def get_stylesheet(mode: str) -> str:
    return LIGHT_QSS if (mode or "dark").lower() == "light" else DARK_QSS


def build_palette(mode: str) -> QPalette:
    is_light = (mode or "dark").lower() == "light"
    p = QPalette()
    if is_light:
        p.setColor(QPalette.Window, QColor("#f1f5f9"))
        p.setColor(QPalette.WindowText, QColor("#0f172a"))
        p.setColor(QPalette.Base, QColor("#ffffff"))
        p.setColor(QPalette.AlternateBase, QColor("#f8fafc"))
        p.setColor(QPalette.ToolTipBase, QColor("#ffffff"))
        p.setColor(QPalette.ToolTipText, QColor("#0f172a"))
        p.setColor(QPalette.Text, QColor("#0f172a"))
        p.setColor(QPalette.PlaceholderText, QColor("#64748b"))
        p.setColor(QPalette.Button, QColor("#e2e8f0"))
        p.setColor(QPalette.ButtonText, QColor("#0f172a"))
        p.setColor(QPalette.Highlight, QColor("#0284c7"))
        p.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        p.setColor(QPalette.Link, QColor("#0284c7"))
        p.setColor(QPalette.Disabled, QPalette.Text, QColor("#94a3b8"))
        p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#94a3b8"))
    else:
        p.setColor(QPalette.Window, QColor("#090d16"))
        p.setColor(QPalette.WindowText, QColor("#f1f5f9"))
        p.setColor(QPalette.Base, QColor("#0b1120"))
        p.setColor(QPalette.AlternateBase, QColor("#0f172a"))
        p.setColor(QPalette.ToolTipBase, QColor("#1e293b"))
        p.setColor(QPalette.ToolTipText, QColor("#f8fafc"))
        p.setColor(QPalette.Text, QColor("#f8fafc"))
        p.setColor(QPalette.PlaceholderText, QColor("#64748b"))
        p.setColor(QPalette.Button, QColor("#1e293b"))
        p.setColor(QPalette.ButtonText, QColor("#f1f5f9"))
        p.setColor(QPalette.Highlight, QColor("#0284c7"))
        p.setColor(QPalette.HighlightedText, QColor("#ffffff"))
        p.setColor(QPalette.Link, QColor("#38bdf8"))
        p.setColor(QPalette.Disabled, QPalette.Text, QColor("#64748b"))
        p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#64748b"))
    return p


def order_status_bg(status: str, mode: str) -> str | None:
    is_light = (mode or "dark").lower() == "light"
    if is_light:
        return {
            "oczekuje": "#fef3c7",
            "zamówione": "#dbeafe",
            "oczekuje na odbiór": "#ede9fe",
            "zakończone/rozliczone": "#dcfce7",
            "odebrane": "#dcfce7",
            "anulowane": "#fee2e2",
        }.get(status)
    return {
        "oczekuje": "#451a03",
        "zamówione": "#172554",
        "oczekuje na odbiór": "#2e1065",
        "zakończone/rozliczone": "#052e16",
        "odebrane": "#052e16",
        "anulowane": "#450a0a",
    }.get(status)
