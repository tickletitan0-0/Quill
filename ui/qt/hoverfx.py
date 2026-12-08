"""Animated hover highlights for the tab bar, the menu bar and the sidebar file tree.

Qt style sheets cannot animate, so each widget keeps a small per-item fade value
(0..1) that a QVariantAnimation moves towards 1 under the mouse and back to 0
when it leaves. The highlight is painted on top of (tabs, menu bar) or behind
(tree rows) the normal drawing, so the look of everything else is unchanged.
"""
from PyQt6.QtCore import Qt, QObject, QEvent, QVariantAnimation, QEasingCurve, QTimer, QSize, QPointF
from PyQt6.QtGui import QColor, QPainter, QPen, QPalette
from PyQt6.QtWidgets import (QTabBar, QTabWidget, QMenuBar, QStyledItemDelegate, QAbstractButton,
                             QStyle)

FADE_MS = 140
_hover_color = QColor("#ffffff")
_hover_color.setAlpha(255)


def set_theme(theme):
    """Pick the highlight color from the theme (called whenever the theme changes)."""
    global _hover_color
    _hover_color = QColor(theme.get("hover", theme["chrome_fg"]))


def stylesheet(theme):
    """Flat tabs: all the same size, the selected one is just darker (same color as the editor)."""
    return f"""
QTabBar {{ background: {theme["chrome_bg"]}; border: none; }}
QTabBar::tab {{
    background: {theme["chrome_alt"]}; color: {theme["margin_fg"]};
    padding: 6px 10px 6px 14px; margin: 0; border: none;
    border-right: 1px solid {theme["chrome_bg"]};
}}
QTabBar::tab:selected {{ background: {theme["bg"]}; color: {theme["fg"]}; }}
QSplitter#paneSplitter::handle {{ background: {theme["chrome_alt"]}; }}
"""


class CloseButton(QAbstractButton):
    """A plain thin cross that turns red under the mouse."""

    def __init__(self, bar):
        super().__init__(bar)
        self.bar = bar
        self.hovered = False
        self.setFixedSize(16, 16)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setToolTip("Close")
        self.clicked.connect(self._close)

    def sizeHint(self):
        return QSize(16, 16)

    def _close(self):
        index = self.bar.tabAt(self.bar.mapFromGlobal(self.mapToGlobal(self.rect().center())))
        if index >= 0:
            self.bar.tabCloseRequested.emit(index)

    def enterEvent(self, event):
        self.hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.hovered:
            color = QColor("#f14c4c")
        else:
            color = QColor(_hover_color)
            color.setAlpha(150)
        pen = QPen(color, 1.4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        m = 4.5
        w, h = self.width(), self.height()
        painter.drawLine(QPointF(m, m), QPointF(w - m, h - m))
        painter.drawLine(QPointF(w - m, m), QPointF(m, h - m))
        painter.end()


def _tint(strength, max_alpha):
    color = QColor(_hover_color)
    color.setAlpha(int(max_alpha * strength))
    return color


class Fader(QObject):
    """Tracks one fade value per key; only the hovered key fades in."""

    def __init__(self, on_change, parent=None):
        super().__init__(parent)
        self._on_change = on_change
        self.values = {}
        self.anims = {}
        self.current = None

    def on_change(self):
        try:
            self._on_change()
        except RuntimeError:       # the widget is already gone (app shutting down)
            for anim in self.anims.values():
                anim.stop()
            self.anims.clear()

    def value(self, key):
        return self.values.get(key, 0.0)

    def hover(self, key):
        if key == self.current:
            return
        if self.current is not None:
            self._go(self.current, 0.0)
        self.current = key
        if key is not None:
            self._go(key, 1.0)

    def reset(self):
        for anim in self.anims.values():
            anim.stop()
        self.anims.clear()
        self.values.clear()
        self.current = None
        self.on_change()

    def _go(self, key, target):
        old = self.anims.pop(key, None)
        if old is not None:
            old.stop()
        start = self.values.get(key, 0.0)
        if start == target:
            return
        anim = QVariantAnimation(self)
        anim.setDuration(FADE_MS)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.setStartValue(float(start))
        anim.setEndValue(float(target))
        anim.valueChanged.connect(lambda v, k=key: self._set(k, float(v)))
        anim.finished.connect(lambda k=key, t=target: self._done(k, t))
        self.anims[key] = anim
        anim.start()

    def _set(self, key, value):
        self.values[key] = value
        self.on_change()

    def _done(self, key, target):
        self.anims.pop(key, None)
        if target == 0.0:
            self.values.pop(key, None)
        self.on_change()


class FadeTabBar(QTabBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.fader = Fader(self.update, self)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        index = self.tabAt(event.position().toPoint())
        self.fader.hover(index if index >= 0 else None)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.fader.hover(None)

    def _install_close_buttons(self):
        if not self.tabsClosable():
            return
        side = QTabBar.ButtonPosition(self.style().styleHint(
            QStyle.StyleHint.SH_TabBar_CloseButtonPosition, None, self))
        for index in range(self.count()):
            if not isinstance(self.tabButton(index, side), CloseButton):
                self.setTabButton(index, side, CloseButton(self))

    def tabRemoved(self, index):
        super().tabRemoved(index)
        self.fader.reset()

    def tabInserted(self, index):
        super().tabInserted(index)
        self.fader.reset()
        QTimer.singleShot(0, self._install_close_buttons)   # after Qt adds its own button

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        for index in range(self.count()):
            strength = self.fader.value(index)
            if strength <= 0:
                continue
            # the selected tab is already highlighted, so only tint it faintly
            max_alpha = 14 if index == self.currentIndex() else 34
            painter.fillRect(self.tabRect(index), _tint(strength, max_alpha))
        painter.end()


class FadeTabWidget(QTabWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setTabBar(FadeTabBar(self))


class FadeMenuBar(QMenuBar):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.fader = Fader(self.update, self)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        action = self.actionAt(event.position().toPoint())
        self.fader.hover(action)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.fader.hover(None)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        for action in self.actions():
            strength = self.fader.value(action)
            if strength <= 0:
                continue
            painter.fillRect(self.actionGeometry(action), _tint(strength, 40))
        painter.end()


class FadeItemDelegate(QStyledItemDelegate):
    """Paints an animated hover background behind file tree rows."""

    def __init__(self, view, model, parent=None):
        super().__init__(parent or view)
        self.view = view
        self.model = model
        self.color_for = None      # optional callable(path) -> QColor | None (git status colors)
        self._viewport = view.viewport()
        self.fader = Fader(self._viewport.update, self)
        view.setMouseTracking(True)
        self._viewport.setMouseTracking(True)
        self._viewport.installEventFilter(self)

    def _key(self, index):
        return self.model.filePath(index) if index.isValid() else None

    def eventFilter(self, obj, event):
        if obj is self._viewport:
            try:
                kind = event.type()
                if kind == QEvent.Type.MouseMove:
                    index = self.view.indexAt(event.position().toPoint())
                    self.fader.hover(self._key(index))
                elif kind == QEvent.Type.Leave:
                    self.fader.hover(None)
            except RuntimeError:   # view deleted while the window is closing
                pass
        return False

    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        if self.color_for is not None and index.isValid():
            color = self.color_for(self.model.filePath(index))
            if color is not None:
                option.palette.setColor(QPalette.ColorRole.Text, color)

    def paint(self, painter, option, index):
        strength = self.fader.value(self._key(index))
        if strength > 0:
            # item rect only: the branch arrows are drawn before the delegate and must stay visible
            painter.fillRect(option.rect, _tint(strength, 36))
        super().paint(painter, option, index)
