import re

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QLabel
)

STYLE = """
FindBar { background: #252526; }
QLineEdit {
    background: #3c3c3c; color: #d4d4d4; border: 1px solid #3c3c3c;
    padding: 3px 6px; border-radius: 2px; selection-background-color: #264f78;
}
QLineEdit:focus { border: 1px solid #007fd4; }
QPushButton {
    background: transparent; color: #d4d4d4; border: 1px solid transparent;
    padding: 3px 8px; border-radius: 2px;
}
QPushButton:hover { background: #3a3d41; }
QPushButton:checked { background: #0e639c; border: 1px solid #007fd4; }
QPushButton:disabled { color: #6b6b6b; }
QLabel { color: #c5c5c5; }
"""


class SearchEdit(QLineEdit):
    """Line edit: Enter = next, Shift+Enter = previous, Esc = close."""
    nextRequested = pyqtSignal()
    prevRequested = pyqtSignal()
    closeRequested = pyqtSignal()

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.prevRequested.emit()
            else:
                self.nextRequested.emit()
        elif key == Qt.Key.Key_Escape:
            self.closeRequested.emit()
        else:
            super().keyPressEvent(event)


class FindBar(QWidget):
    """Find / Replace bar shown at the bottom of the window."""

    def __init__(self, get_editor, parent=None):
        super().__init__(parent)
        self.get_editor = get_editor      # callable returning the current Editor
        self._matched_editor = None       # editor whose selection is a fresh match
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)

        # --- widgets ---
        self.find_edit = SearchEdit()
        self.find_edit.setPlaceholderText("Find")
        self.replace_edit = SearchEdit()
        self.replace_edit.setPlaceholderText("Replace")

        self.regex_btn = self._toggle(".*", "Regular expression")
        self.case_btn = self._toggle("Aa", "Match case")
        self.word_btn = self._toggle("W", "Whole word (not used with regex)")

        prev_btn = QPushButton("↑")
        prev_btn.setToolTip("Previous match (Shift+Enter)")
        next_btn = QPushButton("↓")
        next_btn.setToolTip("Next match (Enter)")
        close_btn = QPushButton("✕")
        close_btn.setToolTip("Close (Esc)")
        self.status = QLabel("")
        self.status.setMinimumWidth(90)

        replace_btn = QPushButton("Replace")
        replace_all_btn = QPushButton("Replace All")

        # --- layout ---
        top = QHBoxLayout()
        top.addWidget(self.find_edit, 1)
        for w in (self.regex_btn, self.case_btn, self.word_btn,
                  prev_btn, next_btn, self.status, close_btn):
            top.addWidget(w)

        self.replace_row = QWidget()
        bottom = QHBoxLayout(self.replace_row)
        bottom.setContentsMargins(0, 0, 0, 0)
        bottom.addWidget(self.replace_edit, 1)
        bottom.addWidget(replace_btn)
        bottom.addWidget(replace_all_btn)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.replace_row)

        # --- signals ---
        self.find_edit.textChanged.connect(self.on_text_changed)
        self.find_edit.nextRequested.connect(lambda: self.find(True))
        self.find_edit.prevRequested.connect(lambda: self.find(False))
        self.find_edit.closeRequested.connect(self.hide_bar)
        self.replace_edit.nextRequested.connect(self.replace_one)
        self.replace_edit.closeRequested.connect(self.hide_bar)

        next_btn.clicked.connect(lambda: self.find(True))
        prev_btn.clicked.connect(lambda: self.find(False))
        close_btn.clicked.connect(self.hide_bar)
        replace_btn.clicked.connect(self.replace_one)
        replace_all_btn.clicked.connect(self.replace_all)

        self.regex_btn.toggled.connect(self.on_regex_toggled)
        self.case_btn.toggled.connect(self.on_text_changed)
        self.word_btn.toggled.connect(self.on_text_changed)

    def _toggle(self, text, tip):
        btn = QPushButton(text)
        btn.setCheckable(True)
        btn.setToolTip(tip)
        btn.setFixedWidth(32)
        return btn

    # ---------- show / hide ----------
    def show_bar(self, replace=False):
        editor = self.get_editor()
        if editor is not None and editor.hasSelectedText():
            selected = editor.selectedText()
            if "\n" not in selected and "\r" not in selected:
                if self.regex_btn.isChecked():
                    selected = re.escape(selected)
                self.find_edit.setText(selected)

        self.replace_row.setVisible(replace)
        self.show()
        field = self.replace_edit if replace else self.find_edit
        self.find_edit.setFocus()
        self.find_edit.selectAll()
        if replace:
            field.setFocus()

    def hide_bar(self):
        self.hide()
        editor = self.get_editor()
        if editor is not None:
            editor.setFocus()

    # ---------- searching ----------
    def _options(self):
        regex = self.regex_btn.isChecked()
        case = self.case_btn.isChecked()
        word = self.word_btn.isChecked() and not regex
        return regex, case, word

    def _set_status(self, text, error=False):
        color = "#f48771" if error else "#c5c5c5"
        self.status.setStyleSheet(f"color: {color};")
        self.status.setText(text)

    def on_regex_toggled(self, checked):
        self.word_btn.setEnabled(not checked)
        self.on_text_changed()

    def on_text_changed(self, *_):
        """Incremental search: re-find starting from the current match."""
        self.find(True, from_start=True)

    def step(self, forward=True):
        """Used by F3 / Shift+F3: open the bar if there's nothing to search for."""
        if not self.find_edit.text():
            self.show_bar(False)
        else:
            self.find(forward)

    def find(self, forward=True, from_start=False):
        editor = self.get_editor()
        text = self.find_edit.text()
        if editor is None or not text:
            self._matched_editor = None
            self._set_status("")
            return False

        regex, case, word = self._options()

        # Continue from the current match so we don't find it again
        line, index = -1, -1
        l1, i1, l2, i2 = editor.getSelection()
        if l1 != -1:
            line, index = (l1, i1) if (from_start or not forward) else (l2, i2)

        try:
            found = editor.findFirst(
                text, regex, case, word,
                True,      # wrap around
                forward, line, index,
                True,      # show (unfold)
                False,     # posix
                True,      # c++11 regex engine
            )
        except Exception:
            found = False

        self._matched_editor = editor if found else None
        self._set_status("" if found else "No matches", error=not found)
        return found

    # ---------- replacing ----------
    def replace_one(self):
        editor = self.get_editor()
        if editor is None or not self.find_edit.text():
            return
        if self._matched_editor is editor and editor.hasSelectedText():
            editor.replace(self.replace_edit.text())
            self._matched_editor = None
        self.find(True)

    def replace_all(self):
        editor = self.get_editor()
        text = self.find_edit.text()
        if editor is None or not text:
            return

        regex, case, word = self._options()
        replacement = self.replace_edit.text()
        count = 0

        editor.beginUndoAction()   # whole Replace All = one undo step
        try:
            found = editor.findFirst(
                text, regex, case, word,
                False,         # no wrap: we start from the top
                True, 0, 0,
                False, False, True,
            )
            while found and count < 100000:
                if not editor.hasSelectedText():   # empty regex match: stop
                    break
                editor.replace(replacement)
                count += 1
                found = editor.findNext()
        except Exception:
            pass
        finally:
            editor.endUndoAction()

        self._matched_editor = None
        if count:
            self._set_status(f"{count} replaced")
        else:
            self._set_status("No matches", error=True)
