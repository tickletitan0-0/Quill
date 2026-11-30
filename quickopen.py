"""Ctrl+P "Go to File": scan the project folder and fuzzy-match file paths."""
import html
import os
from pathlib import Path

from PyQt6.QtCore import Qt, QRectF, QSize, pyqtSignal
from PyQt6.QtGui import QTextDocument
from PyQt6.QtWidgets import (
    QApplication, QDialog, QLineEdit, QListWidget, QListWidgetItem,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QVBoxLayout,
)

IGNORED_DIRS = {
    "node_modules", "__pycache__", "venv", "env", "dist", "build",
    "target", "site-packages",
}
SKIP_EXTENSIONS = {
    ".pyc", ".pyo", ".class", ".o", ".obj", ".exe", ".dll", ".so", ".dylib",
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".webp", ".svg",
    ".zip", ".gz", ".tar", ".7z", ".rar", ".pdf", ".mp3", ".mp4", ".wav",
    ".mov", ".avi", ".ttf", ".otf", ".woff", ".woff2", ".db", ".sqlite",
}
MAX_FILES = 20000
MAX_RESULTS = 50

HTML_ROLE = Qt.ItemDataRole.UserRole + 1
PATH_ROLE = Qt.ItemDataRole.UserRole


# ---------- scanning ----------
def scan_files(root):
    """Return relative paths (with '/') of the files under root."""
    root = str(root)
    files = []
    for dirpath, dirnames, filenames in os.walk(root):
        # skip hidden folders (.git, .venv, ...) and well-known junk
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d not in IGNORED_DIRS
        )
        for name in sorted(filenames):
            if os.path.splitext(name)[1].lower() in SKIP_EXTENSIONS:
                continue
            rel = os.path.relpath(os.path.join(dirpath, name), root)
            files.append(rel.replace(os.sep, "/"))
            if len(files) >= MAX_FILES:
                return files
    return files


# ---------- fuzzy matching ----------
def _score(query, text, positions):
    name_start = text.rfind("/") + 1
    score = 0.0
    prev = -2
    for p in positions:
        score += 10
        if p == prev + 1:
            score += 15                                   # consecutive letters
        if p == 0 or text[p - 1] in "/_-. ":
            score += 12                                   # start of a word
        elif text[p].isupper() and text[p - 1].islower():
            score += 8                                    # camelCase boundary
        if p >= name_start:
            score += 6                                    # inside the file name
        prev = p
    score -= (positions[-1] - positions[0]) * 0.3         # spread-out matches
    score -= len(text) * 0.2                              # prefer shorter paths
    return score


def fuzzy_match(query, text, lower=None):
    """Return (score, positions) if every query letter appears in order, else None.

    `query` must already be lower-case with no spaces.
    """
    t = lower if lower is not None else text.lower()
    q = query
    name_start = t.rfind("/") + 1

    candidates = []

    # 1) the query appears as one contiguous chunk (best case)
    idx = t.rfind(q, name_start)
    if idx == -1:
        idx = t.find(q)
    if idx != -1:
        candidates.append(list(range(idx, idx + len(q))))

    # 2) letters in order, matched left-to-right
    pos, i = [], 0
    for ch in q:
        i = t.find(ch, i)
        if i == -1:
            break
        pos.append(i)
        i += 1
    else:
        candidates.append(pos)

    # 3) letters in order, matched right-to-left (prefers the file name)
    if candidates:
        pos, i = [], len(t)
        for ch in reversed(q):
            i = t.rfind(ch, 0, i)
            if i == -1:
                break
            pos.append(i)
        else:
            pos.reverse()
            candidates.append(pos)

    if not candidates:
        return None
    return max(((_score(q, text, p), p) for p in candidates), key=lambda x: x[0])


def build_html(rel, positions):
    """File name first (bold-ish), folder dimmed, matched letters highlighted."""
    matched = set(positions)
    name_start = rel.rfind("/") + 1

    def run(chunk, offset):
        out = []
        for i, ch in enumerate(chunk):
            safe = html.escape(ch)
            if offset + i in matched:
                out.append(f'<span style="color:#ffd700;font-weight:bold">{safe}</span>')
            else:
                out.append(safe)
        return "".join(out)

    text = f'<span style="color:#d4d4d4">{run(rel[name_start:], name_start)}</span>'
    folder = rel[:name_start]
    if folder:
        text += f'&nbsp;&nbsp;<span style="color:#808080">{run(folder, 0)}</span>'
    return text


# ---------- UI ----------
class MatchDelegate(QStyledItemDelegate):
    """Draws each result from its HTML so matched letters can be highlighted."""

    def paint(self, painter, option, index):
        text = index.data(HTML_ROLE)
        if not text:
            super().paint(painter, option, index)
            return

        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.text = ""
        widget = opt.widget
        style = widget.style() if widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, widget)

        doc = QTextDocument()
        doc.setDefaultFont(opt.font)
        doc.setHtml(text)
        height = doc.size().height()
        painter.save()
        painter.translate(opt.rect.left() + 8, opt.rect.top() + (opt.rect.height() - height) / 2)
        doc.drawContents(painter, QRectF(0, 0, opt.rect.width() - 16, height))
        painter.restore()

    def sizeHint(self, option, index):
        return QSize(0, 28)


class QuickEdit(QLineEdit):
    """Search box that forwards Up/Down to the results list."""

    def __init__(self, list_widget):
        super().__init__()
        self.list_widget = list_widget

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down,
                           Qt.Key.Key_PageUp, Qt.Key.Key_PageDown):
            self.list_widget.keyPressEvent(event)
        else:
            super().keyPressEvent(event)


class QuickOpen(QDialog):
    """Popup: type to filter, Up/Down to move, Enter to open, Esc to cancel."""
    chosen = pyqtSignal(object)   # emits the absolute Path

    def __init__(self, root, open_paths=(), parent=None):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.root = Path(root)
        self.files = scan_files(self.root)
        self.lower = [f.lower() for f in self.files]

        # Files that are already open come first when the box is empty
        known = set(self.files)
        self.recent = []
        for p in open_paths:
            try:
                rel = Path(p).resolve().relative_to(self.root.resolve()).as_posix()
            except (ValueError, OSError):
                continue
            if rel in known and rel not in self.recent:
                self.recent.append(rel)

        self.list = QListWidget()
        self.list.setItemDelegate(MatchDelegate(self.list))
        self.list.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.edit = QuickEdit(self.list)
        self.edit.setPlaceholderText(f"Go to file in {self.root.name or self.root}...")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)
        layout.addWidget(self.edit)
        layout.addWidget(self.list)
        self.resize(640, 380)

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
        self.edit.returnPressed.connect(self.accept_current)
        self.list.itemActivated.connect(lambda _item: self.accept_current())
        self.list.itemClicked.connect(lambda _item: self.accept_current())
        self.refresh()

    def refresh(self):
        query = self.edit.text().replace(" ", "").lower()

        if not query:
            recent = set(self.recent)
            ordered = self.recent + [f for f in self.files if f not in recent]
            results = [(rel, []) for rel in ordered[:MAX_RESULTS]]
        else:
            scored = []
            for rel, low in zip(self.files, self.lower):
                match = fuzzy_match(query, rel, low)
                if match:
                    scored.append((match[0], rel, match[1]))
            scored.sort(key=lambda x: (-x[0], len(x[1]), x[1]))
            results = [(rel, pos) for _score_, rel, pos in scored[:MAX_RESULTS]]

        self.list.clear()
        for rel, positions in results:
            item = QListWidgetItem()
            item.setData(PATH_ROLE, rel)
            item.setData(HTML_ROLE, build_html(rel, positions))
            item.setToolTip(rel)
            self.list.addItem(item)

        if results:
            self.list.setCurrentRow(0)
        else:
            empty = QListWidgetItem("No matching files" if self.files else "This folder has no files")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.list.addItem(empty)

    def accept_current(self):
        item = self.list.currentItem()
        rel = item.data(PATH_ROLE) if item else None
        if not rel:
            return
        self.chosen.emit(self.root / rel)
        self.accept()

    def show_centered(self):
        parent = self.parentWidget()
        if parent is not None:
            g = parent.geometry()
            self.move(g.x() + (g.width() - self.width()) // 2, g.y() + 70)
        self.show()
        self.edit.setFocus()
