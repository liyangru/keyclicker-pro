"""KeyClicker Pro — 双主题（深色 / 浅色）。"""

DARK = {
    "bg": "#0E1015", "panel": "#161922", "panel2": "#1A1E28", "inner": "#12151C",
    "stroke": "#252A35", "stroke2": "#2A303D", "divider": "#232833",
    "text": "#E9ECF4", "dim": "#C7CEDD", "muted": "#79839A", "faint": "#66708A",
    "accent": "#6D8BFF", "accent2": "#A16BFF",
    "ok": "#35D07F", "warn": "#FFB020", "danger": "#FF5C6C",
    "btn": "#232936", "btn_border": "#2E3546", "btn_hover": "#2A3142", "btn_text": "#D6DCEA",
    "ghost": "#98A2B8", "input": "#12151C", "input_border": "#2A303D", "input_focus": "#141926",
    "seg": "#12151C", "hover": "#1F2430", "sel": "#1C2233",
    "scroll": "#2E3546", "scroll_hover": "#3B4459", "log": "#12151C", "tip": "#1E2432",
    "badge": "#232936", "badge_text": "#9AA4B8", "idx": "#262C3A", "idx_text": "#8B94A8",
    "on_accent": "#FFFFFF",
}

LIGHT = {
    "bg": "#F2F4F9", "panel": "#FFFFFF", "panel2": "#F7F9FC", "inner": "#F7F9FC",
    "stroke": "#E4E8F0", "stroke2": "#DCE1EB", "divider": "#EAEEF5",
    "text": "#1B2130", "dim": "#39415A", "muted": "#6B7488", "faint": "#8A93A6",
    "accent": "#4C6BFF", "accent2": "#8B5CF6",
    "ok": "#12935A", "warn": "#B87400", "danger": "#D93B41",
    "btn": "#F2F5FA", "btn_border": "#DDE3ED", "btn_hover": "#E8EDF6", "btn_text": "#39415A",
    "ghost": "#5B6478", "input": "#FFFFFF", "input_border": "#DDE3ED", "input_focus": "#FFFFFF",
    "seg": "#F4F7FB", "hover": "#F5F8FD", "sel": "#EEF2FE",
    "scroll": "#D3DAE6", "scroll_hover": "#C0C9D8", "log": "#FAFBFD", "tip": "#FFFFFF",
    "badge": "#EDF1F8", "badge_text": "#5B6478", "idx": "#E6EBF4", "idx_text": "#5B6478",
    "on_accent": "#FFFFFF",
}

CURRENT = dict(DARK)
COLORS = CURRENT
THEME_NAME = "dark"

QSS = """
* {
    font-family: "Microsoft YaHei UI", "Segoe UI", "PingFang SC", sans-serif;
    outline: none;
}
QWidget { color: %(text)s; font-size: 13px; }
#Root { background: %(bg)s; }

QFrame#Card {
    background: %(panel)s;
    border: 1px solid %(stroke)s;
    border-radius: 14px;
}
QFrame#Inner {
    background: %(inner)s;
    border: 1px solid %(stroke)s;
    border-radius: 10px;
}
QFrame#Divider { background: %(divider)s; border: none; }

QLabel#AppTitle { font-size: 17px; font-weight: 700; letter-spacing: 0.4px; }
QLabel#AppSub { color: %(muted)s; font-size: 11px; }
QLabel#SectionTitle { font-size: 13px; font-weight: 700; color: %(dim)s; }
QLabel#FieldLabel { color: %(muted)s; font-size: 11px; font-weight: 700; }
QLabel#Hint { color: %(faint)s; font-size: 11px; }
QLabel#Muted { color: %(muted)s; }
QLabel#StatValue { font-size: 15px; font-weight: 700; color: %(text)s; }
QLabel#StatCap { color: %(faint)s; font-size: 10px; font-weight: 600; }
QLabel#WinTitle { font-size: 12px; font-weight: 600; color: %(dim)s; }
QLabel#WinSub { font-size: 10px; color: %(faint)s; }

QLabel#Badge {
    background: %(badge)s;
    color: %(badge_text)s;
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}
QLabel#TypeChip {
    border-radius: 8px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}

QFrame#StepCard {
    background: %(panel2)s;
    border: 1px solid %(stroke)s;
    border-radius: 11px;
}
QFrame#StepCard:hover { background: %(hover)s; border: 1px solid %(stroke2)s; }
QFrame#StepCard[selected="true"] {
    background: %(sel)s;
    border: 1px solid %(accent)s;
}
QFrame#StepCard[off="true"] { background: %(panel)s; border: 1px dashed %(stroke2)s; }

QLabel#IndexBadge {
    background: %(idx)s;
    border-radius: 11px;
    color: %(idx_text)s;
    font-size: 10px;
    font-weight: 700;
}
QFrame#StepCard[selected="true"] QLabel#IndexBadge {
    background: %(accent)s;
    color: %(on_accent)s;
}
QLabel#StepName { font-size: 12px; font-weight: 600; }
QLabel#StepMeta { color: %(muted)s; font-size: 10px; }

QLineEdit, QSpinBox, QComboBox {
    background: %(input)s;
    border: 1px solid %(input_border)s;
    border-radius: 9px;
    padding: 7px 10px;
    color: %(text)s;
    selection-background-color: %(accent)s;
    selection-color: %(on_accent)s;
}
QLineEdit:hover, QSpinBox:hover, QComboBox:hover { border: 1px solid %(accent)s; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {
    border: 1px solid %(accent)s;
    background: %(input_focus)s;
}
QLineEdit:disabled, QSpinBox:disabled { color: %(faint)s; background: %(panel2)s; }
QSpinBox::up-button, QSpinBox::down-button { width: 0px; border: none; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: %(panel)s;
    border: 1px solid %(stroke2)s;
    border-radius: 8px;
    selection-background-color: %(accent)s;
    selection-color: %(on_accent)s;
    padding: 4px;
}

QPlainTextEdit, QTextEdit {
    background: %(input)s;
    border: 1px solid %(input_border)s;
    border-radius: 9px;
    padding: 6px;
    color: %(text)s;
    selection-background-color: %(accent)s;
}
QPlainTextEdit:focus, QTextEdit:focus { border: 1px solid %(accent)s; }

QTextEdit#Log {
    background: %(log)s;
    border: 1px solid %(stroke)s;
    border-radius: 9px;
    padding: 6px;
    color: %(muted)s;
}

QPushButton {
    background: %(btn)s;
    border: 1px solid %(btn_border)s;
    border-radius: 9px;
    padding: 7px 14px;
    color: %(btn_text)s;
    font-size: 12px;
    font-weight: 600;
}
QPushButton:hover { background: %(btn_hover)s; border: 1px solid %(accent)s; }
QPushButton:pressed { background: %(seg)s; }
QPushButton:disabled { color: %(faint)s; background: %(panel2)s; border: 1px solid %(stroke)s; }

QPushButton#Primary {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 %(accent)s, stop:1 %(accent2)s);
    border: none;
    border-radius: 12px;
    color: #FFFFFF;
    font-size: 15px;
    font-weight: 700;
    padding: 12px 34px;
}
QPushButton#Primary:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 %(accent2)s, stop:1 %(accent)s);
}
QPushButton#Primary[running="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 %(danger)s, stop:1 #FF8258);
}
QPushButton#Primary:disabled { background: %(stroke)s; color: %(faint)s; }

QPushButton#Ghost {
    background: transparent;
    border: 1px solid %(stroke2)s;
    color: %(ghost)s;
}
QPushButton#Ghost:hover { background: %(hover)s; color: %(text)s; border: 1px solid %(accent)s; }
QPushButton#Ghost:checked { background: %(sel)s; border: 1px solid %(accent)s; color: %(accent)s; }

QPushButton#Seg {
    background: %(seg)s;
    border: 1px solid %(input_border)s;
    border-radius: 8px;
    padding: 6px 0px;
    font-size: 12px;
    font-weight: 600;
    color: %(muted)s;
}
QPushButton#Seg:hover { background: %(hover)s; }
QPushButton#Seg:checked {
    background: %(sel)s;
    border: 1px solid %(accent)s;
    color: %(accent)s;
}

QPushButton#GroupChip {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 5px 11px;
    font-size: 12px;
    font-weight: 600;
    color: %(muted)s;
}
QPushButton#GroupChip:hover { background: %(hover)s; color: %(text)s; }
QPushButton#GroupChip:checked {
    background: %(sel)s;
    border: 1px solid %(accent)s;
    color: %(accent)s;
}

QPushButton#Mini {
    background: %(btn)s;
    border: 1px solid %(btn_border)s;
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 11px;
    color: %(btn_text)s;
}
QPushButton#Mini:hover { background: %(btn_hover)s; border: 1px solid %(accent)s; }

QMenu {
    background: %(panel)s;
    border: 1px solid %(stroke2)s;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    padding: 8px 28px 8px 14px;
    border-radius: 6px;
    color: %(btn_text)s;
    font-size: 12px;
}
QMenu::item:selected { background: %(sel)s; color: %(accent)s; }
QMenu::separator { height: 1px; background: %(divider)s; margin: 5px 8px; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }

QScrollBar:vertical { background: transparent; width: 9px; margin: 2px 2px 2px 0px; }
QScrollBar::handle:vertical { background: %(scroll)s; border-radius: 4px; min-height: 32px; }
QScrollBar::handle:vertical:hover { background: %(scroll_hover)s; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QScrollBar:horizontal { height: 0px; }

QToolTip {
    background: %(tip)s;
    color: %(text)s;
    border: 1px solid %(stroke2)s;
    border-radius: 6px;
    padding: 5px 8px;
}
"""


def qss() -> str:
    return QSS % CURRENT


def set_theme(name: str) -> None:
    global CURRENT, COLORS, THEME_NAME
    THEME_NAME = "light" if name == "light" else "dark"
    CURRENT = dict(LIGHT if THEME_NAME == "light" else DARK)
    COLORS = CURRENT


def _mix(hex_color: str, target: int, k: float) -> str:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    r = int(r + (target - r) * k)
    g = int(g + (target - g) * k)
    b = int(b + (target - b) * k)
    return f"#{r:02X}{g:02X}{b:02X}"


def kind_color(color: str) -> str:
    """浅色主题下把高亮色压深，保证文字对比度。"""
    return color if THEME_NAME == "dark" else _mix(color, 0, 0.3)
