"""A non-activating readout. Only FocusSession owns phase transitions."""
from math import ceil

from PySide6.QtCore import QEvent, QRect, QTimer, Qt
from PySide6.QtGui import QColor, QFontDatabase, QGuiApplication, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from star_card_style import PALETTES


def position(area, pet, size, obstacles=()):
    """Try the anchor first, then edges of each free interval in logical pixels."""
    w, h = size.width(), size.height()
    if area.width() < w or area.height() < h:
        return None
    blocks = [pet, *obstacles]
    xs = [pet.center().x() - w // 2, area.left(), area.right() - w + 1]
    ys = [pet.top() - h - 8, pet.bottom() + 9, pet.center().y() - h // 2,
          area.top(), area.bottom() - h + 1]
    for block in blocks:
        xs.extend((block.left() - w - 8, block.right() + 9))
        ys.extend((block.top() - h - 8, block.bottom() + 9))
    def distance(rect):
        delta = rect.center() - pet.center()
        return delta.x() ** 2 + delta.y() ** 2

    candidates = (QRect(x, y, w, h) for y in dict.fromkeys(ys) for x in dict.fromkeys(xs))
    return min((r for r in candidates if area.contains(r) and not any(
        r.intersects(b.adjusted(-7, -7, 7, 7)) for b in blocks)), key=distance, default=None)


class _PhaseButton(QPushButton):
    """Latch the phase generation once on real MouseButtonPress, not on drag re-entry."""

    def __init__(self, text, session, command):
        super().__init__(text)
        self._session = session
        self._command = command
        self._press_phase = None
        self._press_active = False
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._on_clicked)

    def invalidate_press(self):
        if self._press_active:
            self._press_phase = -1
            self._press_active = False
        self.setDown(False)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and not self._press_active:
            self._press_active = True
            self._press_phase = self._session.state.generation
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        try:
            super().mouseReleaseEvent(event)
        finally:
            if event.button() == Qt.LeftButton:
                self._press_active = False
                self._press_phase = None

    def event(self, ev):
        kind = ev.type()
        if kind in (QEvent.UngrabMouse, QEvent.Hide):
            self.invalidate_press()
        elif kind == QEvent.Show:
            self._press_active = False
            self._press_phase = None
        return super().event(ev)

    def _on_clicked(self):
        if self._press_phase == -1:
            return
        phase = self._press_phase if self._press_active else self._session.state.generation
        if phase is None or phase < 0:
            return
        self._session.command(self._command, generation=phase)


class FocusCapsule(QWidget):
    def __init__(self, session):
        super().__init__(session.pet, Qt.Tool | Qt.FramelessWindowHint |
                         Qt.WindowDoesNotAcceptFocus | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("专注倒计时")
        self.session = session
        self.bound = None
        self.watched = set()
        self.colors = None
        self.progress = 0
        self.tick = QTimer(self, interval=1000)
        self.tick.timeout.connect(self.refresh)
        self.pending = QTimer(self, singleShot=True)
        self.pending.timeout.connect(self.sync)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(13, 5, 9, 7)
        layout.setSpacing(5)
        self.kind = QLabel()
        self.clock = QLabel()
        self.clock.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.pause = _PhaseButton("暂停", session, session.state.toggle)
        self.stop = _PhaseButton("结束", session, session.state.cancel)
        for widget in (self.kind, self.clock, self.pause, self.stop):
            layout.addWidget(widget)

    def refresh(self):
        state = self.session.state
        left = state.remaining()
        minutes, seconds = divmod(ceil(left), 60)
        self.clock.setText(f"{minutes:02d}:{seconds:02d}")
        self.progress = 1 - left / max(1, state.duration * 60)
        self.update()

    def paintEvent(self, event):
        bg, border, accent = self.colors
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor(border))
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 16, 16)
        width = self.width() - 32
        painter.fillRect(16, self.height()-5, width, 2, QColor(border))
        painter.fillRect(16, self.height()-5, round(width*self.progress), 2, QColor(accent))

    def queue(self, *_):
        if not self.session.closed and not self.pending.isActive():
            self.pending.start(0)

    def eventFilter(self, obj, event):
        kind = event.type()
        if obj == self.session.pet and kind == QEvent.Hide:
            self.hide()
        if kind in (QEvent.Show, QEvent.Hide, QEvent.Move, QEvent.Resize, QEvent.WindowStateChange,
                    QEvent.ScreenChangeInternal, QEvent.DevicePixelRatioChange, QEvent.FontChange):
            self.queue()
        return False

    def showEvent(self, event):
        super().showEvent(event)
        if not self.session.closed and self.session.state.deadline is not None:
            self.refresh()
            self.tick.start()

    def hideEvent(self, event):
        self.tick.stop()
        self.pause.invalidate_press()
        self.stop.invalidate_press()
        super().hideEvent(event)

    def bind(self, screen, widgets):
        for widget in self.watched - widgets:
            widget.removeEventFilter(self)
        for widget in widgets - self.watched:
            widget.installEventFilter(self)
        self.watched = widgets
        if screen == self.bound:
            return
        if self.bound:
            try:
                self.bound.availableGeometryChanged.disconnect(self.queue)
                self.bound.logicalDotsPerInchChanged.disconnect(self.queue)
            except RuntimeError:
                pass
        self.bound = screen
        if screen:
            screen.availableGeometryChanged.connect(self.queue)
            screen.logicalDotsPerInchChanged.connect(self.queue)

    def shutdown(self):
        self.pending.stop()
        self.tick.stop()
        self.bind(None, set())
        self.hide()
        self.deleteLater()

    def sync(self):
        self.pending.stop()
        s = self.session
        p, state = s.pet, s.state
        if s.closed or getattr(p, "closing", False) or not state.kind:
            self.hide()
            self.bind(None, set())
            return
        screen = (getattr(p, "dock_screen", None) or QGuiApplication.screenAt(p.frameGeometry().center())
                  or p.screen())
        others = set(getattr(getattr(p, "stars", None), "windows", {}).values())
        bubble = getattr(p, "reaction_bubble", None)
        if bubble:
            others.add(bubble)
        self.bind(screen, others | {p})
        if (not screen or not p.isVisible() or p.isMinimized()
                or getattr(getattr(s.controls, "fullscreen_controller", None), "yielded", False)):
            self.hide()
            return
        options = s.controls.preferences.options
        if bool(self.windowFlags() & Qt.WindowStaysOnTopHint) != options.always_on_top:
            self.setWindowFlag(Qt.WindowStaysOnTopHint, options.always_on_top)
        theme = options.theme
        bg, soft, border, ink, _, accent, *_ = PALETTES[theme]
        costume = getattr(p, "costume_accent", None)
        if costume:
            accent = costume[theme == "light"]
        if self.colors != (bg, border, accent):
            self.colors = bg, border, accent
            self.setStyleSheet(f"QLabel {{color:{ink}; background: transparent}}"
                               f"QPushButton {{color:{ink}; background:{soft}; padding:3px 7px;"
                               f"border:1px solid {border}; border-radius:9px}}"
                               f"QPushButton:hover {{border-color:{accent}}}")
        running = state.deadline is not None
        self.kind.setText(state.kind)
        self.pause.setText("暂停" if running else "继续")
        for button in (self.pause, self.stop):
            description = button.text() + "本轮" + state.kind
            button.setAccessibleName(description)
            button.setToolTip(description)
        self.refresh()
        self.clock.setFixedWidth(self.clock.fontMetrics().horizontalAdvance("120:00") + 3)
        self.setFixedSize(self.sizeHint())
        rect = position(screen.availableGeometry(), p.frameGeometry(), self.size(),
                        [w.frameGeometry() for w in others if w.isVisible()])
        if rect is None:
            self.hide()
            return
        if self.geometry() != rect:
            self.setGeometry(rect)
        if not self.isVisible():
            self.show()
        if running and self.isVisible():
            if not self.tick.isActive():
                self.tick.start()
        else:
            self.tick.stop()
