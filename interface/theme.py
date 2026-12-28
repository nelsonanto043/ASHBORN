"""ASHBORN 2.0 Design System & PySide6 QSS stylesheet generator.

Visual identity:
- Minimal futuristic dark charcoal theme (#0B1117 / #101820 / #16212B)
- Crisp hairline slate borders (#263541)
- Electric cyan primary accent (#43DDF5)
- High-contrast cool white & slate typography (#F1F5F9 / #9AAAB8)
- Pure Python module so tokens can be tested before Qt is initialized
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThemePalette:
    """Immutable color palette tokens for ASHBORN 2.0."""

    # Core surfaces (dark charcoal hierarchy)
    bg_void: str = "#0B1117"
    bg_primary: str = "#0B1117"
    bg_sidebar: str = "#101820"
    bg_surface: str = "#16212B"
    bg_elevated: str = "#1B2834"
    bg_hover: str = "#21313F"
    bg_pressed: str = "#283B4C"

    # Hairline borders & electric cyan accent
    border_subtle: str = "#263541"
    border_default: str = "#2F4251"
    border_strong: str = "#3E586B"
    accent: str = "#43DDF5"
    accent_hover: str = "#6CE7FA"
    accent_dim: str = "#1E6F7D"
    accent_surface: str = "#112934"
    accent_grey: str = "#5D7385"
    accent_steel: str = "#43DDF5"

    # Typography
    text_primary: str = "#F1F5F9"
    text_silver: str = "#D4DEE7"
    text_secondary: str = "#9AAAB8"
    text_muted: str = "#647687"

    # Status indicators
    status_online: str = "#43DDF5"
    status_active: str = "#43DDF5"
    status_warn: str = "#E5B567"
    status_error: str = "#F07178"

    # HUD ring bases
    hud_outer_ring: str = "#263541"
    hud_mid_ring: str = "#269EB2"
    hud_inner_ring: str = "#43DDF5"
    hud_waveform: str = "#43DDF5"


COLORS = ThemePalette()

FONT_FAMILY_UI = '"Segoe UI Variable", "Segoe UI", "Inter", sans-serif'
FONT_FAMILY_MONO = '"Cascadia Mono", "Consolas", "Courier New", monospace'

FONTS: dict[str, int] = {
    "title_xl": 22,
    "title_lg": 17,
    "title_md": 14,
    "body": 13,
    "caption": 11,
    "micro": 10,
}

SPACING: dict[str, int] = {
    "xs": 4,
    "sm": 8,
    "md": 12,
    "lg": 18,
    "xl": 24,
}

RADIUS: dict[str, int] = {
    "sm": 8,
    "md": 12,
    "lg": 16,
    "pill": 20,
}


def build_stylesheet(palette: ThemePalette = COLORS) -> str:
    """Generate the application-wide ASHBORN 2.0 PySide6 QSS stylesheet."""
    return f"""
/* ===== Global Base ===== */
QWidget {{
    background-color: {palette.bg_primary};
    color: {palette.text_primary};
    font-family: {FONT_FAMILY_UI};
    font-size: {FONTS['body']}px;
    selection-background-color: {palette.accent_dim};
    selection-color: {palette.text_primary};
}}

QMainWindow, QDialog {{
    background-color: {palette.bg_void};
}}

/* ===== Containers & Cards ===== */
QFrame#panel, QFrame#card {{
    background-color: {palette.bg_surface};
    border: 1px solid {palette.border_subtle};
    border-radius: {RADIUS['md']}px;
}}

QFrame#sidebar {{
    background-color: {palette.bg_sidebar};
    border-right: 1px solid {palette.border_subtle};
}}

QFrame#rightRail {{
    background-color: {palette.bg_sidebar};
    border-left: 1px solid {palette.border_subtle};
}}

QFrame#topbar {{
    background-color: {palette.bg_sidebar};
    border-bottom: 1px solid {palette.border_subtle};
}}

QFrame#composer {{
    background-color: {palette.bg_surface};
    border: 1px solid {palette.border_subtle};
    border-radius: {RADIUS['lg']}px;
}}

QFrame#floatingShell {{
    background-color: {palette.bg_surface};
    border: 1px solid {palette.border_subtle};
    border-radius: {RADIUS['lg']}px;
}}

/* ===== Typography Helpers ===== */
QLabel {{
    background-color: transparent;
    color: {palette.text_silver};
}}

QLabel#heading {{
    color: {palette.text_primary};
    font-size: {FONTS['title_lg']}px;
    font-weight: 600;
    letter-spacing: 2.5px;
}}

QLabel#subheading {{
    color: {palette.text_secondary};
    font-size: {FONTS['micro']}px;
    font-weight: 600;
    letter-spacing: 1.6px;
}}

QLabel#metricValue {{
    color: {palette.text_primary};
    font-family: {FONT_FAMILY_MONO};
    font-size: {FONTS['title_xl']}px;
    font-weight: 600;
}}

QLabel#muted {{
    color: {palette.text_muted};
    font-size: {FONTS['caption']}px;
}}

/* ===== Buttons ===== */
QPushButton {{
    background-color: {palette.bg_elevated};
    color: {palette.text_primary};
    border: 1px solid {palette.border_subtle};
    border-radius: {RADIUS['sm']}px;
    padding: 7px 13px;
    font-weight: 500;
}}

QPushButton:hover {{
    background-color: {palette.bg_hover};
    border-color: {palette.border_strong};
    color: {palette.text_primary};
}}

QPushButton:pressed {{
    background-color: {palette.bg_pressed};
}}

QPushButton:disabled {{
    background-color: {palette.bg_surface};
    color: {palette.text_muted};
    border-color: {palette.border_subtle};
}}

QPushButton#primaryButton {{
    background-color: {palette.accent};
    color: {palette.bg_void};
    border: 1px solid {palette.accent};
    font-weight: 600;
}}

QPushButton#primaryButton:hover {{
    background-color: {palette.accent_hover};
    border-color: {palette.accent_hover};
}}

QPushButton#primaryButton:pressed {{
    background-color: {palette.accent_dim};
    color: {palette.text_primary};
}}

QPushButton#navButton {{
    background-color: transparent;
    color: {palette.text_secondary};
    border: 1px solid transparent;
    border-radius: {RADIUS['sm']}px;
    padding: 8px 11px;
    text-align: left;
    font-size: 12px;
    font-weight: 500;
}}

QPushButton#navButton:hover {{
    background-color: {palette.bg_surface};
    color: {palette.text_primary};
    border-color: {palette.border_subtle};
}}

QPushButton#ghostButton {{
    background-color: transparent;
    color: {palette.text_secondary};
    border: 1px solid transparent;
    border-radius: {RADIUS['sm']}px;
    padding: 6px 10px;
}}

QPushButton#ghostButton:hover {{
    background-color: {palette.bg_surface};
    color: {palette.accent};
    border-color: {palette.border_subtle};
}}

QPushButton#dangerButton {{
    background-color: {palette.bg_elevated};
    color: {palette.status_error};
    border: 1px solid {palette.border_default};
}}

QPushButton#dangerButton:hover {{
    background-color: #2B1A1F;
    border-color: {palette.status_error};
}}

/* ===== Inputs ===== */
QLineEdit, QTextEdit, QPlainTextEdit, QDateTimeEdit, QDoubleSpinBox {{
    background-color: {palette.bg_primary};
    color: {palette.text_primary};
    border: 1px solid {palette.border_subtle};
    border-radius: {RADIUS['sm']}px;
    padding: 8px 12px;
}}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QDateTimeEdit:focus, QDoubleSpinBox:focus {{
    border-color: {palette.accent};
}}

QComboBox {{
    background-color: {palette.bg_elevated};
    color: {palette.text_primary};
    border: 1px solid {palette.border_subtle};
    border-radius: {RADIUS['sm']}px;
    padding: 6px 10px;
}}

QComboBox:hover {{
    border-color: {palette.accent_dim};
}}

QComboBox::drop-down {{
    border: none;
    width: 22px;
}}

QComboBox QAbstractItemView {{
    background-color: {palette.bg_surface};
    color: {palette.text_primary};
    border: 1px solid {palette.border_default};
    selection-background-color: {palette.accent_surface};
    selection-color: {palette.accent};
    outline: none;
}}

QCheckBox {{
    spacing: 8px;
    color: {palette.text_silver};
}}

QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid {palette.border_strong};
    background-color: {palette.bg_primary};
}}

QCheckBox::indicator:checked {{
    background-color: {palette.accent};
    border-color: {palette.accent};
}}

/* ===== Tabs ===== */
QTabWidget::pane {{
    border: 1px solid {palette.border_subtle};
    border-radius: {RADIUS['md']}px;
    background-color: {palette.bg_surface};
    top: -1px;
}}

QTabBar::tab {{
    background-color: {palette.bg_sidebar};
    color: {palette.text_secondary};
    border: 1px solid {palette.border_subtle};
    border-bottom: none;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: {RADIUS['sm']}px;
    border-top-right-radius: {RADIUS['sm']}px;
}}

QTabBar::tab:selected {{
    background-color: {palette.bg_surface};
    color: {palette.accent};
    border-color: {palette.border_default};
    font-weight: 600;
}}

QTabBar::tab:hover {{
    color: {palette.text_primary};
}}

/* ===== Lists ===== */
QListWidget {{
    background-color: transparent;
    border: none;
    outline: none;
}}

QListWidget::item {{
    padding: 8px 10px;
    margin-bottom: 2px;
    border-radius: {RADIUS['sm']}px;
    border-left: 2px solid transparent;
    color: {palette.text_secondary};
}}

QListWidget::item:hover {{
    background-color: {palette.bg_surface};
    color: {palette.text_primary};
}}

QListWidget::item:selected {{
    background-color: {palette.accent_surface};
    color: {palette.text_primary};
    border-left: 2px solid {palette.accent};
}}

/* ===== Progress Bars ===== */
QProgressBar {{
    background-color: {palette.bg_primary};
    border: 1px solid {palette.border_subtle};
    border-radius: 3px;
    height: 6px;
    text-align: center;
    color: transparent;
}}

QProgressBar::chunk {{
    background-color: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 0,
        stop: 0 {palette.accent_dim},
        stop: 1 {palette.accent}
    );
    border-radius: 2px;
}}

/* ===== Menus ===== */
QMenu {{
    background-color: {palette.bg_surface};
    color: {palette.text_primary};
    border: 1px solid {palette.border_default};
    border-radius: {RADIUS['sm']}px;
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 14px;
    border-radius: 6px;
}}

QMenu::item:selected {{
    background-color: {palette.accent_surface};
    color: {palette.accent};
}}

QMenu::separator {{
    height: 1px;
    background-color: {palette.border_subtle};
    margin: 4px 8px;
}}

/* ===== Scrollbars ===== */
QScrollBar:vertical {{
    background: transparent;
    width: 7px;
    margin: 2px;
}}

QScrollBar::handle:vertical {{
    background: {palette.border_default};
    border-radius: 3px;
    min-height: 24px;
}}

QScrollBar::handle:vertical:hover {{
    background: {palette.accent_dim};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}

/* ===== Tooltips ===== */
QToolTip {{
    background-color: {palette.bg_elevated};
    color: {palette.text_primary};
    border: 1px solid {palette.accent_dim};
    padding: 6px 9px;
    border-radius: {RADIUS['sm']}px;
}}
"""
