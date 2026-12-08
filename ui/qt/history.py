"""Local History: every save keeps a snapshot, so any earlier version of a file can be viewed
as a diff and restored (File > Local History...).

Snapshots live in <config dir>/history/<id of the file>/<timestamp>.txt, newest 60 per file,
nothing older than 90 days (the newest 5 are always kept). Files over 2 MB are skipped.
Turn off with "local_history": false in settings.json.
"""
import difflib
import hashlib
import json
import os
import time
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton,
    QSplitter, QVBoxLayout,
)

MAX_PER_FILE = 60
MAX_AGE_DAYS = 90
KEEP_ALWAYS = 5
MAX_BYTES = 2 * 1024 * 1024
MAX_DIFF_LINES = 3000


class HistoryStore:
    def __init__(self, config_dir):
        self.root = Path(config_dir) / "history"

    def folder(self, path):
        key = os.path.normcase(os.path.realpath(path))
        return self.root / hashlib.sha1(key.encode("utf-8", "surrogatepass")).hexdigest()[:16]

    def snapshots(self, path):
        """[(timestamp float, file Path)] newest first."""
        folder = self.folder(path)
        found = []
        try:
            for file in folder.glob("*.txt"):
                try:
                    found.append((int(file.stem) / 1_000_000, file))
                except ValueError:
                    continue
        except OSError:
            return []
        return sorted(found, key=lambda x: -x[0])

    def read(self, file):
        with open(file, "r", encoding="utf-8", newline="") as f:
            return f.read()

    def snapshot(self, path, text, when=None):
        """Keep `text` as the newest version of `path` unless it equals the last one."""
        try:
            if len(text) > MAX_BYTES:
                return False
            existing = self.snapshots(path)
            if existing and self.read(existing[0][1]) == text:
                return False
            folder = self.folder(path)
            folder.mkdir(parents=True, exist_ok=True)
            stamp = int((when if when is not None else time.time()) * 1_000_000)
            while (folder / f"{stamp}.txt").exists():
                stamp += 1
            with open(folder / f"{stamp}.txt", "w", encoding="utf-8", newline="") as f:
                f.write(text)
            (folder / "path.json").write_text(
                json.dumps({"path": str(path)}), encoding="utf-8")
            self.prune(path)
            return True
        except (OSError, UnicodeEncodeError):
            return False

    def has_history(self, path):
        return bool(self.snapshots(path))

    def prune(self, path):
        cutoff = time.time() - MAX_AGE_DAYS * 86400
        for index, (stamp, file) in enumerate(self.snapshots(path)):
            if index >= MAX_PER_FILE or (index >= KEEP_ALWAYS and stamp < cutoff):
                try:
                    file.unlink()
                except OSError:
                    pass

    def clear(self, path):
        for _stamp, file in self.snapshots(path):
            try:
                file.unlink()
            except OSError:
                pass


def ago(stamp, now=None):
    seconds = max(0, (now or time.time()) - stamp)
    if seconds < 60:
        return "just now"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {unit}{'s' if n != 1 else ''} ago"


def diff_lines(old, new, old_label, new_label):
    """Unified diff text (list of lines, no trailing newlines), capped."""
    lines = list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                      old_label, new_label, lineterm="", n=3))
    if len(lines) > MAX_DIFF_LINES:
        lines = lines[:MAX_DIFF_LINES] + [f"... diff cut off after {MAX_DIFF_LINES} lines"]
    return lines


class HistoryDialog(QDialog):
    """Pick an old version, see what restoring it would change, restore it."""

    def __init__(self, store, path, current_text, font, parent=None):
        super().__init__(parent)
        self.store, self.path, self.current = store, path, current_text
        self.restored_text = None
        self.setWindowTitle(f"Local History - {Path(path).name}")
        self.resize(980, 600)

        self.list = QListWidget()
        self.list.setMinimumWidth(240)
        self.view = QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.view.setFont(font)
        self.info = QLabel("")
        self.restore_btn = QPushButton("Restore This Version")
        self.clear_btn = QPushButton("Clear History")
        close_btn = QPushButton("Close")

        buttons = QHBoxLayout()
        buttons.addWidget(self.info, 1)
        for b in (self.clear_btn, self.restore_btn, close_btn):
            buttons.addWidget(b)
        splitter = QSplitter()
        splitter.addWidget(self.list)
        splitter.addWidget(self.view)
        splitter.setStretchFactor(1, 1)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Left: saved versions. Right: what would change in the open "
                                "file if you restore that version (red removed, green added)."))
        layout.addWidget(splitter, 1)
        layout.addLayout(buttons)

        self.list.currentRowChanged.connect(self.show_version)
        self.restore_btn.clicked.connect(self.restore)
        self.clear_btn.clicked.connect(self.clear)
        close_btn.clicked.connect(self.reject)
        self.fill()

    def fill(self):
        self.items = self.store.snapshots(self.path)
        self.list.clear()
        for stamp, file in self.items:
            when = datetime.fromtimestamp(stamp).strftime("%d %b %Y  %H:%M:%S")
            try:
                size = file.stat().st_size
            except OSError:
                size = 0
            item = QListWidgetItem(f"{when}\n{ago(stamp)}  -  {size / 1024:.1f} KB")
            self.list.addItem(item)
        has = bool(self.items)
        self.restore_btn.setEnabled(has)
        self.clear_btn.setEnabled(has)
        if has:
            self.list.setCurrentRow(0)
        else:
            self.view.setPlainText("No saved versions yet. A version is kept every time "
                                   "you save this file.")
            self.info.setText("")

    def show_version(self, row):
        self.view.clear()
        if row < 0 or row >= len(self.items):
            return
        stamp, file = self.items[row]
        try:
            old = self.store.read(file)
        except OSError as e:
            self.view.setPlainText(f"Could not read this version: {e}")
            return
        lines = diff_lines(self.current, old, "open file (now)", "this version")
        if not lines:
            self.view.setPlainText("Identical to the open file.")
            self.info.setText("No differences")
            return
        added = sum(1 for l in lines if l.startswith("+") and not l.startswith("+++"))
        removed = sum(1 for l in lines if l.startswith("-") and not l.startswith("---"))
        self.info.setText(f"Restoring: +{added}  -{removed} lines")
        cursor = self.view.textCursor()
        for line in lines:
            fmt = QTextCharFormat()
            if line.startswith("+") and not line.startswith("+++"):
                fmt.setBackground(QColor(46, 160, 67, 70))
            elif line.startswith("-") and not line.startswith("---"):
                fmt.setBackground(QColor(248, 81, 73, 70))
            elif line.startswith("@@"):
                fmt.setForeground(QColor("#4fc1ff"))
            cursor.insertText(line + "\n", fmt)
        self.view.moveCursor(QTextCursor.MoveOperation.Start)

    def restore(self):
        row = self.list.currentRow()
        if 0 <= row < len(self.items):
            try:
                self.restored_text = self.store.read(self.items[row][1])
            except OSError:
                return
            self.accept()

    def clear(self):
        self.store.clear(self.path)
        self.fill()
