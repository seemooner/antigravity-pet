"""Unified V1.1 Night Violet / Light Lavender design tokens, widgets, and astrolabe gauge."""
from math import cos, hypot, radians, sin
from pathlib import Path
import struct
import tempfile
import zlib

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QCheckBox, QComboBox, QStyleOptionButton, QWidget


# Keep PALETTES as an 8-tuple (base, surface, border, ink, muted, violet, gold, well)
# for compatibility with chat_dialog.py, token_panel.py, and quota_history_view.py.
PALETTES = {
    "dark": (
        "#1f1b28", "#2a2436", "#3f364e", "#f6f1fc",
        "#b9adc8", "#c5a6ff", "#ecc477", "#262033",
    ),
    "light": (
        "#fcfaff", "#f3eef9", "#dcd2e8", "#261e33",
        "#635574", "#6b45a1", "#a16c1a", "#f1eaf8",
    ),
}

TOKENS = {
    "dark": {
        "surface_hover": "#352d44",
        "surface_pressed": "#3f3651",
        "surface_subtle": "#251f30",
        "ink_secondary": "#ded5ea",
        "on_accent": "#1d142a",
        "accent_hover": "#d3bcff",
        "accent_pressed": "#b18ef5",
        "focus_ring": "#c5a6ff",
        "ok_bg": "#1f332a",
        "ok_fg": "#8fd1ab",
        "warn_bg": "#382d1f",
        "warn_fg": "#ecc477",
        "err_bg": "#3a222b",
        "err_fg": "#f29cb0",
        "info_bg": "#2e2542",
        "info_fg": "#c5a6ff",
        "muted_bg": "#2e283a",
        "muted_fg": "#b9adc8",
        "stale_gold": "#a8926a",
        "tick_minor": "#524666",
        "err_border": "#6e3d4c",
    },
    "light": {
        "surface_hover": "#eae1f4",
        "surface_pressed": "#dfd2ee",
        "surface_subtle": "#f7f3fc",
        "ink_secondary": "#433654",
        "on_accent": "#ffffff",
        "accent_hover": "#5b398c",
        "accent_pressed": "#4d2f78",
        "focus_ring": "#6b45a1",
        "ok_bg": "#e8f4ee",
        "ok_fg": "#1e6b45",
        "warn_bg": "#fbf2e1",
        "warn_fg": "#8a5812",
        "err_bg": "#fbeaf0",
        "err_fg": "#9c2d48",
        "info_bg": "#eee6f8",
        "info_fg": "#5b398c",
        "muted_bg": "#efeaf4",
        "muted_fg": "#635574",
        "stale_gold": "#b59668",
        "tick_minor": "#c7b9d8",
        "err_border": "#deb0bf",
    },
}


class StyledCheckBox(QCheckBox):
    """HiDPI-crisp checkbox matching Night Violet and Light Lavender tokens."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.theme = "dark"
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)

    def set_theme(self, theme):
        if theme in PALETTES and theme != self.theme:
            self.theme = theme
            self.update()

    def sizeHint(self):
        fm = self.fontMetrics()
        text_w = fm.horizontalAdvance(self.text()) if self.text() else 0
        return QSize(max(28, 3 + 18 + (10 + text_w if text_w else 0) + 6), max(28, fm.height() + 10))

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        base, surface, border, ink, muted, violet, _, _ = PALETTES[self.theme]
        tok = TOKENS[self.theme]
        enabled = self.isEnabled()
        checked = self.isChecked()
        hovered = enabled and self.underMouse()
        focused = enabled and self.hasFocus()

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF(3.0, (self.height() - 18.0) / 2.0, 18.0, 18.0)

        if focused:
            painter.setPen(QPen(QColor(tok["focus_ring"]), 1.8))
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(box.adjusted(-2.2, -2.2, 2.2, 2.2), 7.0, 7.0)

        if checked:
            if not enabled:
                fill = QColor(border)
                stroke = QColor(muted)
            elif hovered:
                fill = QColor(tok["accent_hover"])
                stroke = QColor(tok["on_accent"])
            else:
                fill = QColor(violet)
                stroke = QColor(tok["on_accent"])
            painter.setPen(Qt.NoPen)
            painter.setBrush(fill)
            painter.drawRoundedRect(box, 5.0, 5.0)
            check = QPolygonF([
                QPointF(box.left() + 4.4, box.top() + 9.2),
                QPointF(box.left() + 7.7, box.top() + 12.6),
                QPointF(box.left() + 13.6, box.top() + 5.7),
            ])
            pen = QPen(stroke, 1.9, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.NoBrush)
            painter.drawPolyline(check)
        else:
            if not enabled:
                fill = QColor(base)
                edge = QColor(border)
                edge.setAlpha(135)
            elif hovered:
                fill = QColor(tok["surface_hover"])
                edge = QColor(violet)
            else:
                fill = QColor(surface)
                edge = QColor(violet if focused else border)
            painter.setPen(QPen(edge, 1.25))
            painter.setBrush(fill)
            painter.drawRoundedRect(box.adjusted(0.5, 0.5, -0.5, -0.5), 5.0, 5.0)

        if self.text():
            painter.setFont(self.font())
            text_color = QColor(ink) if enabled else QColor(muted)
            if not enabled:
                text_color.setAlpha(165)
            painter.setPen(text_color)
            text_rect = QRectF(box.right() + 10.0, 0.0, max(0.0, self.width() - box.right() - 12.0), self.height())
            painter.drawText(text_rect, Qt.AlignVCenter | Qt.AlignLeft, self.text())
        painter.end()


class StyledComboBox(QComboBox):
    """Flat combobox with a crisp anti-aliased chevron instead of Win32 arrow bevel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.theme = "dark"
        self.setCursor(Qt.PointingHandCursor)
        self.view().setMouseTracking(True)

    def set_theme(self, theme):
        if theme in PALETTES and theme != self.theme:
            self.theme = theme
            self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        _, _, border, _, muted, violet, _, _ = PALETTES[self.theme]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            color = QColor(border)
        elif self.hasFocus():
            color = QColor(violet)
        else:
            color = QColor(muted)
        cx = self.width() - 16.0
        cy = self.height() / 2.0
        chevron = QPolygonF([
            QPointF(cx - 4.2, cy - 2.0),
            QPointF(cx, cy + 2.2),
            QPointF(cx + 4.2, cy - 2.0),
        ])
        painter.setPen(QPen(color, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPolyline(chevron)
        painter.end()


def card_style(theme):
    base, surface, border, ink, muted, violet, _, _ = PALETTES[theme]
    tok = TOKENS[theme]
    return f"""
        QDialog {{
            background: {base};
            color: {ink};
            font-family: "Microsoft YaHei UI";
            font-size: 13px;
        }}
        QWidget#tabPage {{
            background: transparent;
        }}
        QLabel {{
            color: {ink};
            font-family: "Microsoft YaHei UI";
            font-size: 13px;
        }}
        QLabel#dialogTitle {{
            color: {ink};
            font-size: 18px;
            font-weight: 600;
        }}
        QLabel#dialogSubtitle {{
            color: {muted};
            font-size: 12px;
        }}
        QLabel#memorialGreeting {{
            color: {tok["warn_fg"]};
            background-color: {tok["warn_bg"]};
            border-radius: 6px;
            padding: 6px 10px;
            font-size: 13px;
        }}
        QLabel#sectionTitle {{
            color: {tok["ink_secondary"]};
            font-size: 12px;
            font-weight: 600;
        }}
        QLabel#cardTitle {{
            color: {ink};
            font-size: 14px;
            font-weight: 600;
        }}
        QLabel#formLabel {{
            color: {tok["ink_secondary"]};
            font-size: 13px;
        }}
        QLabel#hintLabel {{
            color: {muted};
            font-size: 12px;
        }}
        QLabel#hintLabel:disabled {{
            color: {tok["tick_minor"]};
            font-size: 11px;
        }}
        QLabel#quotaStatus {{
            color: {muted};
            font-size: 12px;
        }}
        QLabel#kpiFigure {{
            color: {ink};
            font-family: "Segoe UI";
            font-size: 26px;
            font-weight: 600;
        }}
        QLabel#errorBanner {{
            background: {tok["err_bg"]};
            color: {tok["err_fg"]};
            border: 1px solid {tok["err_border"]};
            border-radius: 8px;
            padding: 8px 12px;
            font-size: 12px;
        }}
        QLabel#freshnessOk {{
            background: {tok["ok_bg"]};
            color: {tok["ok_fg"]};
            border-radius: 10px;
            padding: 3px 10px;
            font-size: 12px;
            font-weight: 600;
        }}
        QLabel#freshnessWarn {{
            background: {tok["warn_bg"]};
            color: {tok["warn_fg"]};
            border-radius: 10px;
            padding: 3px 10px;
            font-size: 12px;
            font-weight: 600;
        }}
        QLabel#freshnessErr {{
            background: {tok["err_bg"]};
            color: {tok["err_fg"]};
            border-radius: 10px;
            padding: 3px 10px;
            font-size: 12px;
            font-weight: 600;
        }}
        QLabel#freshnessInfo {{
            background: {tok["info_bg"]};
            color: {tok["info_fg"]};
            border-radius: 10px;
            padding: 3px 10px;
            font-size: 12px;
            font-weight: 600;
        }}
        QLabel#freshnessMuted {{
            background: {tok["muted_bg"]};
            color: {tok["muted_fg"]};
            border-radius: 10px;
            padding: 3px 10px;
            font-size: 12px;
            font-weight: 600;
        }}
        QFrame#infoCard, QFrame#readingPanel {{
            background: {tok["surface_subtle"]};
            border: 1px solid {border};
            border-radius: 12px;
        }}
        QFrame#divider {{
            background: {border};
            border: none;
            max-height: 1px;
            min-height: 1px;
        }}
        QCheckBox {{
            color: {ink};
            font-family: "Microsoft YaHei UI";
            font-size: 13px;
            spacing: 8px;
        }}
        QTabWidget::pane {{
            border: none;
            border-top: 1px solid {border};
            background: transparent;
            top: -1px;
        }}
        QTabWidget::tab-bar {{
            left: 0px;
        }}
        QTabBar {{
            background: transparent;
            qproperty-drawBase: 0;
            border: none;
        }}
        QTabBar::tab {{
            background: transparent;
            color: {muted};
            border: none;
            border-bottom: 2px solid transparent;
            padding: 8px 4px 10px 4px;
            margin-right: 20px;
            font-family: "Microsoft YaHei UI";
            font-size: 13px;
            font-weight: 500;
        }}
        QTabBar::tab:hover {{
            color: {ink};
        }}
        QTabBar::tab:selected {{
            color: {ink};
            font-weight: 600;
            border-bottom: 2px solid {violet};
        }}
        QTabBar::tab:focus {{
            color: {violet};
        }}
        QComboBox, QSpinBox, QPushButton {{
            background: {surface};
            color: {ink};
            border: 1px solid {border};
            border-radius: 8px;
            min-height: 32px;
            padding: 2px 12px;
            font-family: "Microsoft YaHei UI";
            font-size: 13px;
        }}
        QComboBox {{
            padding-right: 30px;
        }}
        QComboBox:hover, QSpinBox:hover, QPushButton:hover {{
            background: {tok["surface_hover"]};
            border-color: {muted};
        }}
        QPushButton:pressed {{
            background: {tok["surface_pressed"]};
        }}
        QComboBox::drop-down {{
            border: none;
            background: transparent;
            width: 28px;
            subcontrol-origin: padding;
            subcontrol-position: top right;
        }}
        QComboBox::down-arrow {{
            image: none;
            border: none;
            width: 0px;
            height: 0px;
        }}
        QComboBox QAbstractItemView {{
            background: {surface};
            color: {ink};
            border: 1px solid {border};
            border-radius: 8px;
            padding: 4px;
            outline: 0;
            selection-background-color: {violet};
            selection-color: {tok["on_accent"]};
        }}
        QComboBox QAbstractItemView::item {{
            min-height: 28px;
            padding: 2px 10px;
            border-radius: 6px;
        }}
        QPushButton#primaryButton, QPushButton#quotaRefresh {{
            background: {violet};
            color: {tok["on_accent"]};
            border: 1px solid {violet};
            font-weight: 600;
            padding: 2px 16px;
        }}
        QPushButton#primaryButton:hover, QPushButton#quotaRefresh:hover {{
            background: {tok["accent_hover"]};
            border-color: {tok["accent_hover"]};
        }}
        QPushButton#primaryButton:pressed, QPushButton#quotaRefresh:pressed {{
            background: {tok["accent_pressed"]};
            border-color: {tok["accent_pressed"]};
        }}
        DiagnosticsDialog QPlainTextEdit {{
            color: {ink}; background: {surface}; border: 1px solid {border};
            border-radius: 10px; padding: 8px; font: 13px "Consolas";
        }}
        QPushButton#hotkeyEdit {{
            background: {tok["surface_subtle"]}; color: {ink};
            border: 1px solid {border}; border-bottom-width: 3px;
            border-radius: 8px; padding: 3px 8px; font-weight: 600;
        }}
        QPushButton#hotkeyEdit:focus {{ border: 2px solid {tok["focus_ring"]}; }}
        QPushButton#hotkeyEdit[recording="true"] {{
            background: {tok["surface_hover"]}; color: {violet}; border: 2px solid {violet};
        }}
        QPushButton#ghostButton {{
            background: transparent;
            color: {tok["ink_secondary"]};
            border: 1px solid transparent;
            padding: 2px 12px;
        }}
        QPushButton#ghostButton:hover {{
            background: {tok["surface_hover"]};
            color: {ink};
            border-color: transparent;
        }}
        QPushButton#ghostButton:pressed {{
            background: {tok["surface_pressed"]};
        }}
        QPushButton#textLink {{
            background: transparent;
            color: {muted};
            border: 1px solid transparent;
            border-radius: 6px;
            min-height: 28px;
            padding: 2px 8px;
            text-align: left;
            font-size: 12px;
        }}
        QPushButton#textLink:hover {{
            color: {ink};
            background: transparent;
        }}
        QPushButton#textLink:focus {{
            border: 1.5px solid {tok["focus_ring"]};
            outline: none;
        }}
        QPushButton#quietPrimary {{
            background: {surface};
            color: {tok["ink_secondary"]};
            border: 1px solid {border};
            font-weight: 500;
            padding: 2px 16px;
        }}
        QPushButton#quietPrimary:hover {{
            background: {tok["surface_hover"]};
            color: {ink};
        }}
        QPushButton#collapseToggle {{
            background: transparent;
            color: {tok["ink_secondary"]};
            border: 1px solid {border};
            border-radius: 8px;
            min-height: 28px;
            padding: 2px 10px;
            font-size: 12px;
            font-weight: 500;
        }}
        QPushButton#collapseToggle:hover {{
            background: {tok["surface_hover"]};
            color: {ink};
            border-color: {muted};
        }}
        QPushButton#stopButton {{
            background: {tok["err_bg"]};
            color: {tok["err_fg"]};
            border: 1px solid {tok["err_border"]};
            font-weight: 600;
            padding: 2px 16px;
        }}
        QPushButton#stopButton:hover {{
            border-color: {tok["err_fg"]};
        }}
        QPushButton#retryButton {{
            background: {tok["warn_bg"]};
            color: {tok["warn_fg"]};
            border: 1px solid {border};
            border-radius: 8px;
            min-height: 28px;
            padding: 1px 16px;
            font-size: 12px;
            font-weight: 600;
        }}
        QPushButton#retryButton:hover {{
            border-color: {tok["warn_fg"]};
        }}
        QPushButton#chartModeBtn {{
            background: transparent;
            color: {muted};
            border: 1px solid transparent;
            border-radius: 6px;
            min-height: 24px;
            padding: 1px 10px;
            font-size: 12px;
            font-weight: 500;
        }}
        QPushButton#chartModeBtn:hover {{
            background: {tok["surface_hover"]};
            color: {ink};
        }}
        QPushButton#chartModeBtn:checked {{
            background: {tok["info_bg"]};
            color: {violet};
            border: 1px solid {border};
            font-weight: 600;
        }}
        QPushButton#chartModeBtn:focus {{
            border: 1px solid {violet};
            outline: none;
        }}
        QLineEdit, QTextEdit {{
            background: {surface};
            color: {ink};
            border: 1px solid {border};
            border-radius: 8px;
            padding: 6px 10px;
            font-family: "Microsoft YaHei UI";
            font-size: 13px;
            selection-background-color: {violet};
            selection-color: {tok["on_accent"]};
        }}
        QLineEdit:focus, QTextEdit:focus {{
            border: 1px solid {violet};
        }}
        QLineEdit:disabled, QTextEdit:disabled {{
            background: {base};
            color: {muted};
        }}
        QTextEdit#chatTranscript {{
            background: {tok["surface_subtle"]};
            border: 1px solid {border};
            border-radius: 12px;
            padding: 8px;
        }}
        QTableWidget, QTableView {{
            background: {base};
            alternate-background-color: {tok["surface_subtle"]};
            border: 1px solid {border};
            border-radius: 8px;
            gridline-color: transparent;
            selection-background-color: {tok["info_bg"]};
            selection-color: {ink};
            outline: 0;
            font-family: "Segoe UI";
            font-size: 13px;
        }}
        QTableWidget::item, QTableView::item {{
            padding: 4px 10px;
            border: none;
        }}
        QTableWidget::item:hover, QTableView::item:hover {{
            background: {tok["surface_hover"]};
        }}
        QTableWidget::item:selected, QTableView::item:selected {{
            background: {tok["info_bg"]};
            color: {ink};
        }}
        QTableWidget::item:focus, QTableView::item:focus {{
            border: 1px solid {violet};
        }}
        QHeaderView::section {{
            background: {surface};
            color: {muted};
            border: none;
            border-bottom: 1px solid {border};
            padding: 7px 10px;
            font-family: "Microsoft YaHei UI";
            font-size: 12px;
            font-weight: 600;
        }}
        QTableCornerButton::section {{
            background: {surface};
            border: none;
            border-bottom: 1px solid {border};
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 8px;
            margin: 4px 0;
        }}
        QScrollBar::handle:vertical {{
            background: {border};
            border-radius: 4px;
            min-height: 24px;
        }}
        QScrollBar::handle:vertical:hover {{
            background: {muted};
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
            background: transparent;
        }}
        QPushButton:disabled, QComboBox:disabled, QSpinBox:disabled {{
            color: {muted};
            background: {base};
            border-color: {border};
        }}
        QPushButton:focus, QSpinBox:focus,
        QPushButton#ghostButton:focus, QPushButton#primaryButton:focus, QPushButton#quotaRefresh:focus {{
            border: 1.5px solid {tok["focus_ring"]};
            outline: none;
        }}
        QComboBox:focus {{
            border: 1px solid {violet};
            outline: none;
        }}
        QGroupBox {{
            color: {ink};
            background: {tok["surface_subtle"]};
            border: 1px solid {border};
            border-radius: 12px;
            margin-top: 12px;
            padding: 16px 12px 12px;
            font-weight: 600;
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 12px;
            padding: 0 6px;
            color: {tok["ink_secondary"]};
        }}
        QLabel#companionFigure {{
            color: {ink};
            font-family: "Segoe UI";
            font-size: 20px;
            font-weight: 600;
        }}
        QFrame#milestoneTile {{
            background: {base};
            border: 1px solid {border};
            border-radius: 8px;
        }}
        QFrame#milestoneTileUnlocked {{
            background: {surface};
            border: 1px solid {border};
            border-radius: 8px;
        }}
        QLabel#milestoneTitle {{
            color: {ink};
            font-size: 13px;
            font-weight: 600;
        }}
        QLabel#milestoneTitleMuted {{
            color: {muted};
            font-size: 13px;
            font-weight: 500;
        }}
    """


_ARROW_CACHE = {}


def _segment_distance(px, py, ax, ay, bx, by):
    vx, vy = bx - ax, by - ay
    denom = vx * vx + vy * vy
    t = max(0.0, min(1.0, ((px - ax) * vx + (py - ay) * vy) / denom)) if denom else 0.0
    return hypot(px - (ax + t * vx), py - (ay + t * vy))


def _encode_png_rgba(width, height, rows):
    raw = b"".join(b"\x00" + bytes(row) for row in rows)

    def chunk(tag, data):
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, level=9))
        + chunk(b"IEND", b"")
    )


def _menu_arrow_url(theme):
    path = _ARROW_CACHE.get(theme)
    if path and path.is_file():
        return path.as_posix()
    _, _, _, _, muted, *_ = PALETTES[theme]
    rgb = tuple(int(muted[i:i + 2], 16) for i in (1, 3, 5))
    size = 24
    half_stroke = 1.15
    rows = []
    for y in range(size):
        row = bytearray()
        py = y + 0.5
        for x in range(size):
            px = x + 0.5
            d = min(
                _segment_distance(px, py, 9.0, 6.2, 15.2, 12.0),
                _segment_distance(px, py, 15.2, 12.0, 9.0, 17.8),
            )
            alpha = max(0.0, min(1.0, half_stroke + 0.65 - d))
            row.extend((rgb[0], rgb[1], rgb[2], round(alpha * 255)))
        rows.append(row)
    target = Path(tempfile.gettempdir()) / f"antigravity-pet-arrow-{theme}-v11.png"
    target.write_bytes(_encode_png_rgba(size, size, rows))
    _ARROW_CACHE[theme] = target
    return target.as_posix()


def style_menu(menu, theme):
    menu.setStyleSheet(menu_style(theme))
    menu.setAttribute(Qt.WA_TranslucentBackground)
    menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    # Retain the QAction wrapper while PySide transfers submenu ownership.
    menu._owner_action = menu.menuAction()
    return menu


def menu_style(theme):
    _, surface, border, ink, muted, violet, _, _ = PALETTES[theme]
    tok = TOKENS[theme]
    arrow_url = _menu_arrow_url(theme)
    return f"""
        QMenu {{
            background: {surface};
            color: {ink};
            border: 1px solid {border};
            border-radius: 10px;
            padding: 6px;
            font-family: "Microsoft YaHei UI";
            font-size: 13px;
        }}
        QMenu::item {{
            background: transparent;
            color: {ink};
            padding: 7px 28px 7px 12px;
            border-radius: 6px;
            margin: 1px 0px;
        }}
        QMenu::item:selected {{
            background: {tok["surface_hover"]};
            color: {ink};
        }}
        QMenu::item:disabled {{
            color: {muted};
        }}
        QMenu::separator {{
            height: 1px;
            background: {border};
            margin: 6px 8px;
        }}
        QMenu::indicator {{
            width: 0px;
            height: 0px;
        }}
        QMenu::right-arrow {{
            image: url("{arrow_url}");
            width: 12px;
            height: 12px;
            margin-right: 6px;
        }}
    """


def badge_style(theme):
    _, surface, border, ink, _, violet, _, _ = PALETTES[theme]
    tok = TOKENS[theme]
    return (
        f"QToolButton {{"
        f" background: {surface}; color: {ink}; border: 1.5px solid {violet};"
        f" border-radius: 18px; font-family: 'Segoe UI';"
        f" font-size: 13px; font-weight: 600; padding: 0 6px; }}"
        f"QToolButton:hover {{ background: {tok['surface_hover']}; }}"
        f"QToolButton:focus {{ border: 2px solid {tok['focus_ring']}; }}"
        f"QToolButton:disabled {{ border-color: {border}; color: {tok['muted_fg']}; }}"
    )


def paint_dial(painter, bounds, theme, fraction, *, detailed, stale=False):
    _, _, border, ink, _, violet, gold, well = PALETTES[theme]
    tok = TOKENS[theme]
    arc_color = tok["stale_gold"] if stale else gold
    painter.setRenderHint(QPainter.Antialiasing)
    center = bounds.center()
    radius = bounds.width() / 2.0
    painter.setPen(QPen(QColor(border), 1.0))
    painter.setBrush(QColor(well))
    painter.drawEllipse(bounds)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(QColor(border if detailed else violet), 1.0))
    painter.drawEllipse(bounds.adjusted(6 if detailed else 4, 6 if detailed else 4,
                                        -6 if detailed else -4, -6 if detailed else -4))
    inset = 18 if detailed else 6
    arc = bounds.adjusted(inset, inset, -inset, -inset)
    painter.setPen(QPen(QColor(border), 5 if detailed else 2, Qt.SolidLine, Qt.RoundCap))
    painter.drawArc(arc, 225 * 16, -270 * 16)
    if fraction is not None and fraction > 0:
        painter.setPen(QPen(QColor(arc_color), 5 if detailed else 2, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(arc, 225 * 16, -round(270 * 16 * min(1.0, fraction)))
    if detailed:
        for i in range(24):
            angle = radians(i * 15)
            major = i % 6 == 0
            length = 5.0 if major else 2.5
            color = arc_color if major else tok["tick_minor"]
            painter.setPen(QPen(QColor(color), 1.2 if major else 1.0, Qt.SolidLine, Qt.RoundCap))
            p1 = QPointF(center.x() + (radius - 7.5) * cos(angle),
                         center.y() + (radius - 7.5) * sin(angle))
            p2 = QPointF(center.x() + (radius - 7.5 - length) * cos(angle),
                         center.y() + (radius - 7.5 - length) * sin(angle))
            painter.drawLine(p1, p2)
    else:
        painter.setPen(QPen(QColor(ink), 1.2))
        for a, b in (((-4, 0), (4, 0)), ((0, -4), (0, 4))):
            painter.drawLine(center + QPointF(*a), center + QPointF(*b))


class Astrolabe(QWidget):
    def __init__(self):
        super().__init__()
        self.theme = "dark"
        self.value = None
        self.label = "剩余额度"
        self.stale = False
        self.setFixedSize(QSize(156, 156))

    def set_reading(self, value, label, *, stale=False):
        self.value = value
        self.label = label
        self.stale = bool(stale)
        suffix = "（缓存或较旧）" if self.stale and value is not None else ""
        self.setAccessibleName(
            f"{label} {value:.0%}{suffix}" if value is not None else "暂无有效额度"
        )
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        paint_dial(
            painter,
            QRectF(self.rect()).adjusted(4, 4, -4, -4),
            self.theme,
            self.value,
            detailed=True,
            stale=self.stale,
        )
        _, _, _, ink, muted, *_ = PALETTES[self.theme]
        painter.setPen(QColor(muted if self.stale and self.value is None else ink))
        value_font = QFont("Segoe UI")
        value_font.setPixelSize(32)
        value_font.setWeight(QFont.DemiBold)
        painter.setFont(value_font)
        painter.drawText(
            QRectF(20, 50, 116, 44),
            Qt.AlignCenter,
            f"{self.value:.0%}" if self.value is not None else "—",
        )
        label_font = QFont("Microsoft YaHei UI")
        label_font.setPixelSize(12)
        painter.setFont(label_font)
        painter.setPen(QColor(muted))
        painter.drawText(QRectF(18, 94, 120, 20), Qt.AlignCenter, self.label)
        painter.end()


def tray_icon():
    brand = Path(__file__).resolve().parent / "branding" / "antigravity.ico"
    if brand.is_file():
        return QIcon(str(brand))
    icon = QIcon()
    for side in (16, 24, 32, 48):
        pixels = QPixmap(side, side)
        pixels.fill(Qt.transparent)
        painter = QPainter(pixels)
        painter.scale(side / 32, side / 32)
        paint_dial(painter, QRectF(1, 1, 30, 30), "dark", 0.7, detailed=False)
        painter.end()
        icon.addPixmap(pixels)
    return icon
