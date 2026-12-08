"""Ctrl+Shift+P command palette: fuzzy-search every command and run it."""
import html

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QDialog, QListWidget, QListWidgetItem, QVBoxLayout

from ui.qt.quickopen import MatchDelegate, QuickEdit, HTML_ROLE, fuzzy_match

INDEX_ROLE = Qt.ItemDataRole.UserRole
MAX_RESULTS = 60


def title_html(title, positions, shortcut):
    matched = set(positions)
    out = []
    for i, ch in enumerate(title):
        safe = html.escape(ch)
        if i in matched:
            out.append(f'<span style="color:#ffd700;font-weight:bold">{safe}</span>')
        else:
            out.append(safe)
    text = f'<span style="color:#d4d4d4">{"".join(out)}</span>'
    if shortcut:
        text += f'&nbsp;&nbsp;&nbsp;<span style="color:#808080">{html.escape(shortcut)}</span>'
    return text


class CommandPalette(QDialog):
    """commands: list of (title, shortcut_text, callable)."""
    ran = pyqtSignal(str)

    def __init__(self, commands, parent=None, placeholder="Type a command..."):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.commands = commands
        self.lower = [c[0].lower() for c in commands]

        self.list = QListWidget()
        self.list.setItemDelegate(MatchDelegate(self.list))
        self.edit = QuickEdit(self.list)
        self.edit.setPlaceholderText(placeholder)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.edit)
        layout.addWidget(self.list)
        self.resize(560, 380)

        self.setStyleSheet("""
            QDialog { background: #252526; border: 1px solid #454545; }
            QLineEdit { background: #3c3c3c; color: #d4d4d4; border: 1px solid #007fd4;
                        padding: 5px 8px; font-size: 14px; }
            QListWidget { background: #252526; color: #d4d4d4; border: none; outline: 0;
                          font-size: 13px; }
            QListWidget::item:selected { background: #094771; }
            QListWidget::item:hover:!selected { background: #2a2d2e; }
        """)

        self.edit.textChanged.connect(self.refresh)
        self.edit.returnPressed.connect(self.run_current)
        self.list.itemClicked.connect(lambda _item: self.run_current())
        self.refresh()

    def refresh(self):
        query = self.edit.text().replace(" ", "").lower()
        if not query:
            results = [(i, []) for i in range(len(self.commands))]
        else:
            scored = []
            for i, (title, _sc, _fn) in enumerate(self.commands):
                match = fuzzy_match(query, title, self.lower[i])
                if match:
                    scored.append((match[0], i, match[1]))
            scored.sort(key=lambda x: (-x[0], x[1]))
            results = [(i, pos) for _s, i, pos in scored]

        self.list.clear()
        for i, positions in results[:MAX_RESULTS]:
            title, shortcut, _fn = self.commands[i]
            item = QListWidgetItem()
            item.setData(INDEX_ROLE, i)
            item.setData(HTML_ROLE, title_html(title, positions, shortcut))
            self.list.addItem(item)

        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            empty = QListWidgetItem("No matches")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(empty)

    def run_current(self):
        item = self.list.currentItem()
        index = item.data(INDEX_ROLE) if item else None
        if index is None:
            return
        title, _shortcut, callback = self.commands[index]
        self.accept()                 # close first so the command gets focus back
        self.ran.emit(title)
        callback()

    def show_centered(self):
        parent = self.parentWidget()
        if parent is not None:
            g = parent.geometry()
            self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 70)
        self.show()
        self.edit.setFocus()
