"""Sublime-style minimap: a zoomed-out, syntax-colored overview of the document
that sits on the right edge of an editor.

- shows a slider for the visible region; click or drag to scroll
- mouse wheel over the minimap scrolls the editor
- follows the theme; toggled by the "minimap" setting (View > Show Minimap)
"""
from PyQt6.QtCore import Qt, QEvent, QTimer, QRectF
from PyQt6.QtGui import QColor, QPainter, QPixmap
from PyQt6.QtWidgets import QApplication, QWidget

CHAR_W = 1          # pixels per character column
LINE_H = 3          # pixels per document line (2px of text + 1px gap)
MAX_COLS = 160      # only the first N columns of a line are drawn
MAX_LINES = 20000   # don't try to render minimaps for absurdly long files


class Minimap(QWidget):
    def __init__(self, editor):
        super().__init__(editor.viewport())
        self.editor = editor
        self.enabled = True
        self.map_width = 110
        self.pixmap = None
        self.pixmap_key = None
        self.top_line = 0          # first document line drawn in the minimap
        self.dragging = False
        self.hover = False
        self.style_colors = {}

        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setAutoFillBackground(False)

        # Rebuilding the picture is the costly part, so it is debounced
        self.rebuild_timer = QTimer(self)
        self.rebuild_timer.setSingleShot(True)
        self.rebuild_timer.setInterval(120)
        self.rebuild_timer.timeout.connect(self.refresh)

        editor.textChanged.connect(self.schedule_rebuild)
        editor.verticalScrollBar().valueChanged.connect(self.update)
        editor.viewport().installEventFilter(self)
        self.reposition()

    # ---------- settings / layout ----------
    def apply_settings(self, enabled, width):
        self.enabled = bool(enabled)
        self.map_width = max(40, min(300, int(width)))
        self.style_colors.clear()
        self.pixmap_key = None
        send = self.editor.SendScintilla
        # keep wrapped / long lines from running underneath the minimap
        send(self.editor.SCI_SETMARGINRIGHT, self.map_width + 2 if self.enabled else 0)
        self.setVisible(self.enabled)
        self.reposition()
        self.schedule_rebuild()

    def eventFilter(self, obj, event):
        if obj is self.editor.viewport() and event.type() == QEvent.Type.Resize:
            self.reposition()
        return False

    def reposition(self):
        vp = self.editor.viewport()
        self.setGeometry(max(0, vp.width() - self.map_width), 0, self.map_width, vp.height())
        self.raise_()
        self.schedule_rebuild()

    def schedule_rebuild(self):
        if self.enabled:
            self.rebuild_timer.start()

    def refresh(self):
        self.pixmap_key = None
        self.update()

    # ---------- geometry helpers ----------
    def _send(self, *args):
        return self.editor.SendScintilla(*args)

    def total_lines(self):
        return self.editor.lines()

    def capacity(self):
        return max(1, self.height() // LINE_H)

    def view_range(self):
        """(first, last) *document* lines currently visible in the editor."""
        e = self.editor
        first_vis = e.firstVisibleLine()
        on_screen = max(1, self._send(e.SCI_LINESONSCREEN))
        first = self._send(e.SCI_DOCLINEFROMVISIBLE, first_vis)
        last = self._send(e.SCI_DOCLINEFROMVISIBLE, first_vis + on_screen)
        return first, min(last, self.total_lines() - 1)

    def compute_top_line(self):
        total, cap = self.total_lines(), self.capacity()
        if total <= cap:
            return 0
        first, last = self.view_range()
        visible = max(1, last - first + 1)
        span = max(1, total - visible)
        ratio = min(1.0, max(0.0, first / span))
        return int(round(ratio * (total - cap)))

    # ---------- rendering ----------
    def theme_colors(self):
        t = self.editor.theme
        return QColor(t["bg"]), QColor(t["fg"]), QColor(t["margin_bg"])

    def style_color(self, style, bg, fg):
        color = self.style_colors.get(style)
        if color is None:
            raw = self._send(self.editor.SCI_STYLEGETFORE, style)
            color = QColor(raw & 0xFF, (raw >> 8) & 0xFF, (raw >> 16) & 0xFF)
            # blend toward the background so the minimap stays subtle
            color = QColor(
                int(color.red() * 0.75 + bg.red() * 0.25),
                int(color.green() * 0.75 + bg.green() * 0.25),
                int(color.blue() * 0.75 + bg.blue() * 0.25))
            self.style_colors[style] = color
        return color

    def build_pixmap(self, top, count):
        e = self.editor
        bg, fg, _ = self.theme_colors()
        dpr = self.devicePixelRatioF()
        pm = QPixmap(int(self.width() * dpr), int(count * LINE_H * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        if count <= 0:
            return pm

        # lexers only style what is on screen; make sure our range is styled
        end_line = min(top + count, self.total_lines() - 1)
        end_pos = self._send(e.SCI_GETLINEENDPOSITION, end_line)
        self._send(e.SCI_COLOURISE, 0, end_pos)

        p = QPainter(pm)
        tab = max(1, e.tabWidth())
        max_cols = min(MAX_COLS, self.width() // CHAR_W)
        get_style = e.SCI_GETSTYLEAT
        send = self._send
        for row in range(count):
            line = top + row
            raw = e.text(line).rstrip("\r\n").encode("utf-8", "replace")
            if not raw.strip():
                continue
            start = send(e.SCI_POSITIONFROMLINE, line)
            y = row * LINE_H
            col = 0
            run_start = None
            run_color = None
            for i, byte in enumerate(raw):
                if col >= max_cols:
                    break
                if 0x80 <= byte < 0xC0:          # UTF-8 continuation byte
                    continue
                if byte == 0x20 or byte == 0x09:
                    if run_start is not None:
                        p.fillRect(run_start * CHAR_W, y, (col - run_start) * CHAR_W,
                                   LINE_H - 1, run_color)
                        run_start = None
                    col += tab - (col % tab) if byte == 0x09 else 1
                    continue
                color = self.style_color(send(get_style, start + i), bg, fg)
                if run_start is not None and color != run_color:
                    p.fillRect(run_start * CHAR_W, y, (col - run_start) * CHAR_W,
                               LINE_H - 1, run_color)
                    run_start = None
                if run_start is None:
                    run_start, run_color = col, color
                col += 1
            if run_start is not None:
                p.fillRect(run_start * CHAR_W, y, (min(col, max_cols) - run_start) * CHAR_W,
                           LINE_H - 1, run_color)
        p.end()
        return pm

    def paintEvent(self, event):
        bg, fg, edge = self.theme_colors()
        p = QPainter(self)
        p.fillRect(self.rect(), bg)
        p.fillRect(0, 0, 1, self.height(), edge)

        total = self.total_lines()
        if total > MAX_LINES:
            p.end()
            return
        self.top_line = self.compute_top_line()
        count = min(total - self.top_line, self.capacity() + 1)

        key = (self.top_line, count, self.width(), self.height(),
               id(self.editor.theme), self.editor.lexer() is not None)
        if self.pixmap is None or key != self.pixmap_key:
            self.pixmap = self.build_pixmap(self.top_line, count)
            self.pixmap_key = key
        p.drawPixmap(0, 0, self.pixmap)

        # viewport slider
        first, last = self.view_range()
        y1 = (first - self.top_line) * LINE_H
        y2 = (last + 1 - self.top_line) * LINE_H
        y1, y2 = max(0, y1), min(self.height(), max(y2, y1 + 6))
        alpha = 70 if (self.hover or self.dragging) else 40
        shade = QColor(fg)
        shade.setAlpha(alpha)
        p.fillRect(QRectF(0, y1, self.width(), y2 - y1), shade)
        p.end()

    # ---------- interaction ----------
    def scroll_to_y(self, y):
        """Center the editor view on the document line under minimap position y."""
        e = self.editor
        line = min(self.total_lines() - 1, max(0, self.top_line + int(y // LINE_H)))
        on_screen = max(1, self._send(e.SCI_LINESONSCREEN))
        vis = self._send(e.SCI_VISIBLEFROMDOCLINE, line)
        e.setFirstVisibleLine(max(0, vis - on_screen // 2))
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.dragging = True
            self.scroll_to_y(event.position().y())

    def mouseMoveEvent(self, event):
        if self.dragging:
            self.scroll_to_y(event.position().y())

    def mouseReleaseEvent(self, event):
        self.dragging = False
        self.update()

    def enterEvent(self, event):
        self.hover = True
        self.update()

    def leaveEvent(self, event):
        self.hover = False
        self.update()

    def wheelEvent(self, event):
        QApplication.sendEvent(self.editor.viewport(), event)
