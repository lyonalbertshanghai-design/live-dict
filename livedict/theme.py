"""深色 / 浅色两套配色与字体。"""
from __future__ import annotations

import sys

if sys.platform == "darwin":
    # macOS：系统字体 + 苹方；没有 Segoe 图标字体，用普通 Unicode 符号
    SANS = '"Helvetica Neue", "PingFang SC"'
    MONO = 'Menlo, "PingFang SC"'
    SANS_LIST = ["Helvetica Neue", "PingFang SC"]
    MONO_LIST = ["Menlo", "PingFang SC"]
    ICONS = SANS
    ICON_BACK, ICON_PIN, ICON_PINNED, ICON_CLOSE, ICON_SPEAK = "\u2190", "\u25cb", "\u25cf", "\u2715", "\u25b6"
    ICON_TRANSLATE = "A\u2192"          # 英文界面里“译”按钮上的符号
else:
    SANS = '"Segoe UI", "Microsoft YaHei UI"'
    MONO = '"Cascadia Mono", Consolas, "Microsoft YaHei UI"'
    SANS_LIST = ["Segoe UI", "Microsoft YaHei UI"]
    MONO_LIST = ["Cascadia Mono", "Consolas", "Microsoft YaHei UI"]
    ICONS = '"Segoe Fluent Icons", "Segoe MDL2 Assets"'   # Windows 自带的单色图标字体
    ICON_BACK, ICON_PIN, ICON_PINNED, ICON_CLOSE, ICON_SPEAK = "\ue72b", "\ue718", "\ue840", "\ue711", "\ue767"
    ICON_TRANSLATE = "\ue8c1"           # Segoe 图标字体里的 Translate

DARK = {
    "name": "dark",
    "bg": "#16171b", "surface": "#1f2026", "border": "#2c2e35", "hover": "#262830",
    "text": "#e4e4e7", "text2": "#b8bbc3", "muted": "#8b8f98",
    "accent": "#e0a45b", "accent_bg": "#3a2e1c", "accent_text": "#f0c27b",
    "chip_border": "#3a3d46", "chip_text": "#c9cbd1",
    "syn": "#a8c98a", "syn_border": "#4a5a3a", "ant": "#e09a9a", "ant_border": "#5a3a3a",
    "neutral_bg": "#23262e", "neutral_text": "#9aa0ab",
    "error": "#f07178", "shadow": (0, 0, 0, 150),
    "ai_bg": "#2e2440", "ai_text": "#c6b3f0", "match_bg": "#2a2418",
    "pos": {"n.": ("#1d2c40", "#85b7eb"), "v.": ("#1c3326", "#7fc99a"),
            "adj.": ("#2e2440", "#b9a3ea"), "adv.": ("#40261d", "#f0a07b"),
            "*": ("#2a2c33", "#b4b7bf")},
}

LIGHT = {
    "name": "light",
    "bg": "#fbfaf7", "surface": "#f1efe9", "border": "#e3e0d8", "hover": "#eceae3",
    "text": "#26262a", "text2": "#46464c", "muted": "#7a7770",
    "accent": "#b0701c", "accent_bg": "#f6e7cc", "accent_text": "#7a4c0e",
    "chip_border": "#d8d4ca", "chip_text": "#3e3e44",
    "syn": "#3b6d11", "syn_border": "#b9d394", "ant": "#a32d2d", "ant_border": "#eab9b9",
    "neutral_bg": "#ecebe6", "neutral_text": "#5f5e5a",
    "error": "#c0392b", "shadow": (0, 0, 0, 60),
    "ai_bg": "#efe4fb", "ai_text": "#5b3a8c", "match_bg": "#fbf0dc",
    "pos": {"n.": ("#e6f1fb", "#185fa5"), "v.": ("#e1f5ee", "#0f6e56"),
            "adj.": ("#eeedfe", "#534ab7"), "adv.": ("#faece7", "#993c1d"),
            "*": ("#ecebe6", "#5f5e5a")},
}

THEMES = {"dark": DARK, "light": LIGHT}


def pos_colors(t: dict, pos: str) -> tuple[str, str]:
    return t["pos"].get(pos, t["pos"]["*"])


def stylesheet(t: dict) -> str:
    return f"""
    * {{ font-family: {SANS}; }}
    #card {{ background: {t['bg']}; border: 1px solid {t['border']}; border-radius: 12px; }}
    QScrollArea, #entry {{ background: transparent; border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 6px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {t['border']}; border-radius: 3px; min-height: 30px; }}
    QScrollBar::handle:vertical:hover {{ background: {t['muted']}; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ height: 0; background: none; }}
    QLineEdit#search {{ background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 6px;
        color: {t['text']}; padding: 3px 8px; font-family: {MONO}; font-size: 12px;
        selection-background-color: {t['accent_bg']}; selection-color: {t['accent_text']}; }}
    QLineEdit#search:focus {{ border-color: {t['accent']}; }}
    QPushButton#icon {{ background: transparent; border: none; color: {t['muted']}; font-size: 12px;
        font-family: {ICONS}; padding: 0 4px; min-height: 24px; }}
    QPushButton#icon:hover {{ color: {t['text']}; }}
    QPushButton#icon:checked {{ color: {t['accent']}; }}
    QPushButton#icon:disabled {{ color: {t['border']}; }}
    QLabel {{ color: {t['text']}; background: transparent; font-size: 13px; }}
    QLabel#zh {{ font-size: 14px; }}
    QLabel#head {{ font-family: {MONO}; font-size: 24px; color: {t['text']}; }}
    QLabel#muted {{ color: {t['muted']}; font-size: 12px; }}
    QLabel#mono {{ color: {t['muted']}; font-family: {MONO}; font-size: 12px; }}
    QLabel#section {{ color: {t['muted']}; font-size: 11px; padding-top: 6px; }}
    QLabel#num {{ color: {t['muted']}; font-family: {MONO}; font-size: 12px; padding-top: 2px; }}
    QLabel#error {{ color: {t['error']}; font-size: 12px; }}
    QLabel#footer {{ color: {t['muted']}; font-size: 11px; }}
    QFrame#hr {{ background: {t['border']}; max-height: 1px; min-height: 1px; border: none; }}
    QPushButton#chip {{ background: transparent; border: 1px solid {t['chip_border']}; border-radius: 10px;
        color: {t['chip_text']}; font-size: 12px; padding: 1px 8px; }}
    QPushButton#chip:hover {{ background: {t['hover']}; }}
    QPushButton#syn {{ background: transparent; border: 1px solid {t['syn_border']}; border-radius: 10px;
        color: {t['syn']}; font-size: 12px; padding: 1px 8px; }}
    QPushButton#ant {{ background: transparent; border: 1px solid {t['ant_border']}; border-radius: 10px;
        color: {t['ant']}; font-size: 12px; padding: 1px 8px; }}
    QPushButton#syn:hover, QPushButton#ant:hover {{ background: {t['hover']}; }}
    QPushButton#link {{ background: transparent; border: none; color: {t['accent']}; font-size: 12px; padding: 0; text-align: left; }}
    QPushButton#link:hover {{ text-decoration: underline; }}
    QPushButton#speak {{ background: transparent; border: none; color: {t['muted']}; font-size: 12px;
        font-family: {ICONS}; padding: 2px 2px 0 2px; }}
    QPushButton#speak:hover {{ color: {t['accent']}; }}
    QLabel#tag {{ background: {t['accent_bg']}; color: {t['accent_text']}; border-radius: 4px; font-size: 11px; padding: 1px 6px; }}
    QLabel#ntag {{ background: {t['neutral_bg']}; color: {t['neutral_text']}; border-radius: 4px; font-size: 11px; padding: 1px 6px; }}
    QToolTip {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']}; }}
    QListView#completer {{ background: {t['surface']}; color: {t['text']}; border: 1px solid {t['border']};
        font-family: {MONO}; font-size: 12px; outline: none; }}
    QListView#completer::item:selected {{ background: {t['accent_bg']}; color: {t['accent_text']}; }}
    """
