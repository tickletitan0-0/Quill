"""Ctrl+Shift+F "Find in Files": search the project folder, results grouped by file."""
import os
import re
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from quickopen import scan_files

MAX_MATCHES = 5000
MAX_FILE_BYTES = 2_000_000
MAX_LINE_CHARS = 200

STYLE = """
FindInFiles { background: #252526; }
QLineEdit { background: #3c3c3c; color: #d4d4d4; border: 1px solid #3c3c3c;
            padding: 3px 6px; border-radius: 2px; selection-background-color: #264f78; }
QLineEdit:focus { border: 1px solid #007fd4; }
QPushButton { background: transparent; color: #d4d4d4; border: 1px solid transparent;
              padding: 3px 8px; border-radius: 2px; }
QPushButton:hover { background: #3a3d41; }
QPushButton:checked { background: #0e639c; border: 1px solid #007fd4; }
QLabel { color: #c5c5c5; }
QTreeWidget { background: #1e1e1e; color: #d4d4d4; border: none; outline: 0; }
QTreeWidget::item:selected { background: #094771; }
"""


class SearchWorker(QThread):
    """Walks the files in the background so the UI never freezes."""
    fileResult = pyqtSignal(str, list)    # relative path, [(line_no, col, length, text)]
    done = pyqtSignal(int, int, bool)     # matches, files with matches, hit the limit

    def __init__(self, root, pattern):
        super().__init__()
        self.root = Path(root)
        self.pattern = pattern
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        total = files_hit = 0
        limited = False
        for rel in scan_files(self.root):
            if self._cancel:
                break
            full = self.root / rel
            try:
                if full.stat().st_size > MAX_FILE_BYTES:
                    continue
                data = full.read_bytes()
                if b"\0" in data[:4096]:
                    continue                       # binary
                text = data.decode("utf-8")
            except (OSError, UnicodeDecodeError):
                continue

            hits = []
            for number, line in enumerate(text.splitlines(), 1):
                for match in self.pattern.finditer(line):
                    if match.end() == match.start():
                        continue                   # skip empty regex matches
                    hits.append((number, match.start(), match.end() - match.start(), line))
                    total += 1
                    if total >= MAX_MATCHES:
                        limited = True
                        break
                if limited:
                    break
            if hits:
                files_hit += 1
                self.fileResult.emit(rel, hits)
            if limited:
                break
        self.done.emit(total, files_hit, limited)


class SearchEdit(QLineEdit):
    escapePressed = pyqtSignal()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.escapePressed.emit()
        else:
            super().keyPressEvent(event)


class FindInFiles(QWidget):
    openRequested = pyqtSignal(object, int, int, int)   # path, line, column, length
    closeRequested = pyqtSignal()

    def __init__(self, get_root, parent=None):
        super().__init__(parent)
        self.get_root = get_root          # callable returning the project Path (or None)
        self.worker = None
        self.root = None
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)

        self.edit = SearchEdit()
        self.edit.setPlaceholderText("Find in files")
        self.regex_btn = self._toggle(".*", "Regular expression")
        self.case_btn = self._toggle("Aa", "Match case")
        self.word_btn = self._toggle("W", "Whole word")
        search_btn = QPushButton("Search")
        self.status = QLabel("")

        top = QHBoxLayout()
        top.addWidget(self.edit, 1)
        for w in (self.regex_btn, self.case_btn, self.word_btn, search_btn):
            top.addWidget(w)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setUniformRowHeights(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.status)
        layout.addWidget(self.tree, 1)

        self.edit.returnPressed.connect(self.search)
        self.edit.escapePressed.connect(self.closeRequested)
        search_btn.clicked.connect(self.search)
        self.tree.itemActivated.connect(self.on_item)
        self.tree.itemClicked.connect(self.on_item)

    def _toggle(self, text, tip):
        btn = QPushButton(text)
        btn.setCheckable(True)
        btn.setToolTip(tip)
        btn.setFixedWidth(32)
        return btn

    def focus_search(self, text=""):
        if text and "\n" not in text and "\r" not in text:
            self.edit.setText(text)
        self.edit.setFocus()
        self.edit.selectAll()

    # ---------- searching ----------
    def build_pattern(self):
        text = self.edit.text()
        if not self.regex_btn.isChecked():
            text = re.escape(text)
            if self.word_btn.isChecked():
                text = rf"\b{text}\b"
        flags = 0 if self.case_btn.isChecked() else re.IGNORECASE
        return re.compile(text, flags)

    def search(self):
        self.stop()
        self.tree.clear()
        if not self.edit.text():
            self.status.setText("")
            return
        self.root = self.get_root()
        if self.root is None:
            self.status.setText("Open a folder first (Ctrl+Shift+O)")
            return
        try:
            pattern = self.build_pattern()
        except re.error as e:
            self.status.setText(f"Bad regex: {e}")
            return

        self.status.setText("Searching...")
        self.worker = SearchWorker(self.root, pattern)
        self.worker.fileResult.connect(self.add_file)
        self.worker.done.connect(self.on_done)
        self.worker.start()

    def stop(self):
        if self.worker is not None:
            self.worker.cancel()
            self.worker.wait()
            self.worker = None

    def add_file(self, rel, hits):
        parent = QTreeWidgetItem(self.tree, [f"{rel}  ({len(hits)})"])
        parent.setData(0, Qt.ItemDataRole.UserRole, (rel, 1, 0, 0))
        parent.setForeground(0, self.palette().link())
        for number, col, length, line in hits:
            shown = line.strip()
            if len(shown) > MAX_LINE_CHARS:
                shown = shown[:MAX_LINE_CHARS] + "…"
            child = QTreeWidgetItem(parent, [f"{number}:  {shown}"])
            child.setData(0, Qt.ItemDataRole.UserRole, (rel, number, col, length))
            child.setToolTip(0, f"{rel}:{number}:{col + 1}")
        if self.tree.topLevelItemCount() <= 20:
            parent.setExpanded(True)

    def on_done(self, total, files_hit, limited):
        if total == 0:
            self.status.setText("No matches")
        else:
            extra = f" (stopped at {MAX_MATCHES})" if limited else ""
            self.status.setText(f"{total} matches in {files_hit} files{extra}")

    def on_item(self, item, _column=0):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data or self.root is None:
            return
        rel, line, col, length = data
        self.openRequested.emit(self.root / rel, line, col, length)

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)
