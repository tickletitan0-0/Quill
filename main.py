import json
import os
import re
import shutil
import sys
from pathlib import Path

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QFileDialog, QMessageBox, QTabWidget,
    QWidget, QVBoxLayout, QDockWidget, QTreeView, QLabel, QInputDialog, QMenu,
)
from PyQt6.QtCore import Qt, QByteArray, QEvent, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QFont, QColor, QAction, QKeySequence, QPalette, QFileSystemModel, QIcon,
    QShortcut, QDesktopServices, QGuiApplication,
)
from PyQt6.Qsci import (
    QsciScintilla, QsciLexerPython, QsciLexerJavaScript, QsciLexerHTML,
    QsciLexerCSS, QsciLexerJSON, QsciLexerCPP, QsciLexerJava,
    QsciLexerMarkdown, QsciLexerSQL, QsciLexerXML, QsciLexerYAML,
    QsciLexerBash,
)

from findbar import FindBar
from quickopen import QuickOpen
from palette import CommandPalette
from findinfiles import FindInFiles
from minimap import Minimap
import build
import crash
import fileio
import singleton
from fontdialog import FontDialog
import snippets
from settings import Settings
import themes
import highlight
import hoverfx

# File extension -> lexer class
LEXERS = {
    ".py": QsciLexerPython, ".pyw": QsciLexerPython,
    ".js": QsciLexerJavaScript, ".jsx": QsciLexerJavaScript,
    ".ts": QsciLexerJavaScript, ".tsx": QsciLexerJavaScript,
    ".html": QsciLexerHTML, ".htm": QsciLexerHTML,
    ".css": QsciLexerCSS,
    ".json": QsciLexerJSON,
    ".c": QsciLexerCPP, ".h": QsciLexerCPP, ".cpp": QsciLexerCPP,
    ".hpp": QsciLexerCPP, ".cs": QsciLexerCPP,
    ".java": QsciLexerJava,
    ".md": QsciLexerMarkdown,
    ".sql": QsciLexerSQL,
    ".xml": QsciLexerXML,
    ".yml": QsciLexerYAML, ".yaml": QsciLexerYAML,
    ".sh": QsciLexerBash,
}

# Name shown in the status bar / "Set Syntax" command -> lexer class (None = plain text)
LANGUAGES = {
    "Plain Text": None,
    "Python": QsciLexerPython,
    "JavaScript": QsciLexerJavaScript,
    "HTML": QsciLexerHTML,
    "CSS": QsciLexerCSS,
    "JSON": QsciLexerJSON,
    "C / C++ / C#": QsciLexerCPP,
    "Java": QsciLexerJava,
    "Markdown": QsciLexerMarkdown,
    "SQL": QsciLexerSQL,
    "XML": QsciLexerXML,
    "YAML": QsciLexerYAML,
    "Bash": QsciLexerBash,
}
# Lexer class -> key used in snippets.json
SNIPPET_LANG = {
    QsciLexerPython: "python", QsciLexerJavaScript: "javascript", QsciLexerHTML: "html",
    QsciLexerCSS: "css", QsciLexerCPP: "cpp", QsciLexerJava: "java",
    QsciLexerBash: "bash", QsciLexerSQL: "sql",
}
LANGUAGE_NAME = {cls: name for name, cls in LANGUAGES.items()}
LANGUAGE_NAME[QsciLexerCPP] = "C / C++ / C#"


# Lexer class -> (comment start, comment end or "") used by Toggle Comment
COMMENT_STYLES = {
    QsciLexerPython: ("#", ""),
    QsciLexerBash: ("#", ""),
    QsciLexerYAML: ("#", ""),
    QsciLexerJavaScript: ("//", ""),
    QsciLexerCPP: ("//", ""),
    QsciLexerJava: ("//", ""),
    QsciLexerSQL: ("--", ""),
    QsciLexerHTML: ("<!--", "-->"),
    QsciLexerXML: ("<!--", "-->"),
    QsciLexerMarkdown: ("<!--", "-->"),
    QsciLexerCSS: ("/*", "*/"),
}


def bgr(color):
    """Scintilla wants colors as 0xBBGGRR integers."""
    c = QColor(color)
    return c.red() | (c.green() << 8) | (c.blue() << 16)


def dropped_paths(mime):
    """Local file/folder paths in a drag, or [] for anything else (plain text...)."""
    if not mime.hasUrls():
        return []
    return [url.toLocalFile() for url in mime.urls() if url.isLocalFile() and url.toLocalFile()]


class Editor(QsciScintilla):
    filesDropped = pyqtSignal(list)    # local paths dragged in from the file manager

    def __init__(self, path=None, settings=None, theme=None):
        super().__init__()
        self.path = path  # Path of the file in this tab (None = untitled)
        self.settings = settings or Settings()
        self.theme = theme or themes.DARK
        self.syntax_override = False   # True once the user picked "Set Syntax"
        self.snippet = None            # active snippet tab-stop session
        self.lexer_class = None
        self.comment_style = None
        self.editor_font = QFont()
        self.encoding = "utf-8"        # encoding the file is read/saved with
        self.mixed_eol = False         # file had several line-ending styles when opened
        self.disk_stamp = None         # (mtime_ns, size) of the file when last read/saved

        # UTF-8
        self.setUtf8(True)

        # Line numbers: widen the margin as the line count grows
        self.setMarginType(0, QsciScintilla.MarginType.NumberMargin)
        self.setMarginLineNumbers(0, True)
        self.linesChanged.connect(self.update_line_margin)

        # Tab / Shift+Tab indent and unindent selected lines
        self.setTabIndents(True)
        self.setBackspaceUnindents(True)

        self.setup_multi_cursor()
        self.minimap = Minimap(self)
        self.apply_settings()

    # ---------- Settings / appearance ----------
    def apply_settings(self, settings=None, theme=None):
        """(Re)apply user settings + theme. Safe to call at any time."""
        if settings is not None:
            self.settings = settings
        if theme is not None:
            self.theme = theme
        s = self.settings

        self.editor_font = QFont(s.get("font_family"), s.get("font_size"))
        self.editor_font.setFixedPitch(True)
        self.setFont(self.editor_font)
        self.setMarginsFont(self.editor_font)

        self.setIndentationsUseTabs(not s.get("translate_tabs_to_spaces"))
        self.setTabWidth(s.get("tab_size"))
        self.setAutoIndent(s.get("auto_indent"))

        self.setWrapMode(QsciScintilla.WrapMode.WrapWord if s.get("word_wrap")
                         else QsciScintilla.WrapMode.WrapNone)
        self.setWhitespaceVisibility(
            QsciScintilla.WhitespaceVisibility.WsVisible if s.get("show_whitespace")
            else QsciScintilla.WhitespaceVisibility.WsInvisible)
        self.setCaretLineVisible(bool(s.get("highlight_line")))
        self.setIndentationGuides(bool(s.get("indent_guides")))
        if s.get("indent_guides"):
            # SC_IV_LOOKBOTH: guides follow the surrounding code across blank lines
            self.SendScintilla(self.SCI_SETINDENTATIONGUIDES, 3)

        if s.get("auto_complete"):
            self.setAutoCompletionSource(QsciScintilla.AutoCompletionSource.AcsDocument)
            self.setAutoCompletionThreshold(max(1, s.get("auto_complete_threshold")))
            self.setAutoCompletionCaseSensitivity(False)
            self.setAutoCompletionUseSingle(QsciScintilla.AutoCompletionUseSingle.AcusNever)
            self.setAutoCompletionReplaceWord(False)
        else:
            self.setAutoCompletionSource(QsciScintilla.AutoCompletionSource.AcsNone)

        self.update_line_margin()
        self.apply_rulers()
        self.apply_language()
        self.minimap.apply_settings(s.get("minimap"), s.get("minimap_width"))

    def apply_rulers(self):
        send = self.SendScintilla
        if not hasattr(self, "SCI_MULTIEDGEADDLINE"):
            return
        send(self.SCI_MULTIEDGECLEARALL)
        rulers = [r for r in self.settings.get("rulers") if isinstance(r, int) and r > 0]
        if rulers:
            for column in rulers:
                send(self.SCI_MULTIEDGEADDLINE, column, bgr(self.theme["whitespace"]))
            send(self.SCI_SETEDGEMODE, 3)     # EDGE_MULTILINE
        else:
            send(self.SCI_SETEDGEMODE, 0)     # EDGE_NONE

    def apply_theme(self):
        """Colors that live on the editor itself (not the lexer)."""
        t = self.theme
        self.setPaper(QColor(t["bg"]))
        self.setColor(QColor(t["fg"]))
        self.setCaretForegroundColor(QColor(t["caret"]))
        self.setCaretLineBackgroundColor(QColor(t["caret_line"]))
        self.setSelectionBackgroundColor(QColor(t["selection"]))
        self.setSelectionForegroundColor(QColor(t["selection_fg"]))
        self.setWhitespaceForegroundColor(QColor(t["whitespace"]))
        guide = QColor(t.get("indent_guide", t["whitespace"]))
        self.setIndentationGuidesForegroundColor(guide)
        self.setIndentationGuidesBackgroundColor(QColor(t["bg"]))

        # Line number margin
        self.setMarginsBackgroundColor(QColor(t["margin_bg"]))
        self.setMarginsForegroundColor(QColor(t["margin_fg"]))

        # Bracket matching
        self.setBraceMatching(QsciScintilla.BraceMatch.SloppyBraceMatch)
        self.setMatchedBraceBackgroundColor(QColor(t["brace_bg"]))
        self.setMatchedBraceForegroundColor(QColor(t["brace_fg"]))
        self.setUnmatchedBraceBackgroundColor(QColor(t["bad_brace_bg"]))
        self.setUnmatchedBraceForegroundColor(QColor(t["bad_brace_fg"]))

        send = self.SendScintilla
        # Fully opaque selection, also when the editor is not focused (otherwise
        # Scintilla draws it in a faint inactive color).
        send(self.SCI_SETSELALPHA, 256)
        set_element = getattr(self, "SCI_SETELEMENTCOLOUR", None)
        if set_element:
            sel_back = 0xFF000000 | bgr(t["selection"])
            sel_fore = 0xFF000000 | bgr(t["selection_fg"])
            # 10/11 main text+back, 12/13 additional, 16/17 inactive, 18/19 inactive additional
            for element, color in ((11, sel_back), (13, sel_back), (17, sel_back),
                                   (19, sel_back), (10, sel_fore), (12, sel_fore),
                                   (16, sel_fore), (18, sel_fore)):
                send(set_element, element, color)
        send(self.SCI_SETADDITIONALCARETFORE, bgr(t["caret"]))
        send(self.SCI_SETADDITIONALSELBACK, bgr(t["selection"]))
        send(self.SCI_SETADDITIONALSELFORE, bgr(t["selection_fg"]))

    def update_line_margin(self):
        if not self.settings.get("line_numbers"):
            self.setMarginWidth(0, 0)
            return
        digits = max(3, len(str(self.lines())))
        self.setMarginWidth(0, "0" * (digits + 1))

    @property
    def language_name(self):
        return LANGUAGE_NAME.get(self.lexer_class, "Plain Text")

    def set_language(self, lexer_class):
        """Force a language (None = plain text), e.g. from the command palette."""
        self.syntax_override = True
        self.lexer_class = lexer_class
        self.apply_language()

    def apply_language(self):
        """Pick a lexer from the file extension (unless overridden) and theme it."""
        if not self.syntax_override:
            suffix = self.path.suffix.lower() if self.path else ""
            self.lexer_class = LEXERS.get(suffix)
        lexer_class = self.lexer_class
        t = self.theme

        self.comment_style = COMMENT_STYLES.get(lexer_class)

        if lexer_class is None:
            self.setLexer(None)  # plain text
            self.setFont(self.editor_font)
            self.apply_theme()
            return

        lexer = highlight.make_lexer(lexer_class, self)
        highlight.apply_colors(lexer, lexer_class, t, self.editor_font)

        self.setLexer(lexer)
        self.apply_theme()


    # ---------- Multi-cursor ----------
    def setup_multi_cursor(self):
        send = self.SendScintilla
        send(self.SCI_SETMULTIPLESELECTION, 1)            # Ctrl+click adds a caret
        send(self.SCI_SETADDITIONALSELECTIONTYPING, 1)    # type into all carets
        send(self.SCI_SETMULTIPASTE, 1)                   # paste into all carets
        send(self.SCI_SETADDITIONALCARETSVISIBLE, 1)
        # caret / selection colors for extra carets come from the theme (apply_theme)

    def keyPressEvent(self, event):
        # Scintilla claims Ctrl+D / Ctrl+L / Ctrl+/ for itself (they never reach
        # the menu shortcuts while the editor has focus), so handle them here.
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            handlers = {
                Qt.Key.Key_D: self.select_next_occurrence,
                Qt.Key.Key_L: self.select_lines,
                Qt.Key.Key_Slash: self.toggle_comment,
            }
            handler = handlers.get(event.key())
            if handler:
                handler()
                return

        if self.handle_auto_close(event):
            return

        # Tab: next snippet stop, or expand a snippet trigger before the caret
        if event.key() == Qt.Key.Key_Tab and event.modifiers() == Qt.KeyboardModifier.NoModifier \
                and not self.isListActive():
            if self.snippet is not None and self.next_snippet_stop():
                return
            if self.try_expand_snippet():
                return

        # Esc ends a snippet session / collapses multiple carets back to one
        if event.key() == Qt.Key.Key_Escape and self.snippet is not None:
            self.snippet = None
        if event.key() == Qt.Key.Key_Escape:
            send = self.SendScintilla
            if send(self.SCI_GETSELECTIONS) > 1:
                main = send(self.SCI_GETMAINSELECTION)
                caret = send(self.SCI_GETSELECTIONNCARET, main)
                send(self.SCI_SETSELECTION, caret, caret)
                return
        super().keyPressEvent(event)

    # ---------- Auto-close brackets / quotes ----------
    PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'", "`": "`"}
    QUOTES = "\"'`"

    def _byte_at(self, pos):
        """ASCII char at a byte position ('\0' outside the document, '\x80' for non-ASCII)."""
        if pos < 0 or pos >= self.SendScintilla(self.SCI_GETLENGTH):
            return "\0"
        b = self.SendScintilla(self.SCI_GETCHARAT, pos) & 0xFF
        return chr(b) if b < 0x80 else "\x80"

    @staticmethod
    def _is_word(ch):
        return ch == "\x80" or ch.isalnum() or ch == "_"

    def handle_auto_close(self, event):
        """Auto-close brackets/quotes, type-over closers, wrap selections, and
        delete empty pairs with Backspace. Returns True if the key was handled."""
        if not self.settings.get("auto_close_brackets"):
            return False
        send = self.SendScintilla
        if send(self.SCI_GETSELECTIONS) > 1:
            return False        # leave multi-cursor editing to Scintilla
        mods = event.modifiers() & ~(Qt.KeyboardModifier.ShiftModifier
                                     | Qt.KeyboardModifier.KeypadModifier)
        altgr = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
        if mods not in (Qt.KeyboardModifier.NoModifier, altgr):
            return False
        start = send(self.SCI_GETSELECTIONSTART)
        end = send(self.SCI_GETSELECTIONEND)
        prev, nxt = self._byte_at(start - 1), self._byte_at(end)

        # Backspace between an empty pair: remove both characters
        if event.key() == Qt.Key.Key_Backspace:
            if start == end and self.PAIRS.get(prev) == nxt and prev != "\0" \
                    and not self.isListActive():
                self.beginUndoAction()
                send(self.SCI_SETSEL, start - 1, start + 1)
                send(self.SCI_REPLACESEL, 0, b"")
                self.endUndoAction()
                return True
            return False

        # Enter between { } / [ ] / ( ): open a blank indented line, closer below
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if start == end and prev in "([{" and prev != "\0" and self.PAIRS.get(prev) == nxt \
                    and not self.isListActive():
                line, _idx = self.getCursorPosition()
                lead = re.match(r"[ \t]*", self.text(line)).group()
                unit = "\t" if self.indentationsUseTabs() else " " * self.tabWidth()
                eol = self.eol_string()
                self.beginUndoAction()
                self.insertAt(eol + lead + unit + eol + lead, line, self.getCursorPosition()[1])
                self.endUndoAction()
                caret = start + len((eol + lead + unit).encode("utf-8"))
                send(self.SCI_SETSEL, caret, caret)
                return True
            return False

        ch = event.text()
        if len(ch) != 1 or self.isListActive():
            return False

        # Typing a closer right before the same closer just steps over it
        if start == end and nxt == ch and (ch in self.PAIRS.values()):
            send(self.SCI_SETSEL, end + 1, end + 1)
            return True

        if ch not in self.PAIRS:
            return False
        close = self.PAIRS[ch]

        # Selection: wrap it and keep it selected
        if start != end:
            self.beginUndoAction()
            send(self.SCI_INSERTTEXT, end, close.encode())
            send(self.SCI_INSERTTEXT, start, ch.encode())
            self.endUndoAction()
            send(self.SCI_SETSEL, start + 1, end + 1)
            return True

        # Don't pair in front of a word, or quotes after a word char (don't, 5'')
        if self._is_word(nxt):
            return False
        if ch in self.QUOTES and (self._is_word(prev) or prev == ch):
            return False
        self.beginUndoAction()
        send(self.SCI_INSERTTEXT, start, (ch + close).encode())
        self.endUndoAction()
        send(self.SCI_SETSEL, start + 1, start + 1)
        return True

    def select_next_occurrence(self):
        """Ctrl+D: select the word, then add the next match as another caret."""
        send = self.SendScintilla
        count = send(self.SCI_GETSELECTIONS)
        main = send(self.SCI_GETMAINSELECTION)
        start = send(self.SCI_GETSELECTIONNSTART, main)
        end = send(self.SCI_GETSELECTIONNEND, main)

        if start == end:  # nothing selected yet: grab the word under the caret
            word_start = send(self.SCI_WORDSTARTPOSITION, start, 1)
            word_end = send(self.SCI_WORDENDPOSITION, start, 1)
            if word_start != word_end:
                l1, i1 = self.lineIndexFromPosition(word_start)
                l2, i2 = self.lineIndexFromPosition(word_end)
                self.setSelection(l1, i1, l2, i2)
            return

        # Scintilla positions are UTF-8 byte offsets, so search in bytes
        data = self.text().encode("utf-8")
        needle = data[start:end]
        taken = {
            (send(self.SCI_GETSELECTIONNSTART, i), send(self.SCI_GETSELECTIONNEND, i))
            for i in range(count)
        }

        def matches(begin):
            idx = data.find(needle, begin)
            while idx != -1:
                yield idx
                idx = data.find(needle, idx + len(needle))

        for idx in list(self._first_free(matches(end), taken, len(needle), 1)) or \
                   list(self._first_free(matches(0), taken, len(needle), 1)):
            send(self.SCI_ADDSELECTION, idx + len(needle), idx)
            send(self.SCI_SCROLLCARET)
            return

    @staticmethod
    def _first_free(candidates, taken, length, limit):
        """Yield up to `limit` matches that aren't already selected."""
        found = 0
        for idx in candidates:
            if (idx, idx + length) not in taken:
                yield idx
                found += 1
                if found >= limit:
                    return

    EOL_MODES = {
        "LF": QsciScintilla.EolMode.EolUnix,
        "CRLF": QsciScintilla.EolMode.EolWindows,
        "CR": QsciScintilla.EolMode.EolMac,
    }

    @property
    def eol_name(self):
        for name, mode in self.EOL_MODES.items():
            if self.eolMode() == mode:
                return name
        return "LF"

    def apply_file_info(self, info):
        """Adopt the encoding and line-ending style found when the file was read."""
        self.encoding = info.encoding
        self.mixed_eol = info.mixed_eol
        self.disk_stamp = info.stamp
        self.setEolMode(self.EOL_MODES[info.eol])

    # ---------- Drag and drop of files ----------
    # Scintilla would insert a dropped file's path as text, so files are
    # claimed here and handed to the main window instead.
    def dragEnterEvent(self, event):
        if dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = dropped_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.filesDropped.emit(paths)
        else:
            super().dropEvent(event)

    def eol_string(self):
        mode = self.eolMode()
        if mode == QsciScintilla.EolMode.EolWindows:
            return "\r\n"
        if mode == QsciScintilla.EolMode.EolMac:
            return "\r"
        return "\n"

    # ---------- Line operations ----------
    def _selected_line_range(self):
        if self.hasSelectedText():
            l1, _, l2, i2 = self.getSelection()
            if i2 == 0 and l2 > l1:  # selection ends at the start of a line
                l2 -= 1
            return l1, l2
        line, _ = self.getCursorPosition()
        return line, line

    def duplicate_lines(self):
        l1, l2 = self._selected_line_range()
        line, index = self.getCursorPosition()
        had_selection = self.hasSelectedText()
        block = "".join(self.text(l) for l in range(l1, l2 + 1))

        self.beginUndoAction()
        if l2 + 1 < self.lines():
            self.insertAt(block, l2 + 1, 0)
        else:  # last line has no line ending after it
            self.append(self.eol_string() + block.rstrip("\r\n"))
        self.endUndoAction()

        if not had_selection:
            self.setCursorPosition(line + 1, index)

    def delete_lines(self):
        l1, l2 = self._selected_line_range()
        self.beginUndoAction()
        if l2 + 1 < self.lines():
            self.setSelection(l1, 0, l2 + 1, 0)
        elif l1 > 0:  # deleting the last line: also take the line break before it
            prev_len = len(self.text(l1 - 1).rstrip("\r\n"))
            self.setSelection(l1 - 1, prev_len, l2, len(self.text(l2)))
        else:
            self.setSelection(l1, 0, l2, len(self.text(l2)))
        self.removeSelectedText()
        self.endUndoAction()

    def select_lines(self):
        """Ctrl+L: select the current line; press again to extend downwards."""
        if self.hasSelectedText():
            l1, i1, l2, i2 = self.getSelection()
            if i1 == 0 and i2 == 0 and l2 > l1 and l2 < self.lines() - 1:
                self.setSelection(l1, 0, l2 + 1, 0)
                return
        l1, l2 = self._selected_line_range()
        if l2 + 1 < self.lines():
            self.setSelection(l1, 0, l2 + 1, 0)
        else:
            self.setSelection(l1, 0, l2, len(self.text(l2)))

    def move_lines_up(self):
        self.SendScintilla(self.SCI_MOVESELECTEDLINESUP)

    def move_lines_down(self):
        self.SendScintilla(self.SCI_MOVESELECTEDLINESDOWN)

    def toggle_comment(self):
        if self.comment_style is None:
            return
        start, end = self.comment_style
        l1, l2 = self._selected_line_range()
        line0, index0 = self.getCursorPosition()
        had_selection = self.hasSelectedText()

        old = [self.text(l).rstrip("\r\n") for l in range(l1, l2 + 1)]
        non_blank = [t for t in old if t.strip()]
        if not non_blank:
            return

        def is_commented(t):
            t = t.strip()
            return t.startswith(start) and (not end or t.endswith(end))

        uncomment = all(is_commented(t) for t in non_blank)
        indent = min(len(t) - len(t.lstrip()) for t in non_blank)

        new = []
        for t in old:
            if not t.strip():
                new.append(t)
            elif uncomment:
                body = t.lstrip()
                lead = t[: len(t) - len(body)]
                body = body[len(start):]
                if body.startswith(" "):
                    body = body[1:]
                if end:
                    body = body.rstrip()[: -len(end)]
                    if body.endswith(" "):
                        body = body[:-1]
                new.append(lead + body)
            else:
                new.append(t[:indent] + start + " " + t[indent:] + (" " + end if end else ""))

        self.beginUndoAction()
        for offset, (before, after) in enumerate(zip(old, new)):
            if before != after:
                self.setSelection(l1 + offset, 0, l1 + offset, len(before))
                self.replaceSelectedText(after)
        self.endUndoAction()

        if had_selection:
            self.setSelection(l1, 0, l2, len(new[-1]))
        else:
            delta = len(new[0]) - len(old[0])
            self.setCursorPosition(line0, max(0, index0 + delta))

    # ---------- Snippets ----------
    def snippet_triggers(self):
        return snippets.STORE.for_language(SNIPPET_LANG.get(self.lexer_class))

    def try_expand_snippet(self):
        if self.hasSelectedText() or self.SendScintilla(self.SCI_GETSELECTIONS) > 1:
            return False
        line, index = self.getCursorPosition()
        word = re.search(r"[\w\-]+$", self.text(line)[:index])
        if not word:
            return False
        body = self.snippet_triggers().get(word.group())
        if body is None:
            return False
        self.insert_snippet(body, len(word.group()))
        return True

    def insert_snippet(self, body, replace_len=0):
        """Insert a snippet at the caret (replacing `replace_len` chars before it,
        or the selection) and jump to its first tab stop."""
        send = self.SendScintilla
        line, index = self.getCursorPosition()
        lead = re.match(r"[ \t]*", self.text(line)).group()
        unit = "\t" if self.indentationsUseTabs() else " " * self.tabWidth()
        body = body.replace("\t", unit).replace("\n", self.eol_string() + lead)
        text, stops = snippets.parse(body)

        self.beginUndoAction()
        if replace_len:
            self.setSelection(line, index - replace_len, line, index)
            self.removeSelectedText()
            start = index - replace_len
        elif self.hasSelectedText():
            line, start, _l2, _i2 = self.getSelection()
            self.removeSelectedText()
        else:
            start = index
        self.insertAt(text, line, start)
        self.endUndoAction()

        base = self.positionFromLineIndex(line, start)
        absolute = [(base + len(text[:a].encode("utf-8")), base + len(text[:b].encode("utf-8")))
                    for a, b in stops]
        send(self.SCI_SETSEL, *absolute[0])
        if len(absolute) > 1:
            self.snippet = {"stops": absolute, "idx": 0, "len": send(self.SCI_GETLENGTH)}
        else:
            self.snippet = None

    def next_snippet_stop(self):
        """Jump to the next tab stop. Returns False if the session is stale."""
        send = self.SendScintilla
        sn = self.snippet
        stops, idx = sn["stops"], sn["idx"]
        now = send(self.SCI_GETLENGTH)
        delta = now - sn["len"]
        caret = send(self.SCI_GETCURRENTPOS)
        if idx + 1 >= len(stops) or not (stops[idx][0] <= caret <= stops[idx + 1][0] + delta):
            self.snippet = None     # caret wandered off: behave like a normal Tab
            return False
        idx += 1
        for k in range(idx, len(stops)):
            stops[k] = (stops[k][0] + delta, stops[k][1] + delta)
        sn["idx"], sn["len"] = idx, now
        send(self.SCI_SETSEL, *stops[idx])
        self.ensureLineVisible(self.lineIndexFromPosition(stops[idx][0])[0])
        if idx == len(stops) - 1:
            self.snippet = None
        return True

    # ---------- Text commands ----------
    def _replace_lines(self, transform):
        """Apply transform(list_of_lines_without_eol) -> list to the selected lines
        (or the whole document if nothing is selected). One undo step."""
        if self.hasSelectedText():
            l1, l2 = self._selected_line_range()
        else:
            l1, l2 = 0, self.lines() - 1
        if l2 > l1 and not self.text(l2).strip("\r\n"):
            l2 -= 1   # don't treat the empty line after the final newline as content
        eol = self.eol_string()
        old = [self.text(l).rstrip("\r\n") for l in range(l1, l2 + 1)]
        new = transform(old)
        if new == old:
            return
        self.beginUndoAction()
        self.setSelection(l1, 0, l2, len(self.text(l2).rstrip("\r\n")))
        self.replaceSelectedText(eol.join(new))
        self.endUndoAction()

    def sort_lines(self):
        self._replace_lines(lambda lines: sorted(lines, key=str.lower))

    def trim_trailing_whitespace(self):
        self._replace_lines(lambda lines: [t.rstrip() for t in lines])

    def to_uppercase(self):
        self.SendScintilla(self.SCI_UPPERCASE)

    def to_lowercase(self):
        self.SendScintilla(self.SCI_LOWERCASE)

    def go_to_line(self, line, column=1):
        line = min(max(1, line), self.lines()) - 1
        column = max(1, column) - 1
        self.setCursorPosition(line, min(column, len(self.text(line).rstrip("\r\n"))))
        self.ensureLineVisible(line)
        self.setFocus()

    def set_path(self, path):
        """Change the file path and re-detect the language."""
        self.path = path
        self.apply_language()

    @property
    def display_name(self):
        return self.path.name if self.path else "untitled"


def apply_app_theme(app, theme):
    """Fusion style + a palette built from the theme so menus, dialogs and the
    sidebar match the editor."""
    app.setStyle("Fusion")
    p = QPalette()
    roles = {
        QPalette.ColorRole.Window: theme["chrome_bg"],
        QPalette.ColorRole.WindowText: theme["chrome_fg"],
        QPalette.ColorRole.Base: theme["bg"],
        QPalette.ColorRole.AlternateBase: theme["chrome_bg"],
        QPalette.ColorRole.ToolTipBase: theme["chrome_alt"],
        QPalette.ColorRole.ToolTipText: theme["chrome_fg"],
        QPalette.ColorRole.Text: theme["fg"],
        QPalette.ColorRole.Button: theme["chrome_alt"],
        QPalette.ColorRole.ButtonText: theme["chrome_fg"],
        QPalette.ColorRole.BrightText: "#ffffff",
        QPalette.ColorRole.Link: "#3794ff",
        QPalette.ColorRole.Highlight: theme["highlight"],
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.PlaceholderText: theme["margin_fg"],
    }
    for role, color in roles.items():
        p.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor("#6b6b6b"))
    app.setPalette(p)
    hoverfx.set_theme(theme)
    app.setStyleSheet(hoverfx.stylesheet(theme))


class MainWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.resize(1100, 700)
        self.project_dir = None   # folder shown in the sidebar / searched by Ctrl+P
        self.settings = settings or Settings()
        self.themes = themes.load_all(self.settings.dir)
        self.theme = self.themes.get(self.settings.get("theme"), themes.DARK)
        self.closed_paths = []    # most recently closed files, for Ctrl+Shift+T
        self.session_path = self.settings.dir / "session.json"

        self.setMenuBar(hoverfx.FadeMenuBar(self))
        self.tabs = hoverfx.FadeTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.currentChanged.connect(self.update_window_title)

        # Tabs on top, Find/Replace bar underneath (hidden until Ctrl+F)
        self.find_bar = FindBar(self.current_editor)
        self.find_bar.hide()

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tabs)
        layout.addWidget(self.find_bar)
        self.setCentralWidget(container)

        self.create_sidebar()
        self.create_actions()
        self.create_menus()
        self.create_status_bar()
        apply_app_theme(QApplication.instance(), self.theme)

        # Drag files onto the window to open them (editors and the tab bar are
        # handled separately because they would otherwise swallow the drop)
        self.setAcceptDrops(True)
        self.tabs.tabBar().installEventFilter(self)

        # Look for edits made by other programs when the window regains focus
        # or another tab is shown
        self._checking_external = False
        QApplication.instance().applicationStateChanged.connect(self.on_app_state_changed)
        self.tabs.currentChanged.connect(lambda *_: self.schedule_external_check())

        self.add_tab()

    # ---------- Sidebar ----------
    def create_sidebar(self):
        self.fs_model = QFileSystemModel(self)
        self.fs_model.setReadOnly(True)

        self.tree = QTreeView()
        self.tree.setModel(self.fs_model)
        for column in (1, 2, 3):          # hide size / type / date
            self.tree.hideColumn(column)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setItemDelegate(hoverfx.FadeItemDelegate(self.tree, self.fs_model))
        self.tree.setFrameShape(QTreeView.Shape.NoFrame)
        self.tree.doubleClicked.connect(self.on_tree_activated)
        self.tree.activated.connect(self.on_tree_activated)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.show_tree_menu)
        for key, handler in (("F2", self.tree_rename), ("Delete", self.tree_delete)):
            shortcut = QShortcut(QKeySequence(key), self.tree)
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(handler)

        self.dock = QDockWidget("FOLDERS", self)
        self.dock.setWidget(self.tree)
        self.dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.dock.setMinimumWidth(180)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.dock)
        self.dock.hide()   # shown once a folder is opened

        # Find in Files results panel (bottom)
        self.fif = FindInFiles(lambda: self.project_dir)
        self.fif.openRequested.connect(self.open_at)
        self.fif_dock = QDockWidget("FIND IN FILES", self)
        self.fif_dock.setWidget(self.fif)
        self.fif_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.fif.closeRequested.connect(self.hide_find_in_files)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.fif_dock)
        self.fif_dock.hide()

        # Build output panel (bottom, tabbed with Find in Files)
        self.build_panel = build.BuildPanel()
        self.build_panel.openRequested.connect(
            lambda path, line, col: self.open_at(path, line, col - 1, 0))
        self.build_panel.closeRequested.connect(lambda: self.build_dock.hide())
        self.build_dock = QDockWidget("BUILD RESULTS", self)
        self.build_dock.setWidget(self.build_panel)
        self.build_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.build_dock)
        self.tabifyDockWidget(self.fif_dock, self.build_dock)
        self.build_dock.hide()

    def on_tree_activated(self, index):
        path = Path(self.fs_model.filePath(index))
        if path.is_file():
            self.open_path(path)

    # ---------- File tree: create / rename / delete ----------
    def _tree_path(self, index=None):
        index = self.tree.currentIndex() if index is None else index
        return Path(self.fs_model.filePath(index)) if index.isValid() else None

    def show_tree_menu(self, pos):
        if self.project_dir is None:
            return
        index = self.tree.indexAt(pos)
        if index.isValid():
            self.tree.setCurrentIndex(index)
        path = self._tree_path(index) if index.isValid() else None
        menu = QMenu(self.tree)
        menu.addAction("New File...", lambda: self.tree_new(path, folder=False))
        menu.addAction("New Folder...", lambda: self.tree_new(path, folder=True))
        if path is not None:
            menu.addSeparator()
            menu.addAction("Rename...\tF2", lambda: self.tree_rename(path))
            if path.is_file():
                menu.addAction("Duplicate", lambda: self.tree_duplicate(path))
            menu.addAction("Delete...\tDel", lambda: self.tree_delete(path))
            menu.addSeparator()
            menu.addAction("Copy Path", lambda: QGuiApplication.clipboard().setText(str(path)))
            menu.addAction("Reveal in File Explorer", lambda: self.tree_reveal(path))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _ask_name(self, title, label, text=""):
        name, ok = QInputDialog.getText(self, title, label, text=text)
        name = name.strip()
        if not ok or not name:
            return None
        if any(c in name for c in '<>:"|?*') or name in (".", ".."):
            QMessageBox.warning(self, title, f"\"{name}\" is not a valid name.")
            return None
        return name

    def _select_in_tree(self, path):
        def go():
            index = self.fs_model.index(str(path))
            if index.isValid():
                self.tree.setCurrentIndex(index)
                self.tree.scrollTo(index)
        QTimer.singleShot(200, go)    # the model notices new files a moment later

    def tree_new(self, path=None, folder=False):
        base = path if path is not None else self.project_dir
        if base is None:
            return
        if base.is_file():
            base = base.parent
        kind = "Folder" if folder else "File"
        name = self._ask_name(f"New {kind}", f"{kind} name (inside {base.name or base}):")
        if name is None:
            return
        target = base / name        # "sub/new.py" also creates the missing folders
        if target.exists():
            QMessageBox.warning(self, f"New {kind}", f"\"{name}\" already exists.")
            return
        try:
            if folder:
                target.mkdir(parents=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
        except OSError as e:
            QMessageBox.critical(self, "Error", f"Could not create {name}:\n{e}")
            return
        self.tree.expand(self.fs_model.index(str(base)))
        if folder:
            self._select_in_tree(target)
        else:
            self.open_path(target)
            self._select_in_tree(target)

    def tree_rename(self, path=None):
        path = path if isinstance(path, Path) else self._tree_path()
        if path is None or path == self.project_dir:
            return
        name = self._ask_name("Rename", f"New name for {path.name}:", path.name)
        if name is None or name == path.name:
            return
        new = path.with_name(name)
        if new.exists() and os.path.normcase(str(new)) != os.path.normcase(str(path)):
            QMessageBox.warning(self, "Rename", f"\"{name}\" already exists.")
            return
        try:
            os.rename(path, new)
        except OSError as e:
            QMessageBox.critical(self, "Error", f"Could not rename:\n{e}")
            return
        for editor in self.editors():       # keep open tabs pointing at the moved file
            if editor.path is None:
                continue
            try:
                relative = editor.path.relative_to(path)
            except ValueError:
                continue
            editor.set_path(new / relative if str(relative) != "." else new)
            editor.disk_stamp = fileio.file_stamp(editor.path)
            self.update_tab_title(editor)
        self._select_in_tree(new)

    def tree_duplicate(self, path):
        stem, suffix = path.stem, path.suffix
        new = path.with_name(f"{stem} copy{suffix}")
        n = 2
        while new.exists():
            new = path.with_name(f"{stem} copy {n}{suffix}")
            n += 1
        try:
            shutil.copy2(path, new)
        except OSError as e:
            QMessageBox.critical(self, "Error", f"Could not duplicate:\n{e}")
            return
        self._select_in_tree(new)

    def tree_delete(self, path=None):
        path = path if isinstance(path, Path) else self._tree_path()
        if path is None or path == self.project_dir:
            return
        affected = [e for e in self.editors() if e.path is not None and
                    (e.path == path or path in e.path.parents)]
        unsaved = [e.display_name for e in affected if e.isModified()]
        kind = "folder and everything in it" if path.is_dir() else "file"
        text = f"Permanently delete the {kind}\n{path.name}?\n\nThis cannot be undone."
        if unsaved:
            text += "\n\nUnsaved changes in: " + ", ".join(unsaved)
        answer = QMessageBox.warning(
            self, "Delete", text,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError as e:
            QMessageBox.critical(self, "Error", f"Could not delete:\n{e}")
            return
        for editor in affected:            # their file is gone: close the tabs
            self.tabs.removeTab(self.tabs.indexOf(editor))
            editor.deleteLater()
        if self.tabs.count() == 0:
            self.add_tab()

    def tree_reveal(self, path):
        if sys.platform == "win32":
            import subprocess
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(["explorer", "/select,", str(path)], creationflags=flags)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if path.is_dir() else path.parent)))

    def open_folder(self, folder=None):
        if not folder:
            folder = QFileDialog.getExistingDirectory(self, "Open Folder")
            if not folder:
                return
        folder = Path(folder)
        if not folder.is_dir():
            return
        self.project_dir = folder
        root_index = self.fs_model.setRootPath(str(folder))
        self.tree.setRootIndex(root_index)
        self.dock.setWindowTitle(folder.name.upper() or str(folder))
        self.dock.show()

    def go_to_file(self):
        if self.project_dir is None:
            self.open_folder()          # ask for a folder first
            if self.project_dir is None:
                return
        open_paths = [e.path for e in self.editors() if e.path]
        dialog = QuickOpen(self.project_dir, open_paths, self)
        dialog.chosen.connect(self.open_path)
        dialog.show_centered()

    # ---------- UI setup ----------
    def create_actions(self):
        def make(text, shortcut, slot):
            action = QAction(text, self)
            action.setShortcut(shortcut)
            action.triggered.connect(slot)
            return action

        self.new_action = make("New", QKeySequence.StandardKey.New, self.new_file)
        self.open_action = make("Open...", QKeySequence.StandardKey.Open, self.open_files)
        self.open_folder_action = make("Open Folder...", QKeySequence("Ctrl+Shift+O"),
                                       lambda: self.open_folder())
        self.goto_file_action = make("Go to File...", QKeySequence("Ctrl+P"),
                                     lambda: self.go_to_file())
        self.toggle_sidebar_action = self.dock.toggleViewAction()
        self.toggle_sidebar_action.setText("Toggle Sidebar")
        self.toggle_sidebar_action.setShortcut(QKeySequence("Ctrl+B"))
        self.save_action = make("Save", QKeySequence.StandardKey.Save, self.save_file)
        self.save_as_action = make("Save As...", QKeySequence("Ctrl+Shift+S"), self.save_file_as)
        self.close_tab_action = make("Close Tab", QKeySequence("Ctrl+W"), self.close_current_tab)
        self.reopen_action = make("Reopen Closed Tab", QKeySequence("Ctrl+Shift+T"),
                                  lambda: self.reopen_closed_tab())
        self.exit_action = make("Exit", QKeySequence("Ctrl+Q"), self.close)

        self.find_action = make("Find...", QKeySequence.StandardKey.Find,
                                lambda: self.find_bar.show_bar(False))
        self.replace_action = make("Replace...", QKeySequence("Ctrl+H"),
                                   lambda: self.find_bar.show_bar(True))
        self.find_next_action = make("Find Next", QKeySequence("F3"),
                                     lambda: self.find_bar.step(True))
        self.find_prev_action = make("Find Previous", QKeySequence("Shift+F3"),
                                     lambda: self.find_bar.step(False))

        def on_editor(method_name):
            return lambda: getattr(self.current_editor(), method_name)()

        self.next_occurrence_action = make("Select Next Occurrence", QKeySequence("Ctrl+D"),
                                           on_editor("select_next_occurrence"))
        self.select_line_action = make("Select Line", QKeySequence("Ctrl+L"),
                                       on_editor("select_lines"))
        self.duplicate_action = make("Duplicate Line", QKeySequence("Ctrl+Shift+D"),
                                     on_editor("duplicate_lines"))
        self.delete_line_action = make("Delete Line", QKeySequence("Ctrl+Shift+K"),
                                       on_editor("delete_lines"))
        self.move_up_action = make("Move Line Up", QKeySequence("Ctrl+Shift+Up"),
                                   on_editor("move_lines_up"))
        self.move_down_action = make("Move Line Down", QKeySequence("Ctrl+Shift+Down"),
                                     on_editor("move_lines_down"))
        self.comment_action = make("Toggle Comment", QKeySequence("Ctrl+/"),
                                   on_editor("toggle_comment"))
        self.sort_action = make("Sort Lines", QKeySequence(), on_editor("sort_lines"))
        self.trim_action = make("Trim Trailing Whitespace", QKeySequence(),
                                on_editor("trim_trailing_whitespace"))
        self.upper_action = make("Convert to Uppercase", QKeySequence(), on_editor("to_uppercase"))
        self.lower_action = make("Convert to Lowercase", QKeySequence(), on_editor("to_lowercase"))

        # Go
        self.find_in_files_action = make("Find in Files...", QKeySequence("Ctrl+Shift+F"),
                                         lambda: self.show_find_in_files())
        self.goto_line_action = make("Go to Line...", QKeySequence("Ctrl+G"),
                                     lambda: self.go_to_line())
        self.palette_action = make("Command Palette...", QKeySequence("Ctrl+Shift+P"),
                                   lambda: self.show_palette())

        # View
        def make_toggle(text, key, slot):
            action = QAction(text, self)
            action.setCheckable(True)
            action.setChecked(bool(self.settings.get(key)))
            action.triggered.connect(lambda checked, k=key: slot(k, checked))
            return action

        self.guides_action = make_toggle("Indentation Guides", "indent_guides", self.set_setting)
        self.wrap_action = make_toggle("Word Wrap", "word_wrap", self.set_setting)
        self.whitespace_action = make_toggle("Show Whitespace", "show_whitespace", self.set_setting)
        self.line_numbers_action = make_toggle("Line Numbers", "line_numbers", self.set_setting)
        self.spaces_action = make_toggle("Indent Using Spaces", "translate_tabs_to_spaces",
                                         self.set_setting)
        self.minimap_action = make_toggle("Show Minimap", "minimap", self.set_setting)
        self.zoom_in_action = make("Zoom In", QKeySequence("Ctrl+="), lambda: self.zoom(1))
        self.zoom_out_action = make("Zoom Out", QKeySequence("Ctrl+-"), lambda: self.zoom(-1))
        self.zoom_reset_action = make("Reset Zoom", QKeySequence("Ctrl+0"), lambda: self.zoom(0))

        # Build
        self.build_action = make("Build", QKeySequence("F7"), lambda: self.run_build())
        self.build_with_action = make("Build With...", QKeySequence("Ctrl+Shift+B"),
                                      lambda: self.build_with())
        self.cancel_build_action = make("Cancel Build", QKeySequence("Ctrl+Pause"),
                                        lambda: self.build_panel.cancel())
        self.next_error_action = make("Next Result", QKeySequence("F4"),
                                      lambda: self.build_error(True))
        self.prev_error_action = make("Previous Result", QKeySequence("Shift+F4"),
                                      lambda: self.build_error(False))
        self.show_build_action = make("Show Build Results", QKeySequence("Ctrl+Shift+F7"),
                                      lambda: self.build_dock.show())
        self.open_build_systems_action = make("Open Build Systems (JSON)", QKeySequence(),
                                              lambda: self.open_path(build.ensure_user_file()))

        self.font_action = make("Font...", QKeySequence(), lambda: self.choose_font())
        self.settings_action = make("Open Settings (JSON)", QKeySequence("Ctrl+,"),
                                    lambda: self.open_settings())

    def create_menus(self):
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.new_action)
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.open_folder_action)
        file_menu.addSeparator()
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self.close_tab_action)
        file_menu.addAction(self.reopen_action)
        file_menu.addAction(self.exit_action)

        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.addAction(self.find_action)
        edit_menu.addAction(self.find_next_action)
        edit_menu.addAction(self.find_prev_action)
        edit_menu.addAction(self.replace_action)
        edit_menu.addAction(self.find_in_files_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.next_occurrence_action)
        edit_menu.addAction(self.select_line_action)
        edit_menu.addAction(self.duplicate_action)
        edit_menu.addAction(self.delete_line_action)
        edit_menu.addAction(self.move_up_action)
        edit_menu.addAction(self.move_down_action)
        edit_menu.addAction(self.comment_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.sort_action)
        edit_menu.addAction(self.trim_action)
        edit_menu.addAction(self.upper_action)
        edit_menu.addAction(self.lower_action)

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.toggle_sidebar_action)
        view_menu.addSeparator()
        view_menu.addAction(self.wrap_action)
        view_menu.addAction(self.whitespace_action)
        view_menu.addAction(self.line_numbers_action)
        view_menu.addAction(self.minimap_action)
        view_menu.addAction(self.spaces_action)
        view_menu.addAction(self.guides_action)
        view_menu.addSeparator()
        view_menu.addAction(self.zoom_in_action)
        view_menu.addAction(self.zoom_out_action)
        view_menu.addAction(self.zoom_reset_action)

        self.theme_menu = view_menu.addMenu("Theme")
        for name in self.themes:
            action = QAction(name, self)
            action.setCheckable(True)
            action.setChecked(name == self.theme["name"])
            action.triggered.connect(lambda _c, n=name: self.set_theme(n))
            self.theme_menu.addAction(action)

        tools_menu = self.menuBar().addMenu("&Tools")
        tools_menu.addAction(self.build_action)
        tools_menu.addAction(self.build_with_action)
        tools_menu.addAction(self.cancel_build_action)
        tools_menu.addSeparator()
        tools_menu.addAction(self.next_error_action)
        tools_menu.addAction(self.prev_error_action)
        tools_menu.addAction(self.show_build_action)

        go_menu = self.menuBar().addMenu("&Go")
        go_menu.addAction(self.goto_file_action)
        go_menu.addAction(self.goto_line_action)
        go_menu.addSeparator()
        go_menu.addAction(self.palette_action)

        prefs_menu = self.menuBar().addMenu("&Preferences")
        prefs_menu.addAction(self.font_action)
        prefs_menu.addAction(self.settings_action)
        prefs_menu.addAction(self.open_build_systems_action)

    # ---------- Status bar ----------
    def create_status_bar(self):
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.pos_label = QLabel("Line 1, Column 1")
        self.indent_label = QLabel("")
        self.lang_label = QLabel("Plain Text")
        self.file_label = QLabel("")     # line endings + encoding
        for label in (self.pos_label, self.indent_label, self.file_label, self.lang_label):
            label.setContentsMargins(10, 0, 10, 0)
            bar.addPermanentWidget(label)
        self.tabs.currentChanged.connect(lambda *_: self.update_status())

    def on_cursor_moved(self, editor):
        if editor is self.current_editor():
            self.update_status()

    def update_status(self):
        editor = self.current_editor()
        if editor is None:
            return
        line, index = editor.getCursorPosition()
        text = f"Line {line + 1}, Column {index + 1}"
        carets = editor.SendScintilla(editor.SCI_GETSELECTIONS)
        if carets > 1:
            text += f"  ({carets} selections)"
        elif editor.hasSelectedText():
            text += f"  ({len(editor.selectedText())} selected)"
        self.pos_label.setText(text)
        if self.settings.get("translate_tabs_to_spaces"):
            self.indent_label.setText(f"Spaces: {self.settings.get('tab_size')}")
        else:
            self.indent_label.setText(f"Tab Size: {self.settings.get('tab_size')}")
        eol = editor.eol_name + (" (mixed)" if editor.mixed_eol else "")
        self.file_label.setText(f"{eol}  {fileio.ENCODING_LABELS.get(editor.encoding, editor.encoding)}")
        self.lang_label.setText(editor.language_name)

    # ---------- Settings / themes ----------
    def apply_settings_everywhere(self):
        self.theme = self.themes.get(self.settings.get("theme"), themes.DARK)
        apply_app_theme(QApplication.instance(), self.theme)
        for editor in self.editors():
            editor.apply_settings(self.settings, self.theme)
        for action, key in ((self.wrap_action, "word_wrap"),
                            (self.whitespace_action, "show_whitespace"),
                            (self.line_numbers_action, "line_numbers"),
                            (self.minimap_action, "minimap"),
                            (self.spaces_action, "translate_tabs_to_spaces")):
            action.setChecked(bool(self.settings.get(key)))
        for action in self.theme_menu.actions():
            action.setChecked(action.text() == self.theme["name"])
        self.update_status()

    def set_setting(self, key, value):
        self.settings.set(key, value)
        self.apply_settings_everywhere()

    def set_theme(self, name):
        if name in self.themes:
            self.set_setting("theme", name)

    # ---------- Build ----------
    def run_build(self, system=None, variant=None):
        """F7: build the current file with the build system chosen for its extension."""
        editor = self.current_editor()
        if editor is None:
            return
        if self.settings.get("save_before_build"):
            for e in self.editors():
                if e.path is not None and e.isModified():
                    self.save_file(e)
        if editor.path is None:
            if not self.save_file_as(editor) or editor.path is None:
                return
        if system is None:
            matches = build.systems_for(editor.path, build.load_systems())
            if not matches:
                QMessageBox.information(
                    self, "Build",
                    f"No build system for '{editor.path.suffix or editor.path.name}'.\n\n"
                    "Add one via Preferences > Open Build Systems (JSON).")
                return
            system = matches[0]
        cmd_template = (variant or system)["cmd"]
        project = self.project_dir
        try:
            command = build.expand(cmd_template, editor.path, project)
        except build.PythonNotFound as e:
            QMessageBox.warning(self, "Build", str(e))
            return
        cwd = build.expand_dir(system.get("working_dir", "$file_path"), editor.path, project)
        name = system["name"] + (f" - {variant['name']}" if variant else "")
        self.build_dock.show()
        self.build_dock.raise_()
        self.build_panel.start(command, cwd, name, (variant or {}).get("file_regex")
                               or system.get("file_regex"))

    def build_with(self):
        """Ctrl+Shift+B: pick any build system / variant."""
        editor = self.current_editor()
        path = editor.path if editor else None
        systems = build.load_systems()
        first = build.systems_for(path, systems)
        ordered = first + [s for s in systems if s not in first]
        choices = []
        for system in ordered:
            choices.append((system["name"], system, None))
            for variant in system.get("variants", []) if isinstance(system.get("variants"), list) else []:
                if isinstance(variant, dict) and isinstance(variant.get("cmd"), str):
                    choices.append((f"{system['name']} - {variant.get('name', variant['cmd'])}",
                                    system, variant))
        self._build_choices = choices
        dialog = CommandPalette([(title, "", lambda s=system, v=variant: self.run_build(s, v))
                                 for title, system, variant in choices], self)
        dialog.show_centered()

    def build_error(self, forward):
        if not self.build_panel.errors:
            self.statusBar().showMessage("No build results", 2000)
            return
        self.build_panel.next_error(forward)

    def open_snippets(self):
        self.open_path(snippets.STORE.ensure_file())

    def open_settings(self):
        self.open_path(self.settings.ensure_file())

    def choose_font(self):
        dialog = FontDialog(self.settings.get("font_family"), self.settings.get("font_size"), self)
        if dialog.exec():
            family, size = dialog.values()
            self.settings.values["font_family"] = family
            self.set_setting("font_size", size)     # persists both and re-applies
            self.zoom(0)

    def zoom(self, step):
        for editor in self.editors():
            if step == 0:
                editor.zoomTo(0)
            elif step > 0:
                editor.zoomIn()
            else:
                editor.zoomOut()

    # ---------- Go to line / command palette ----------
    def go_to_line(self):
        editor = self.current_editor()
        if editor is None:
            return
        line, index = editor.getCursorPosition()
        text, ok = QInputDialog.getText(
            self, "Go to Line", f"Line[:column]  (1 - {editor.lines()}):", text=str(line + 1))
        if not ok:
            return
        try:
            parts = text.strip().split(":")
            target = int(parts[0])
            column = int(parts[1]) if len(parts) > 1 and parts[1].strip() else 1
        except ValueError:
            return
        editor.go_to_line(target, column)

    def palette_commands(self):
        """(title, shortcut, callback) for everything the palette can run."""
        commands = []

        def add_action(action, prefix=""):
            title = action.text().replace("&", "").rstrip(".")
            if action is self.toggle_sidebar_action:
                title = "Toggle Sidebar"
            if action is self.palette_action:
                return
            commands.append((prefix + title, action.shortcut().toString(), action.trigger))

        for action in (
            self.new_action, self.open_action, self.open_folder_action,
            self.goto_file_action, self.goto_line_action, self.save_action,
            self.save_as_action, self.close_tab_action, self.reopen_action, self.find_action,
            self.replace_action, self.find_in_files_action, self.next_occurrence_action, self.select_line_action,
            self.duplicate_action, self.delete_line_action, self.move_up_action,
            self.move_down_action, self.comment_action, self.sort_action,
            self.trim_action, self.upper_action, self.lower_action,
            self.toggle_sidebar_action, self.zoom_in_action, self.zoom_out_action,
            self.zoom_reset_action, self.font_action, self.settings_action, self.build_action,
            self.build_with_action, self.cancel_build_action, self.next_error_action,
            self.prev_error_action, self.show_build_action, self.open_build_systems_action,
        ):
            add_action(action)

        for action, name in ((self.wrap_action, "Word Wrap"),
                             (self.whitespace_action, "Show Whitespace"),
                             (self.line_numbers_action, "Line Numbers"),
                             (self.minimap_action, "Minimap"),
                             (self.spaces_action, "Indent Using Spaces"),
                             (self.guides_action, "Indentation Guides")):
            commands.append((f"View: Toggle {name}", "", action.trigger))

        for name in self.themes:
            commands.append((f"Theme: {name}", "", lambda n=name: self.set_theme(n)))

        for size in (10, 12, 14, 16, 18):
            commands.append((f"Font: Size {size}", "",
                             lambda z=size: self.set_setting("font_size", z)))

        for width in (2, 4, 8):
            commands.append((f"Indentation: Tab Size {width}", "",
                             lambda w=width: self.set_setting("tab_size", w)))

        for name, lexer_class in LANGUAGES.items():
            commands.append((f"Set Syntax: {name}", "",
                             lambda c=lexer_class: self.set_syntax(c)))

        editor = self.current_editor()
        if editor is not None:
            for trigger, body in sorted(editor.snippet_triggers().items()):
                commands.append((f"Snippet: {trigger}", "Tab",
                                 lambda b=body: self.current_editor().insert_snippet(b)))
        commands.append(("Preferences: Open Snippets (JSON)", "", self.open_snippets))
        commands.append(("Preferences: Reload Settings", "", self.reload_settings))
        commands.append(("File: Exit", "Ctrl+Q", self.close))
        return commands

    def set_syntax(self, lexer_class):
        editor = self.current_editor()
        if editor is not None:
            editor.set_language(lexer_class)
            self.update_status()

    def reload_settings(self):
        self.settings.load()
        self.themes = themes.load_all(self.settings.dir)
        self.apply_settings_everywhere()

    def show_palette(self):
        dialog = CommandPalette(self.palette_commands(), self)
        dialog.show_centered()

    # ---------- Reopen closed tab / session ----------
    def reopen_closed_tab(self):
        while self.closed_paths:
            path = self.closed_paths.pop()
            if path.is_file():
                self.open_path(path)
                return

    def save_session(self):
        files = []
        for editor in self.editors():
            if editor.path:
                line, index = editor.getCursorPosition()
                files.append({"path": str(editor.path), "line": line, "index": index,
                              "scroll": editor.firstVisibleLine()})
        current = self.current_editor()
        data = {
            "folder": str(self.project_dir) if self.project_dir else None,
            "files": files,
            "current": str(current.path) if current is not None and current.path else None,
            "geometry": bytes(self.saveGeometry().toBase64()).decode("ascii"),
            "sidebar": self.dock.isVisible(),
        }
        try:
            self.session_path.parent.mkdir(parents=True, exist_ok=True)
            self.session_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass

    def restore_session(self):
        try:
            data = json.loads(self.session_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        try:
            if data.get("geometry"):
                self.restoreGeometry(QByteArray.fromBase64(data["geometry"].encode("ascii")))
            if data.get("folder") and Path(data["folder"]).is_dir():
                self.open_folder(Path(data["folder"]))
                if not data.get("sidebar", True):
                    self.dock.hide()
            current = None
            for item in data.get("files", []):
                path = Path(item["path"])
                if not path.is_file():
                    continue
                self.open_path(path)
                editor = self.current_editor()
                editor.go_to_line(int(item.get("line", 0)) + 1, int(item.get("index", 0)) + 1)
                editor.setFirstVisibleLine(int(item.get("scroll", 0)))
                if data.get("current") == item["path"]:
                    current = editor
            if current is not None:
                self.tabs.setCurrentWidget(current)
                current.setFocus()
        except (KeyError, TypeError, ValueError):
            pass

    # ---------- Find in Files ----------
    def show_find_in_files(self):
        if self.project_dir is None:
            self.open_folder()
            if self.project_dir is None:
                return
        editor = self.current_editor()
        selected = editor.selectedText() if editor is not None and editor.hasSelectedText() else ""
        self.fif_dock.show()
        self.fif.focus_search(selected)
        if selected and "\n" not in selected:
            self.fif.search()

    def hide_find_in_files(self):
        self.fif_dock.hide()
        editor = self.current_editor()
        if editor is not None:
            editor.setFocus()

    def open_at(self, path, line, column, length):
        self.open_path(Path(path))
        editor = self.current_editor()
        if editor is None or editor.path is None:
            return
        editor.go_to_line(line, column + 1)
        if length:
            editor.setSelection(line - 1, column, line - 1, column + length)

    # ---------- Tab helpers ----------
    def current_editor(self):
        return self.tabs.currentWidget()

    def editors(self):
        return [self.tabs.widget(i) for i in range(self.tabs.count())]

    def add_tab(self, path=None, text="", info=None):
        editor = Editor(path, self.settings, self.theme)
        if info is not None:
            editor.apply_file_info(info)
        editor.filesDropped.connect(self.open_dropped)
        editor.cursorPositionChanged.connect(lambda *_a, e=editor: self.on_cursor_moved(e))
        editor.selectionChanged.connect(lambda e=editor: self.on_cursor_moved(e))
        if text:
            editor.setText(text)
        editor.setModified(False)
        editor.modificationChanged.connect(
            lambda _modified, e=editor: self.update_tab_title(e)
        )
        index = self.tabs.addTab(editor, editor.display_name)
        self.tabs.setCurrentIndex(index)
        editor.setFocus()
        return editor

    def update_tab_title(self, editor):
        index = self.tabs.indexOf(editor)
        if index == -1:
            return
        star = "*" if editor.isModified() else ""
        self.tabs.setTabText(index, f"{editor.display_name}{star}")
        self.tabs.setTabToolTip(index, str(editor.path) if editor.path else "untitled")
        if editor is self.current_editor():
            self.update_window_title()

    def update_window_title(self, *_):
        editor = self.current_editor()
        if editor is None:
            return
        star = "*" if editor.isModified() else ""
        self.setWindowTitle(f"{editor.display_name}{star} - Quill")

    # ---------- File operations ----------
    def new_file(self):
        self.add_tab()

    def open_targets(self, paths):
        """Open each existing file, and show a folder in the sidebar."""
        for item in paths:
            target = Path(item)
            if target.is_dir():
                self.open_folder(target)
            elif target.is_file():
                self.open_path(target)

    def bring_to_front(self):
        if self.isMinimized():
            self.setWindowState(
                (self.windowState() & ~Qt.WindowState.WindowMinimized)
                | Qt.WindowState.WindowActive)
        self.show()
        self.raise_()
        self.activateWindow()
        QApplication.alert(self)   # taskbar flash if the OS refuses to focus us

    def on_files_from_other_launch(self, paths):
        self.open_targets(paths)
        self.bring_to_front()

    # ---------- Drag and drop ----------
    def dragEnterEvent(self, event):
        if dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        paths = dropped_paths(event.mimeData())
        if paths:
            event.acceptProposedAction()
            self.open_dropped(paths)
        else:
            super().dropEvent(event)

    def open_dropped(self, paths):
        # Let the drag source (Explorer) return before any dialog opens
        QTimer.singleShot(0, lambda: self.open_targets(paths))

    def eventFilter(self, obj, event):
        if obj is self.tabs.tabBar() and event.type() in (
                QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            paths = dropped_paths(event.mimeData())
            if paths:
                event.acceptProposedAction()
                if event.type() == QEvent.Type.Drop:
                    self.open_dropped(paths)
                return True
        return super().eventFilter(obj, event)

    # ---------- Changes made outside the editor ----------
    def on_app_state_changed(self, state):
        if state == Qt.ApplicationState.ApplicationActive:
            self.schedule_external_check()

    def schedule_external_check(self):
        QTimer.singleShot(0, self.check_external_change)

    def check_external_change(self, editor=None):
        """Compare the file on disk with what this tab last read or saved, and
        offer to reload it (or warn that it vanished)."""
        editor = editor or self.current_editor()
        if editor is None or editor.path is None or self._checking_external:
            return
        stamp = fileio.file_stamp(editor.path)
        if stamp == editor.disk_stamp:
            return
        self._checking_external = True
        try:
            name = editor.display_name
            if stamp is None:
                # deleted, renamed or on a drive that went away. Keep the text and
                # mark it unsaved so closing the tab asks first.
                editor.disk_stamp = None
                editor.setModified(True)
                self.statusBar().showMessage(
                    f"{name} no longer exists on disk. Save to recreate it.", 10000)
                return
            if editor.isModified():
                text = (f"{name} was changed by another program, and you also have "
                        "unsaved changes here.\n\nReload from disk and lose your "
                        "changes?")
            else:
                text = f"{name} was changed by another program.\n\nReload it?"
            self.tabs.setCurrentWidget(editor)
            box = QMessageBox(QMessageBox.Icon.Question, "File changed on disk", text,
                              QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                              self)
            box.button(QMessageBox.StandardButton.Yes).setText("Reload")
            box.button(QMessageBox.StandardButton.No).setText("Keep my version")
            box.setDefaultButton(QMessageBox.StandardButton.No if editor.isModified()
                                 else QMessageBox.StandardButton.Yes)
            if box.exec() == QMessageBox.StandardButton.Yes:
                self.reload_editor(editor)
            else:
                # Remember the new disk state so we ask only once, but leave the
                # tab marked unsaved: the buffer no longer matches the file.
                editor.disk_stamp = stamp
                editor.setModified(True)
        finally:
            self._checking_external = False

    def reload_editor(self, editor):
        try:
            info = fileio.read_file(editor.path)
        except fileio.FileIOError as e:
            editor.disk_stamp = fileio.file_stamp(editor.path)
            QMessageBox.critical(self, "Error", f"Could not reload {editor.display_name}:\n{e}")
            return False
        line, index = editor.getCursorPosition()
        first = editor.firstVisibleLine()
        editor.apply_file_info(info)
        editor.setText(info.text)
        editor.setModified(False)
        editor.setCursorPosition(min(line, max(0, editor.lines() - 1)), index)
        editor.setFirstVisibleLine(first)
        self.update_tab_title(editor)
        self.update_status()
        return True

    def open_files(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Open File(s)")
        for path in paths:
            self.open_path(Path(path))

    def open_path(self, path):
        # If already open, just switch to that tab
        for editor in self.editors():
            if editor.path and editor.path.resolve() == path.resolve():
                self.tabs.setCurrentWidget(editor)
                return

        try:
            info = fileio.read_file(path)
        except fileio.FileIOError as e:
            QMessageBox.critical(self, "Error", f"Could not open {path.name}:\n{e}")
            return
        text = info.text

        # Reuse the current tab if it's an empty, untouched "untitled"
        current = self.current_editor()
        if current and current.path is None and not current.isModified() and current.length() == 0:
            current.set_path(path)
            current.apply_file_info(info)
            current.setText(text)
            current.setModified(False)
            self.update_tab_title(current)
            self.update_status()
        else:
            self.add_tab(path, text, info)

    def save_file(self, editor=None):
        editor = editor or self.current_editor()
        if editor.path is None:
            return self.save_file_as(editor)
        return self._write(editor, editor.path)

    def save_file_as(self, editor=None):
        editor = editor or self.current_editor()
        path, _ = QFileDialog.getSaveFileName(self, "Save File As")
        if not path:
            return False
        return self._write(editor, Path(path))

    def _write(self, editor, path):
        text = editor.text()
        # Saving over the file this tab opened: make sure nobody else changed it
        if editor.path is not None and path == editor.path and editor.disk_stamp is not None:
            current = fileio.file_stamp(path)
            if current is not None and current != editor.disk_stamp:
                answer = QMessageBox.question(
                    self, "File changed on disk",
                    f"{editor.display_name} was changed by another program since you "
                    "opened or last saved it.\n\nOverwrite it with your version?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Yes:
                    return False
        try:
            stamp = fileio.write_file(path, text, editor.encoding)
        except UnicodeEncodeError:
            label = fileio.ENCODING_LABELS.get(editor.encoding, editor.encoding)
            answer = QMessageBox.question(
                self, "Encoding",
                f"This file contains characters that {label} cannot represent.\n\n"
                "Save it as UTF-8 instead?")
            if answer != QMessageBox.StandardButton.Yes:
                return False
            editor.encoding = "utf-8"
            try:
                stamp = fileio.write_file(path, text, "utf-8")
            except OSError as e:
                QMessageBox.critical(self, "Error", f"Could not save file:\n{e}")
                return False
        except OSError as e:
            QMessageBox.critical(self, "Error", f"Could not save file:\n{e}")
            return False
        self.update_status()
        if path != editor.path:
            editor.set_path(path)  # new name may mean a new language
        editor.disk_stamp = stamp
        editor.setModified(False)
        self.update_tab_title(editor)
        try:
            is_settings = path.resolve() == self.settings.path.resolve()
        except OSError:
            is_settings = False
        try:
            if path.resolve() == snippets.STORE.path.resolve():
                snippets.STORE.load()    # snippets.json edits apply on save
        except OSError:
            pass
        if is_settings:
            self.reload_settings()   # edits to settings.json take effect on save
        return True

    # ---------- Closing ----------
    def maybe_save(self, editor):
        """Ask to save unsaved changes. Returns False if the user cancels."""
        if not editor.isModified():
            return True

        self.tabs.setCurrentWidget(editor)  # show the user which file
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            f"Save changes to {editor.display_name}?",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save_file(editor)
        if answer == QMessageBox.StandardButton.Cancel:
            return False
        return True  # Discard

    def close_current_tab(self):
        self.close_tab(self.tabs.currentIndex())

    def close_tab(self, index):
        editor = self.tabs.widget(index)
        if not self.maybe_save(editor):
            return
        if editor.path:
            self.closed_paths.append(editor.path)
        self.tabs.removeTab(index)
        editor.deleteLater()
        if self.tabs.count() == 0:
            self.add_tab()  # always keep at least one tab

    def closeEvent(self, event):
        self.build_panel.cancel()
        for editor in self.editors():
            if not self.maybe_save(editor):
                event.ignore()
                return
        if self.settings.get("restore_session"):
            self.save_session()
        event.accept()


def resource_path(name):
    """Bundled data file: next to the script, or inside the PyInstaller bundle."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


def main():
    if sys.platform == "win32":
        try:    # own taskbar identity so Windows shows Quill's icon, not python.exe's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Quill.Editor")
        except Exception:
            pass
    config = Settings().dir
    crash.install(config)              # log uncaught errors: a windowed exe has no stderr

    app = QApplication(sys.argv)
    app.setApplicationName("Quill")
    app.setWindowIcon(QIcon(resource_path("quill.ico")))
    crash.attach_gui()
    settings = Settings()

    # python main.py [--new-instance] [folder] [file ...]   (no args = restore last session)
    args = [a for a in sys.argv[1:] if a != "--new-instance"]
    targets = [os.path.abspath(a) for a in args]   # resolve before another process uses them
    server = None
    if settings.get("single_instance") and "--new-instance" not in sys.argv:
        name = singleton.server_name(settings.dir)
        if singleton.send_to_running(name, targets):
            return 0                               # the running window took over
        server = singleton.InstanceServer(name)
        if not server.listen():
            server = None
            # two launches racing: the other one may be listening by now
            if singleton.send_to_running(name, targets):
                return 0

    window = MainWindow(settings)
    window.show()
    if server is not None:
        server.pathsReceived.connect(window.on_files_from_other_launch)
        app.aboutToQuit.connect(server.close)

    if not args and settings.get("restore_session"):
        window.restore_session()
    window.open_targets(targets)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
