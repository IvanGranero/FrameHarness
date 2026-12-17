"""Shared visual tokens and the base stylesheet applied to every GUI page."""

BACKGROUND = "#0b0e12"
TEXT = "#dce6f2"
MUTED = "#91a0b1"
ACCENT = "#8dc6ff"
SUCCESS = "#4cc38a"
WARNING = "#f0b429"
DANGER = "#ff6b5e"

BASE_STYLESHEET = (
    f'QWidget {{ background-color: {BACKGROUND}; color: {TEXT}; '
    'font-family: "Segoe UI"; font-size: 10pt; }'
)
PAGE_TITLE_STYLESHEET = "QLabel#pageTitle { font-size: 19pt; font-weight: bold; }"

SURFACE = "#111720"
BORDER = "#2a3542"
PRIMARY = "#163b64"
PRIMARY_BORDER = "#397cc2"
DISABLED = "#6b7a8c"
MARKED_LINE = "#4a3b10"  # highlighted text; light text stays readable on it

BUTTON_STYLESHEET = (
    f"QPushButton, QToolButton {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 5px; padding: 5px 10px; }}"
    f"QPushButton:focus, QToolButton:focus {{ border: 2px solid {ACCENT}; }}"
    f"QPushButton:checked {{ background: {PRIMARY}; border-color: {PRIMARY_BORDER}; }}"
    f"QPushButton:disabled {{ color: {DISABLED}; }}"
    "QToolButton::menu-indicator { image: none; }"
)
PRIMARY_BUTTON_STYLESHEET = (
    f"QPushButton {{ background: {PRIMARY}; border: 1px solid {PRIMARY_BORDER}; border-radius: 5px; padding: 7px 16px; }}"
    f"QPushButton:focus {{ border: 2px solid {ACCENT}; }}"
    f"QPushButton:disabled {{ color: {DISABLED}; background: {SURFACE}; border-color: {BORDER}; }}"
)
WARNING_BUTTON_STYLESHEET = (
    f"QPushButton {{ background: {SURFACE}; color: {WARNING}; border: 1px solid {WARNING}; border-radius: 5px; padding: 5px 10px; }}"
    f"QPushButton:focus {{ border: 2px solid {ACCENT}; }}"
)
CARD_STYLESHEET = (
    f"QFrame#approvalCard, QFrame#idleCard {{ background: {SURFACE}; border: 1px solid {PRIMARY_BORDER}; border-radius: 8px; }}"
    f"QFrame#approvalCard[warning=\"true\"] {{ border: 2px solid #d9534f; }}"
    f"QFrame#approvalCard QLabel, QFrame#idleCard QLabel {{ background: transparent; }}"
)

# The panel look of CodeAnalyzer's explorer page, applied to the whole window.
PANEL_STYLESHEET = """
QLabel#subtitle, QLabel.secondary { color: #91a0b1; }
QFrame#conversationPanel, QFrame#artifactPanel { background-color: #111720; border: 1px solid #27313d; border-radius: 8px; }
QPlainTextEdit, QTextBrowser, QTableView, QTableWidget, QListWidget, QTreeWidget { background-color: #0e131a; color: #dce6f2; border: 1px solid #27313d; border-radius: 5px; }
QPushButton { background-color: #151c26; border: 1px solid #2a3542; border-radius: 5px; padding: 7px 12px; color: #dce6f2; }
QPushButton:disabled { color: #6b7a8c; }
QPushButton#sendButton { background-color: #163b64; border-color: #397cc2; }
QLineEdit, QComboBox { background-color: #10151c; border: 1px solid #2a3542; border-radius: 5px; padding: 5px; color: #dce6f2; }
QTabWidget::pane { border: 1px solid #27313d; border-radius: 5px; }
QTabBar::tab { background: #111720; color: #aab8c8; border: 1px solid #27313d; padding: 7px 12px; }
QTabBar::tab:selected { background: #18314d; color: #8dc6ff; }
QHeaderView::section { background: #151c25; color: #bac8d8; padding: 6px; border: 0; border-bottom: 1px solid #27313d; }
"""
