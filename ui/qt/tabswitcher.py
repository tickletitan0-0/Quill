"""Ctrl+Tab: pick among the open tabs, most recently used first.

Hold Ctrl and press Tab (Shift+Tab goes backwards) to move through the list;
releasing Ctrl jumps to the highlighted tab. A quick Ctrl+Tab flips between the last two tabs.
"""
from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QDialog, QListWidget, QListWidgetItem, QVBoxLayout

ITEM_ROLE = Qt.ItemDataRole.UserRole


class TabSwitcher(QDialog):
    chosen = pyqtSignal(object)

    def __init__(self, items, forward, theme, parent=None):
        """items: [(label, tooltip, object)] in most-recently-used order."""
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.list = QListWidget()
        self.list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for label, tip, obj in items:
            item = QListWidgetItem(label)
            item.setToolTip(tip)
            item.setData(ITEM_ROLE, obj)
            self.list.addItem(item)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(self.list)
        rows = self.list.count()
        self.resize(420, min(rows, 12) * 24 + 20)
        self.row = (1 if forward else rows - 1) if rows > 1 else 0
        self.list.setCurrentRow(self.row)
        self.setStyleSheet(f"""
            QDialog {{ background: {theme['chrome_bg']}; border: 1px solid {theme['chrome_alt']}; }}
            QListWidget {{ background: {theme['chrome_bg']}; color: {theme['chrome_fg']};
                           border: none; outline: 0; font-size: 13px; }}
            QListWidget::item {{ padding: 3px 8px; }}
            QListWidget::item:selected {{ background: {theme['selection']};
                                          color: {theme['selection_fg']}; }}
        """)
        self.list.itemClicked.connect(lambda _i: self.finish())

    def step(self, delta):
        rows = self.list.count()
        if rows:
            self.row = (self.row + delta) % rows
            self.list.setCurrentRow(self.row)

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Tab, Qt.Key.Key_Down):
            self.step(1)
        elif key in (Qt.Key.Key_Backtab, Qt.Key.Key_Up):
            self.step(-1)
        elif key == Qt.Key.Key_Escape:
            self.close()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish()

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Control:
            self.finish()

    def finish(self):
        item = self.list.currentItem()
        obj = item.data(ITEM_ROLE) if item is not None else None
        self.close()
        if obj is not None:
            self.chosen.emit(obj)

    def show_centered(self):
        parent = self.parentWidget()
        if parent is not None:
            g = parent.geometry()
            self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 90)
        self.show()
        self.setFocus()
        if not QApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.ControlModifier:
            QTimer.singleShot(0, self.finish)     # Ctrl was already released: act like a tap
