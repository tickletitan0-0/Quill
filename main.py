import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "core" / "src"))

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QFileDialog, QMessageBox, QTabWidget,
    QWidget, QVBoxLayout, QDockWidget, QTreeView, QLabel, QInputDialog, QMenu, QSplitter,
)
from PyQt6.QtCore import Qt, QByteArray, QEvent, QKeyCombination, QPoint, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import (
    QFont, QColor, QAction, QKeySequence, QPalette, QFileSystemModel, QIcon,
    QShortcut, QDesktopServices, QGuiApplication, QActionGroup,
)
from PyQt6.Qsci import (
    QsciScintilla, QsciLexerPython, QsciLexerJavaScript, QsciLexerHTML,
    QsciLexerCSS, QsciLexerJSON, QsciLexerCPP, QsciLexerJava,
    QsciLexerMarkdown, QsciLexerSQL, QsciLexerXML, QsciLexerYAML,
    QsciLexerBash,
)

from quill_core.domain import calc, markup
from quill_core.infrastructure import fileio, snippets, themes
from quill_core.infrastructure.settings import Settings
from ui.qt import crash, fileicons, gitutil, highlight, history, hoverfx, keybindings, singleton
from ui.qt.findbar import FindBar
from ui.qt.minimap import Minimap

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
    statusMessage = pyqtSignal(str)    # short text for the status bar
    eolChanged = pyqtSignal()          # line-ending style changed (conversion, undo of one)
    largeChanged = pyqtSignal(bool)    # crossed the large-file threshold either way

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
        self._eol_touched = False      # a conversion happened: undo/redo may change the style
        self.large = False             # very large file: folding, minimap and git diff are skipped
        self.git_base_lines = 0
        self.disk_stamp = None         # (mtime_ns, size) of the file when last read/saved

        # UTF-8
        self.setUtf8(True)

        # Line numbers: widen the margin as the line count grows
        self.setMarginType(0, QsciScintilla.MarginType.NumberMargin)
        self.setMarginLineNumbers(0, True)
        self.linesChanged.connect(self.update_line_margin)
        self.textChanged.connect(self.check_large)

        # Tab / Shift+Tab indent and unindent selected lines
        self.setTabIndents(True)
        self.setBackspaceUnindents(True)

        self.setup_multi_cursor()
        self.setup_git_gutter()
        self.setup_bookmarks()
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
        self.apply_folding()
        self.apply_language()
        self.check_large()
        self.minimap.apply_settings(s.get("minimap") and not self.large, s.get("minimap_width"))

    # ---------- Clean-up on save ----------
    def prepare_for_save(self, path, trim, final_newline):
        """Trim trailing whitespace / add a final newline, as one undoable step."""
        if path is not None and Path(path).suffix.lower() in (".md", ".markdown"):
            trim = False            # two trailing spaces are a line break in Markdown
        if not (trim or final_newline):
            return
        send = self.SendScintilla
        self.beginUndoAction()
        try:
            if trim:
                for line in range(self.lines() - 1, -1, -1):
                    content = self.text(line).rstrip("\r\n")
                    extra = len(content) - len(content.rstrip(" \t"))
                    if extra:
                        end = send(self.SCI_GETLINEENDPOSITION, line)
                        send(self.SCI_DELETERANGE, end - extra, extra)
            if final_newline and self.length() > 0:
                if send(self.SCI_GETCHARAT, self.length() - 1) not in (10, 13):
                    eol = self.eolString().encode("ascii")
                    send(self.SCI_APPENDTEXT, len(eol), eol)
        finally:
            self.endUndoAction()

    # ---------- Git gutter (lines changed since HEAD) ----------
    GIT_MARKERS = {"added": (20, "#2ea043"), "modified": (21, "#d29922"), "deleted": (22, "#f85149")}
    GIT_MARGIN = 1

    def setup_git_gutter(self):
        self.git_base = None                      # HEAD text of this file; None = not tracked
        self.git_timer = QTimer(self)
        self.git_timer.setSingleShot(True)
        self.git_timer.setInterval(250)
        self.git_timer.timeout.connect(self.update_git_marks)
        self.textChanged.connect(self.git_timer.start)
        send = self.SendScintilla
        mask = 0
        for marker_id, color in self.GIT_MARKERS.values():
            send(self.SCI_MARKERDEFINE, marker_id, 26)          # SC_MARK_FULLRECT
            send(self.SCI_MARKERSETBACK, marker_id, bgr(color))
            send(self.SCI_MARKERSETFORE, marker_id, bgr(color))
            mask |= 1 << marker_id
        send(self.SCI_SETMARGINTYPEN, self.GIT_MARGIN, 0)       # SC_MARGIN_SYMBOL
        send(self.SCI_SETMARGINMASKN, self.GIT_MARGIN, mask)
        send(self.SCI_SETMARGINWIDTHN, self.GIT_MARGIN, 0)

    def set_git_base(self, base_text, in_repo):
        """base_text: file content at HEAD (None if untracked); in_repo: file is inside a repository."""
        self.git_base = base_text
        self.git_base_lines = base_text.count("\n") + 1 if base_text else 0
        self.SendScintilla(self.SCI_SETMARGINWIDTHN, self.GIT_MARGIN, 4 if in_repo else 0)
        self.update_git_marks()

    def update_git_marks(self):
        send = self.SendScintilla
        for marker_id, _color in self.GIT_MARKERS.values():
            send(self.SCI_MARKERDELETEALL, marker_id)
        if self.git_base is None:
            return
        # Too big to diff: say so before building two huge strings and splitting them
        if (self.large or self.lines() > gitutil.MAX_DIFF_LINES
                or self.git_base_lines > gitutil.MAX_DIFF_LINES):
            return
        for line, kind in gitutil.line_marks(self.git_base, self.text()).items():
            send(self.SCI_MARKERADD, line, self.GIT_MARKERS[kind][0])

    # ---------- Code folding ----------
    FOLD_MARGIN = 2
    FOLD_HEADER = 0x2000        # SC_FOLDLEVELHEADERFLAG

    # ---------- Large files ----------
    def check_large(self):
        """Switch large-file mode on/off (cheap: two O(1) queries per edit). Needs 10%
        headroom to switch off again so a file near the limit does not flip-flop."""
        s = self.settings
        max_lines = int(s.get("large_file_lines"))
        max_bytes = int(float(s.get("large_file_size_mb")) * 1048576)
        factor = 0.9 if self.large else 1.0
        large = (self.lines() > max_lines * factor or self.length() > max_bytes * factor)
        if large == self.large:
            return
        self.large = large
        self.apply_fold_property()
        self.apply_folding()
        self.minimap.apply_settings(s.get("minimap") and not large, s.get("minimap_width"))
        self.update_git_marks()
        self.largeChanged.emit(large)
        if large:
            self.statusMessage.emit(
                "Large file: folding, minimap and git change marks are turned off")

    def apply_fold_property(self):
        """Tell the lexer not to compute fold levels at all while folding is off for size."""
        value = b"0" if self.large else b"1"
        if self.lexer() is not None:
            self.SendScintilla(self.SCI_SETPROPERTY, b"fold", value)

    def apply_folding(self):
        if self.settings.get("code_folding") and not self.large:
            self.setFolding(QsciScintilla.FoldStyle.PlainFoldStyle, self.FOLD_MARGIN)
            self.setMarginSensitivity(self.FOLD_MARGIN, True)
            # draw a thin line under a folded block; reveal folds when edits/search land in them
            self.SendScintilla(getattr(self, "SCI_SETFOLDFLAGS", 2233), 16)
            self.SendScintilla(getattr(self, "SCI_SETAUTOMATICFOLD", 2663), 1 | 4)  # SHOW | CHANGE
        else:
            # nothing is hidden on a freshly opened file: skip the walk over every line
            if not self.SendScintilla(getattr(self, "SCI_GETALLLINESVISIBLE", 2236)):
                self.fold_all(expand=True)
            self.setFolding(QsciScintilla.FoldStyle.NoFoldStyle, self.FOLD_MARGIN)

    def apply_fold_colors(self):
        t = self.theme
        self.setFoldMarginColors(QColor(t["margin_bg"]), QColor(t["margin_bg"]))
        send = self.SendScintilla
        for marker in range(25, 32):      # SC_MARKNUM_FOLDEREND .. SC_MARKNUM_FOLDEROPEN
            send(self.SCI_MARKERSETFORE, marker, bgr(t["margin_bg"]))
            send(self.SCI_MARKERSETBACK, marker, bgr(t["margin_fg"]))

    def fold_all(self, expand=False):
        # SCI_FOLDALL: 0 = contract, 1 = expand
        self.SendScintilla(getattr(self, "SCI_FOLDALL", 2662), 1 if expand else 0)

    def fold_current(self, expand=False):
        """Fold/unfold the block the cursor is in (or starts)."""
        if not self.settings.get("code_folding") or self.large:
            if self.large:
                self.statusMessage.emit("Folding is off for large files")
            return
        line, _ = self.getCursorPosition()
        send = self.SendScintilla
        if not send(self.SCI_GETFOLDLEVEL, line) & self.FOLD_HEADER:
            line = send(self.SCI_GETFOLDPARENT, line)
            if line < 0:
                return
        send(getattr(self, "SCI_FOLDLINE", 2237), line, 1 if expand else 0)
        if not expand:
            self.setCursorPosition(line, self.lineLength(line))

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

        self.apply_fold_colors()
        # git gutter background (colored margin type, where Scintilla supports it)
        self.SendScintilla(self.SCI_SETMARGINTYPEN, self.GIT_MARGIN, 5)   # SC_MARGIN_COLOUR
        self.SendScintilla(getattr(self, "SCI_SETMARGINBACKN", 2250), self.GIT_MARGIN,
                           bgr(t["margin_bg"]))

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
        self.apply_fold_property()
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
        if event.key() == Qt.Key.Key_M:
            mods = event.modifiers()
            if mods == Qt.KeyboardModifier.ControlModifier:
                self.jump_to_matching_bracket()
                return
            if mods == (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier):
                self.select_in_brackets()
                return

        if self.handle_auto_tags(event):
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
        if self._eol_touched and (event.matches(QKeySequence.StandardKey.Undo)
                                  or event.matches(QKeySequence.StandardKey.Redo)):
            self.sync_eol_mode()

    # ---------- Bookmarks ----------
    BOOKMARK_MARKER = 18          # symbol in the gutter
    BOOKMARK_LINE = 19            # soft highlight of the whole line
    BOOKMARK_MARGIN = 3
    BOOKMARK_COLOR = "#3794ff"

    def setup_bookmarks(self):
        send = self.SendScintilla
        send(self.SCI_MARKERDEFINE, self.BOOKMARK_MARKER, 31)        # SC_MARK_BOOKMARK
        send(self.SCI_MARKERSETFORE, self.BOOKMARK_MARKER, bgr("#ffffff"))
        send(self.SCI_MARKERSETBACK, self.BOOKMARK_MARKER, bgr(self.BOOKMARK_COLOR))
        send(self.SCI_MARKERDEFINE, self.BOOKMARK_LINE, 22)          # SC_MARK_BACKGROUND
        send(self.SCI_MARKERSETBACK, self.BOOKMARK_LINE, bgr(self.BOOKMARK_COLOR))
        send(self.SCI_MARKERSETALPHA, self.BOOKMARK_LINE, 40)
        send(self.SCI_SETMARGINTYPEN, self.BOOKMARK_MARGIN, 0)       # SC_MARGIN_SYMBOL
        send(self.SCI_SETMARGINMASKN, self.BOOKMARK_MARGIN, 1 << self.BOOKMARK_MARKER)
        send(self.SCI_SETMARGINWIDTHN, self.BOOKMARK_MARGIN, 0)      # shown while any exist

    def _bookmark_mask(self):
        return 1 << self.BOOKMARK_MARKER

    def _update_bookmark_margin(self):
        width = 14 if self.bookmark_lines() else 0
        self.SendScintilla(self.SCI_SETMARGINWIDTHN, self.BOOKMARK_MARGIN, width)

    def bookmark_lines(self):
        send, mask = self.SendScintilla, self._bookmark_mask()
        lines, line = [], send(self.SCI_MARKERNEXT, 0, mask)
        while line >= 0:
            lines.append(line)
            line = send(self.SCI_MARKERNEXT, line + 1, mask)
        return lines

    def set_bookmarks(self, lines):
        """Replace all bookmarks (session restore)."""
        self.clear_bookmarks(quiet=True)
        for line in lines:
            if 0 <= line < self.lines():
                self._add_bookmark(line)
        self._update_bookmark_margin()

    def _add_bookmark(self, line):
        self.SendScintilla(self.SCI_MARKERADD, line, self.BOOKMARK_MARKER)
        self.SendScintilla(self.SCI_MARKERADD, line, self.BOOKMARK_LINE)

    def toggle_bookmark(self):
        send = self.SendScintilla
        line = self.getCursorPosition()[0]
        if send(self.SCI_MARKERGET, line) & self._bookmark_mask():
            send(self.SCI_MARKERDELETE, line, self.BOOKMARK_MARKER)
            send(self.SCI_MARKERDELETE, line, self.BOOKMARK_LINE)
            self.statusMessage.emit(f"Bookmark removed from line {line + 1}")
        else:
            self._add_bookmark(line)
            self.statusMessage.emit(f"Bookmarked line {line + 1}")
        self._update_bookmark_margin()

    def goto_bookmark(self, forward=True):
        """F2 / Shift+F2: next / previous bookmark in this file, wrapping around."""
        lines = self.bookmark_lines()
        if not lines:
            self.statusMessage.emit("No bookmarks in this file (Ctrl+F2 adds one)")
            return False
        line, index = self.getCursorPosition()
        if forward:
            target = next((n for n in lines if n > line), lines[0])
        else:
            target = next((n for n in reversed(lines) if n < line), lines[-1])
        self.setCursorPosition(target, min(index, len(self.text(target).rstrip("\r\n"))))
        self.ensureLineVisible(target)
        self.statusMessage.emit(f"Bookmark {lines.index(target) + 1} of {len(lines)}")
        return True

    def clear_bookmarks(self, quiet=False):
        send = self.SendScintilla
        send(self.SCI_MARKERDELETEALL, self.BOOKMARK_MARKER)
        send(self.SCI_MARKERDELETEALL, self.BOOKMARK_LINE)
        self._update_bookmark_margin()
        if not quiet:
            self.statusMessage.emit("Bookmarks cleared")

    # ---------- Bracket tools: jump / select inside ----------
    BRACKET_SCAN_LINES = 5000       # how far back to look for an enclosing bracket

    def _style_all(self):
        """Make sure the lexer has styled the text: Scintilla only matches brackets
        that have the same style (so one inside a string never pairs with code)."""
        self.SendScintilla(self.SCI_COLOURISE, 0, -1)

    def _bracket_pair_at(self, pos):
        """(open, close) byte positions of the ( [ { pair with a bracket at pos."""
        ch = self._byte_at(pos)
        if ch not in "([{)]}":
            return None
        other = self.SendScintilla(self.SCI_BRACEMATCH, pos, 0)
        if other < 0:
            return None
        return (pos, other) if ch in "([{" else (other, pos)

    def _enclosing_pairs(self, start, end):
        """Yield (open, close) pairs that surround [start, end], innermost first."""
        line, idx = self.lineIndexFromPosition(start)
        floor = max(0, line - self.BRACKET_SCAN_LINES)
        first = True
        while line >= floor:
            text = self.text(line)
            if first:
                text, first = text[:idx], False
            for i in range(len(text) - 1, -1, -1):
                if text[i] in "([{":
                    pos = self.positionFromLineIndex(line, i)
                    close = self.SendScintilla(self.SCI_BRACEMATCH, pos, 0)
                    if close >= end:
                        yield pos, close
            line -= 1

    def jump_to_matching_bracket(self):
        """Ctrl+M: move to the bracket matching the one beside the caret, staying on
        the same side of it (inside stays inside). Away from any bracket, jump to
        the opening bracket of the enclosing pair."""
        self._style_all()
        send = self.SendScintilla
        pos = send(self.SCI_GETCURRENTPOS)
        for at, after in ((pos - 1, True), (pos, False)):
            pair = self._bracket_pair_at(at)
            if pair:
                other = pair[1] if at == pair[0] else pair[0]
                send(self.SCI_GOTOPOS, other if after else other + 1)
                return True
        for opener, _close in self._enclosing_pairs(pos, pos):
            send(self.SCI_GOTOPOS, opener)
            return True
        self.statusMessage.emit("No matching bracket")
        return False

    def select_in_brackets(self):
        """Ctrl+Shift+M: select what is inside the enclosing ( ) [ ] { }. Press again to
        include the brackets themselves, again for the next pair out."""
        self._style_all()
        send = self.SendScintilla
        start = send(self.SCI_GETSELECTIONSTART)
        end = send(self.SCI_GETSELECTIONEND)
        if start == end:                    # caret touching a bracket: that pair
            for at in (start - 1, start):
                pair = self._bracket_pair_at(at)
                if pair:
                    send(self.SCI_SETSEL, pair[0] + 1, pair[1])
                    return True
        for opener, close in self._enclosing_pairs(start, end):
            if (start, end) == (opener, close + 1):
                continue                    # brackets already selected: go one level out
            if (start, end) == (opener + 1, close):
                send(self.SCI_SETSEL, opener, close + 1)
            else:
                send(self.SCI_SETSEL, opener + 1, close)
            return True
        self.statusMessage.emit("No enclosing brackets")
        return False

    # ---------- Auto-close HTML / XML tags ----------
    def _text_before_caret(self, max_lines=400):
        """(lines before the caret as strings, number of the first one, caret line, caret index)."""
        line, idx = self.getCursorPosition()
        first = max(0, line - max_lines)
        parts = [self.text(n) for n in range(first, line)] + [self.text(line)[:idx]]
        return parts, first, line, idx

    def _tag_start_is_markup(self, parts, first, offset):
        """False when the "<" at `offset` of the joined text sits in a comment, CDATA
        or script block, where typing > or </ must not insert anything."""
        for n, part in enumerate(parts):
            if offset <= len(part) - 1 or n == len(parts) - 1:
                line, index = first + n, offset
                break
            offset -= len(part)
        pos = self.positionFromLineIndex(line, index)
        send = self.SendScintilla
        # Style up to the caret from where the lexer left off, so it knows whether
        # we are inside a comment or script (starting mid-text would lose that state).
        caret = send(self.SCI_GETCURRENTPOS)
        done = send(self.SCI_GETENDSTYLED)
        if done < caret:
            send(self.SCI_COLOURISE, done, caret)
        style = send(self.SCI_GETSTYLEAT, pos)
        return not (style in (9, 17) or style >= 40)   # HTML comment / CDATA / script languages

    def handle_auto_tags(self, event):
        """In HTML/XML: > after `<div` adds `</div>`, `</` completes the open tag, and
        Enter between `<div>|</div>` opens an indented line. True if the key was handled."""
        if self.lexer_class not in (QsciLexerHTML, QsciLexerXML) \
                or not self.settings.get("auto_close_tags"):
            return False
        send = self.SendScintilla
        if send(self.SCI_GETSELECTIONS) > 1 or self.hasSelectedText() or self.isListActive():
            return False
        mods = event.modifiers() & ~(Qt.KeyboardModifier.ShiftModifier
                                     | Qt.KeyboardModifier.KeypadModifier)
        altgr = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier
        if mods not in (Qt.KeyboardModifier.NoModifier, altgr):
            return False
        html = self.lexer_class is QsciLexerHTML

        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            line, idx = self.getCursorPosition()
            text = self.text(line)
            m = re.search(rf"<({markup._NAME})(?:{markup._ATTRS})>$", text[:idx], re.S)
            if m and text[idx:].startswith(f"</{m.group(1)}") \
                    and markup.tag_just_opened(text[m.start():idx - 1], html):
                lead = re.match(r"[ \t]*", text).group()
                unit = "\t" if self.indentationsUseTabs() else " " * self.tabWidth()
                eol = self.eol_string()
                self.beginUndoAction()
                self.insertAt(eol + lead + unit + eol + lead, line, idx)
                self.endUndoAction()
                caret = send(self.SCI_GETCURRENTPOS) + len((eol + lead + unit).encode("utf-8"))
                send(self.SCI_SETSEL, caret, caret)
                return True
            return False

        ch = event.text()
        if ch not in (">", "/"):
            return False
        parts, first, line, idx = self._text_before_caret()
        prefix = "".join(parts)
        rest = self.text(line)[idx:]

        if ch == ">":
            lt = prefix.rfind("<")
            if lt < 0 or len(prefix) - lt > 2000 or rest.startswith(">"):
                return False
            name = markup.tag_just_opened(prefix[lt:], html)
            if name is None or rest.startswith(f"</{name}") \
                    or not self._tag_start_is_markup(parts, first, lt):
                return False
            self.beginUndoAction()
            self.insertAt(f"></{name}>", line, idx)
            self.endUndoAction()
            self.setCursorPosition(line, idx + 1)
            return True

        if not prefix.endswith("<") or not self._tag_start_is_markup(parts, first, len(prefix) - 1):
            return False
        name = markup.unclosed_tag(prefix[:-1], html)
        if name is None:
            return False
        closing = f"/{name}" if rest.startswith(">") else f"/{name}>"
        self.beginUndoAction()
        self.insertAt(closing, line, idx)
        self.endUndoAction()
        self.setCursorPosition(line, idx + len(closing) + (1 if rest.startswith(">") else 0))
        return True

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

    def convert_eol(self, name):
        """Convert every line ending to LF / CRLF / CR (one undoable step). Returns
        False when nothing needed to change."""
        if name == self.eol_name and not self.mixed_eol:
            return False
        mode = self.EOL_MODES[name]
        self.beginUndoAction()
        self.convertEols(mode)
        self.endUndoAction()
        self.setEolMode(mode)           # new lines and pastes use it from now on
        self.mixed_eol = False
        self._eol_touched = True
        self.eolChanged.emit()
        return True

    def sync_eol_mode(self):
        """After undo/redo of a conversion: follow whatever the text now uses."""
        text = self.text()
        if not text:
            return
        name, mixed = fileio.detect_eol(text)
        if name != self.eol_name or mixed != self.mixed_eol:
            self.setEolMode(self.EOL_MODES[name])
            self.mixed_eol = mixed
            self.eolChanged.emit()

    def apply_file_info(self, info):
        """Adopt the encoding and line-ending style found when the file was read."""
        self.encoding = info.encoding
        self.mixed_eol = info.mixed_eol
        self._eol_touched = False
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

    scratch_path = None            # set by MainWindow: the Scratchpad file

    @property
    def is_scratch(self):
        return self.path is not None and self.path == Editor.scratch_path

    @property
    def display_name(self):
        if self.is_scratch:
            return "Scratchpad"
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


class ClickLabel(QLabel):
    """Status-bar label that acts like a button."""
    clicked = pyqtSignal()

    def __init__(self, text=""):
        super().__init__(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("ClickLabel:hover { background: rgba(128, 128, 128, 60); }")

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class MainWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.resize(1100, 700)
        self.project_dir = None   # folder shown in the sidebar / searched by Ctrl+P
        self.settings = settings or Settings()
        self.themes = themes.load_all(self.settings.dir)
        self.theme = self.themes.get(self.settings.get("theme"), themes.DARK)
        self.closed_paths = []    # most recently closed files, for Ctrl+Shift+T
        self.git = gitutil.GitMonitor(self)
        self.git.updated.connect(self.on_git_updated)
        self.git.commandDone.connect(self.on_git_command_done)
        self.git_state = {"root": None}
        self._git_then = {}       # label -> callback to run after that git command succeeds
        self.git_timer = QTimer(self)
        self.git_timer.setSingleShot(True)
        self.git_timer.setInterval(300)
        self.git_timer.timeout.connect(self.run_git_refresh)
        self.session_path = self.settings.dir / "session.json"
        self.backup_dir = self.settings.dir / "backups"
        self.history = history.HistoryStore(self.settings.dir)
        Editor.scratch_path = self.settings.dir / "scratchpad.txt"
        self.scratch_timer = QTimer(self)             # Scratchpad saves itself shortly after typing
        self.scratch_timer.setSingleShot(True)
        self.scratch_timer.setInterval(800)
        self.scratch_timer.timeout.connect(self.flush_scratch)
        self.before_scratch = None                    # tab to return to when toggling back
        self.backups_enabled = True       # main() turns this off for --new-instance windows
        self.backup_timer = QTimer(self)
        self.backup_timer.setSingleShot(True)
        self.backup_timer.setInterval(2500)
        self.backup_timer.timeout.connect(self.save_backups)
        self.mru = []             # editors, most recently used first (Ctrl+Tab)
        self.nav_back = []        # earlier caret locations (editor, line, index) for Alt+Left
        self.nav_forward = []     # locations left by going back, for Alt+Right
        self.nav_anchor = None    # where the caret last settled
        self._navigating = False  # True while Back/Forward moves the caret
        self.recent_path = self.settings.dir / "recent.json"
        self.recent = {"files": [], "folders": []}     # most recent first
        self._restoring = False                        # session restore doesn't count as "recent"
        self.load_recent()

        self.setMenuBar(hoverfx.FadeMenuBar(self))
        self.tabs = hoverfx.FadeTabWidget()
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.setDocumentMode(True)
        self.tabs.tabCloseRequested.connect(lambda i, t=self.tabs: self.close_tab(i, t))
        self.tabs.currentChanged.connect(self.update_window_title)

        # Second pane (hidden until View > Split). Editors live in exactly one pane.
        self.tabs2 = hoverfx.FadeTabWidget()
        self.tabs2.setTabsClosable(True)
        self.tabs2.setMovable(True)
        self.tabs2.setDocumentMode(True)
        self.tabs2.tabCloseRequested.connect(lambda i, t=self.tabs2: self.close_tab(i, t))
        self.tabs2.currentChanged.connect(self.update_window_title)
        self.active_tabs = self.tabs
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("paneSplitter")
        self.splitter.setHandleWidth(3)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(self.tabs)
        self.splitter.addWidget(self.tabs2)
        self.tabs2.hide()

        # Tabs on top, Find/Replace bar underneath (hidden until Ctrl+F)
        self.find_bar = FindBar(self.current_editor)
        self.find_bar.hide()

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.splitter)
        layout.addWidget(self.find_bar)
        self.setCentralWidget(container)

        self.create_sidebar()
        self.create_actions()
        self.create_menus()
        self.create_status_bar()
        self.keys = keybindings.KeyBindings()
        self.apply_keybindings(startup=True)
        apply_app_theme(QApplication.instance(), self.theme)

        # Drag files onto the window to open them (editors and the tab bar are
        # handled separately because they would otherwise swallow the drop)
        self.setAcceptDrops(True)
        self.tabs.tabBar().installEventFilter(self)
        self.tabs2.tabBar().installEventFilter(self)
        QApplication.instance().focusChanged.connect(self.on_focus_changed)

        # Look for edits made by other programs when the window regains focus
        # or another tab is shown
        self._checking_external = False
        QApplication.instance().applicationStateChanged.connect(self.on_app_state_changed)
        self.tabs.currentChanged.connect(lambda *_: self.schedule_external_check())
        self.tabs2.currentChanged.connect(lambda *_: self.schedule_external_check())

        self.add_tab()

    # ---------- Sidebar ----------
    def create_sidebar(self):
        self.fs_model = QFileSystemModel(self)
        self.fs_model.setReadOnly(True)
        self.fs_model.setIconProvider(fileicons.LanguageIconProvider())   # language badges; folders unchanged

        self.tree = QTreeView()
        self.tree.setModel(self.fs_model)
        for column in (1, 2, 3):          # hide size / type / date
            self.tree.hideColumn(column)
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree_delegate = hoverfx.FadeItemDelegate(self.tree, self.fs_model)
        self.tree_delegate.color_for = self.git_color_for
        self.tree.setItemDelegate(self.tree_delegate)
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

        # Find in Files and Build Results panels (bottom) are created on first use
        self.fif = self.fif_dock = None
        self.build_panel = self.build_dock = None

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
        self.schedule_git_refresh()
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
            group = self.group_of(editor)
            if group is not None:
                group.removeTab(group.indexOf(editor))
            editor.deleteLater()
        self.settle_empty_panes()

    def tree_reveal(self, path):
        if sys.platform == "win32":
            import subprocess
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(["explorer", "/select,", str(path)], creationflags=flags)
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path if path.is_dir() else path.parent)))

    # ---------- Hot exit / crash recovery ----------
    # Modified tabs (and untitled tabs with text) are copied to <config>/backups a moment
    # after you stop typing. They come back on the next start, after a crash or a normal exit.
    def schedule_backup(self):
        if self.backups_enabled:
            self.backup_timer.start()

    def on_editor_text_changed(self, editor):
        editor.backup_dirty = True
        self.schedule_backup()
        if editor.is_scratch and editor.isModified():
            self.scratch_timer.start()

    # ---------- Scratchpad ----------
    def flush_scratch(self):
        """Write the Scratchpad to disk without asking (it has no 'unsaved' state)."""
        for editor in self.editors():
            if editor.is_scratch and editor.isModified():
                try:
                    editor.disk_stamp = fileio.write_file(editor.path, editor.text(), "utf-8")
                except (OSError, UnicodeEncodeError):
                    continue
                editor.setModified(False)
                self.update_tab_title(editor)

    def toggle_scratchpad(self):
        """One key: jump to the Scratchpad, press again to go back to where you were."""
        current = self.current_editor()
        if current is not None and current.is_scratch:
            back = self.before_scratch
            if back is not None and back in self.editors():
                self.activate_editor(back)
            return
        self.before_scratch = current
        path = Editor.scratch_path
        if not path.exists():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("", encoding="utf-8")
            except OSError as e:
                QMessageBox.critical(self, "Scratchpad", f"Could not create the Scratchpad:\n{e}")
                return
        self.open_path(path)
        editor = self.current_editor()
        if editor is not None:
            editor.setFocus()
            editor.setCursorPosition(max(0, editor.lines() - 1), len(editor.text(max(0, editor.lines() - 1))))

    def save_backups(self):
        if not self.backups_enabled:
            return
        entries, keep = [], set()
        try:
            for editor in self.editors():
                needs = editor.isModified() or (editor.path is None and editor.length() > 0)
                if not needs or editor.length() > 10_000_000:
                    continue
                self.backup_dir.mkdir(parents=True, exist_ok=True)
                bid = getattr(editor, "backup_id", None) or uuid.uuid4().hex
                editor.backup_id = bid
                file = self.backup_dir / f"{bid}.txt"
                if getattr(editor, "backup_dirty", True) or not file.exists():
                    with open(file, "w", encoding="utf-8", newline="") as f:
                        f.write(editor.text())
                    editor.backup_dirty = False
                line, index = editor.getCursorPosition()
                entries.append({"id": bid, "path": str(editor.path) if editor.path else None,
                                "line": line, "index": index})
                keep.add(bid)
            if entries:
                tmp = self.backup_dir / "index.json.tmp"
                tmp.write_text(json.dumps({"entries": entries}, indent=2), encoding="utf-8")
                os.replace(tmp, self.backup_dir / "index.json")
            self.prune_backups(keep)
        except OSError:
            pass

    def prune_backups(self, keep):
        if not self.backup_dir.is_dir():
            return
        for file in self.backup_dir.glob("*.txt"):
            if file.stem not in keep:
                file.unlink(missing_ok=True)
        if not keep:
            (self.backup_dir / "index.json").unlink(missing_ok=True)

    def restore_backups(self):
        if not self.backups_enabled:
            return
        try:
            data = json.loads((self.backup_dir / "index.json").read_text(encoding="utf-8"))
            entries = data["entries"]
        except (OSError, ValueError, KeyError, TypeError):
            return
        previous = self.current_editor()
        restored = 0
        self._restoring = True
        try:
            for item in entries:
                try:
                    with open(self.backup_dir / f"{item['id']}.txt", "r",
                              encoding="utf-8", newline="") as f:
                        text = f.read()
                    path = Path(item["path"]) if item.get("path") else None
                    if path is not None and path.is_file():
                        self.open_path(path)
                        editor = self.current_editor()
                        if editor is None or editor.path is None or \
                                gitutil.norm(editor.path) != gitutil.norm(path):
                            continue                     # the file could not be opened
                    else:
                        editor = self.add_tab(None, "")  # untitled, or the file was deleted
                    editor.setText(text)
                    editor.setModified(True)
                    editor.setCursorPosition(int(item.get("line", 0)), int(item.get("index", 0)))
                    editor.backup_id = item["id"]
                    editor.backup_dirty = False
                    restored += 1
                except (OSError, KeyError, TypeError, ValueError):
                    continue
        finally:
            self._restoring = False
        if previous is not None and previous in self.editors():
            self.show_editor(previous)
        if restored:
            self.statusBar().showMessage(f"Restored {restored} unsaved file(s)", 6000)
        self.save_backups()

    def auto_save_all(self):
        for editor in self.editors():
            if editor.path is None or not editor.isModified():
                continue
            stamp = fileio.file_stamp(editor.path)
            if stamp is not None and editor.disk_stamp is not None and stamp != editor.disk_stamp:
                continue                       # changed by another program: never overwrite silently
            self._write(editor, editor.path)

    # ---------- Recent files and folders ----------
    RECENT_MAX = 15

    def load_recent(self):
        try:
            data = json.loads(self.recent_path.read_text(encoding="utf-8"))
            for key in ("files", "folders"):
                self.recent[key] = [p for p in data.get(key, []) if isinstance(p, str)][:self.RECENT_MAX]
        except (OSError, ValueError, AttributeError):
            pass

    def add_recent(self, kind, path):
        if self._restoring:
            return
        path = str(path)
        items = self.recent[kind]
        items[:] = [p for p in items if os.path.normcase(p) != os.path.normcase(path)]
        items.insert(0, path)
        del items[self.RECENT_MAX:]
        self.save_recent()

    def save_recent(self):
        try:
            self.recent_path.parent.mkdir(parents=True, exist_ok=True)
            self.recent_path.write_text(json.dumps(self.recent, indent=2), encoding="utf-8")
        except OSError:
            pass

    def clear_recent(self):
        self.recent = {"files": [], "folders": []}
        self.save_recent()

    def open_recent(self, kind, path):
        target = Path(path)
        exists = target.is_dir() if kind == "folders" else target.is_file()
        if not exists:
            self.recent[kind] = [p for p in self.recent[kind] if p != path]
            self.save_recent()
            QMessageBox.information(self, "Open Recent", f"{path}\n\nno longer exists.")
            return
        if kind == "folders":
            self.open_folder(target)
        else:
            self.open_path(target)

    def fill_recent_menu(self):
        menu = self.recent_menu
        menu.clear()
        if not (self.recent["folders"] or self.recent["files"]):
            menu.addAction("(nothing yet)").setEnabled(False)
            return
        for kind, title in (("folders", "Folders"), ("files", "Files")):
            items = self.recent[kind]
            if not items:
                continue
            menu.addSection(title)
            for path in items:
                p = Path(path)
                parent = str(p.parent)
                if len(parent) > 45:
                    parent = parent[:15] + "..." + parent[-27:]
                label = f"{p.name or path}    ({parent})".replace("&", "&&")
                action = menu.addAction(label)
                action.setToolTip(path)
                action.triggered.connect(lambda _c=False, k=kind, pa=path: self.open_recent(k, pa))
        menu.addSeparator()
        menu.addAction("Clear Recent", self.clear_recent)

    # ---------- Git ----------
    GIT_COLORS = {"modified": "#e2c08d", "added": "#73c991", "untracked": "#73c991",
                  "deleted": "#c74e39", "conflict": "#e51400"}

    def git_enabled(self):
        return bool(self.settings.get("git"))

    def git_color_for(self, path):
        if not self.git_enabled() or self.git_state.get("root") is None:
            return None
        key = gitutil.norm(path)
        kind = self.git_state["files"].get(key)
        if kind is None and key in self.git_state["dirs"]:
            kind = "modified"
        return QColor(self.GIT_COLORS[kind]) if kind else None

    def schedule_git_refresh(self):
        if self.git_enabled():
            self.git_timer.start()

    def run_git_refresh(self):
        if not self.git_enabled():
            self.on_git_updated({"root": None})
            return
        base = self.project_dir
        if base is None:
            editor = self.current_editor()
            base = editor.path.parent if editor is not None and editor.path else None
        paths = [e.path for e in self.editors() if e.path]
        self.git.refresh(base, paths)

    def on_git_updated(self, result):
        self.git_state = result
        root = result.get("root")
        if root is None:
            self.git_label.hide()
        else:
            self.git_label.setText(f"Git: {result['branch']}{'*' if result['dirty'] else ''}")
            self.git_label.show()
        heads = result.get("heads", {})
        for editor in self.editors():
            if root is not None and editor.path and gitutil.norm(editor.path) in heads:
                editor.set_git_base(heads[gitutil.norm(editor.path)], True)
            else:
                editor.set_git_base(None, False)
        self.tree.viewport().update()

    def git_target(self):
        """(root, path relative to the repo) for the current file, or None with a message."""
        root = self.git_state.get("root")
        if root is None:
            QMessageBox.information(self, "Git", "This folder is not inside a git repository.")
            return None
        editor = self.current_editor()
        if editor is None or editor.path is None:
            QMessageBox.information(self, "Git", "Save the file first.")
            return None
        return root, Path(os.path.relpath(editor.path, root)).as_posix()

    def git_command(self, label, *args, then=None):
        root = self.git_state.get("root")
        if root is None:
            QMessageBox.information(self, "Git", "This folder is not inside a git repository.")
            return
        if then is not None:
            self._git_then[label] = then
        self.statusBar().showMessage(f"{label}...")
        self.git.command(label, root, args)

    def on_git_command_done(self, label, code, output):
        then = self._git_then.pop(label, None)
        if code != 0:
            QMessageBox.warning(self, f"Git: {label}", output or f"git exited with code {code}")
        else:
            first = output.splitlines()[0] if output else "done"
            self.statusBar().showMessage(f"{label}: {first}", 5000)
            if then is not None:
                then()
        self.schedule_external_check()
        self.schedule_git_refresh()

    def git_stage_file(self):
        target = self.git_target()
        if target:
            self.git_command("Stage File", "add", "--", target[1])

    def git_unstage_file(self):
        target = self.git_target()
        if target:
            self.git_command("Unstage File", "restore", "--staged", "--", target[1])

    def git_stage_all(self):
        if self.git_state.get("root") is not None:
            self.git_command("Stage All", "add", "-A")
        else:
            self.git_target()

    def git_commit(self):
        root = self.git_state.get("root")
        if root is None:
            self.git_target()
            return
        for editor in self.editors():
            if editor.isModified() and editor.path and self.settings.get("save_before_build"):
                self.save_file(editor)
        message, ok = QInputDialog.getMultiLineText(self, "Commit", "Commit message:")
        message = message.strip()
        if not ok or not message:
            return
        code, _out, _err = gitutil.run(root, "diff", "--cached", "--quiet")
        if code == 0:                               # nothing staged
            answer = QMessageBox.question(
                self, "Commit", "Nothing is staged.\n\nCommit all changes to tracked files?")
            if answer != QMessageBox.StandardButton.Yes:
                return
            self.git_command("Commit", "commit", "-a", "-m", message)
        else:
            self.git_command("Commit", "commit", "-m", message)

    def git_discard(self):
        target = self.git_target()
        if not target:
            return
        editor = self.current_editor()
        answer = QMessageBox.warning(
            self, "Discard Changes",
            f"Throw away ALL changes to {editor.display_name} since the last commit?\n\n"
            "This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.git_command("Discard Changes", "checkout", "HEAD", "--", target[1],
                         then=lambda e=editor: e.path and e.path.is_file() and self.reload_editor(e))

    def git_diff(self):
        target = self.git_target()
        if not target:
            return
        root, rel = target
        code, out, err = gitutil.run(root, "diff", "HEAD", "--", rel)
        diff = gitutil.text(out if code == 0 else err).strip()
        if not diff:
            self.statusBar().showMessage("No changes since the last commit", 3000)
            return
        self.add_tab(None, diff + "\n")

    def git_checkout(self):
        root = self.git_state.get("root")
        if root is None:
            self.git_target()
            return
        code, out, err = gitutil.run(root, "branch", "--format=%(refname:short)")
        branches = [b.strip() for b in gitutil.text(out).splitlines() if b.strip()]
        if code != 0 or not branches:
            QMessageBox.information(self, "Git", "No branches found.")
            return
        current = self.git_state.get("branch", "")
        start = branches.index(current) if current in branches else 0
        name, ok = QInputDialog.getItem(self, "Checkout Branch", "Branch:", branches, start, False)
        if ok and name and name != current:
            self.git_command("Checkout", "checkout", name)

    def open_folder(self, folder=None):
        if not folder:
            folder = QFileDialog.getExistingDirectory(self, "Open Folder")
            if not folder:
                return
        folder = Path(folder)
        if not folder.is_dir():
            return
        self.project_dir = folder
        self.add_recent("folders", folder)
        self.schedule_git_refresh()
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
        from ui.qt.quickopen import QuickOpen        # loaded on first use: keeps startup quick
        dialog = QuickOpen(self.project_dir, open_paths, self)
        dialog.chosen.connect(self.open_path)
        dialog.show_centered()

    # ---------- Go to Symbol (Ctrl+R) ----------
    def go_to_symbol(self):
        editor = self.current_editor()
        if editor is None:
            return
        from quill_core.domain import symbols
        found = symbols.find_symbols(editor.text(), symbols.suffix_of(editor.path))
        if not found:
            self.statusBar().showMessage("No symbols found in this file", 3000)
            return

        def jump(line):
            editor.go_to_line(line + 1)
            visible = editor.SendScintilla(editor.SCI_LINESONSCREEN)
            editor.setFirstVisibleLine(max(0, line - visible // 2))     # centre it

        commands = [("    " * s.depth + f"{s.kind} {s.name}", f"line {s.line + 1}",
                     lambda ln=s.line: jump(ln)) for s in found]
        from ui.qt.palette import CommandPalette
        dialog = CommandPalette(commands, self, placeholder="Go to symbol...")
        dialog.show_centered()

    # ---------- Ctrl+Tab: recently used tabs ----------
    def show_tab_switcher(self, forward=True):
        alive = set(self.editors())
        self.mru = [e for e in self.mru if e in alive]
        order = self.mru + [e for e in self.editors() if e not in self.mru]
        if len(order) < 2:
            return
        items = []
        for editor in order:
            label = editor.display_name + ("*" if editor.isModified() else "")
            where = str(editor.path.parent) if editor.path else "untitled"
            items.append((f"{label}      {where}", str(editor.path) if editor.path else "", editor))
        from ui.qt.tabswitcher import TabSwitcher
        dialog = TabSwitcher(items, forward, self.theme, self)
        dialog.chosen.connect(self.activate_editor)
        dialog.show_centered()

    def activate_editor(self, editor):
        if editor in self.editors():
            self.show_editor(editor)
            editor.setFocus()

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
        self.calc_action = make("Calculate", QKeySequence("Ctrl+Alt+="), lambda: self.calculate())
        self.scratchpad_action = make("Scratchpad", QKeySequence("Ctrl+Alt+N"),
                                      lambda: self.toggle_scratchpad())
        self.local_history_action = make("Local History...", QKeySequence(),
                                         lambda: self.show_local_history())
        self.reopen_action = make("Reopen Closed Tab", QKeySequence("Ctrl+Shift+T"),
                                  lambda: self.reopen_closed_tab())
        self.exit_action = make("Exit", QKeySequence("Ctrl+Q"), self.close)

        self.git_actions = [
            make("Git: Commit...", QKeySequence("Ctrl+Alt+C"), self.git_commit),
            make("Git: Stage File", QKeySequence(), self.git_stage_file),
            make("Git: Unstage File", QKeySequence(), self.git_unstage_file),
            make("Git: Stage All", QKeySequence(), self.git_stage_all),
            make("Git: Show Diff", QKeySequence(), self.git_diff),
            make("Git: Discard Changes", QKeySequence(), self.git_discard),
            make("Git: Checkout Branch...", QKeySequence(), self.git_checkout),
            make("Git: Pull", QKeySequence(), lambda: self.git_command("Pull", "pull", "--ff-only")),
            make("Git: Push", QKeySequence(), lambda: self.git_command("Push", "push")),
            make("Git: Refresh", QKeySequence(), self.run_git_refresh),
        ]

        self.split_right_action = make("Split Right", QKeySequence("Alt+Shift+2"),
                                       lambda: self.split_panes(Qt.Orientation.Horizontal))
        self.split_down_action = make("Split Down", QKeySequence("Alt+Shift+8"),
                                      lambda: self.split_panes(Qt.Orientation.Vertical))
        self.single_pane_action = make("Single Pane", QKeySequence("Alt+Shift+1"),
                                       self.single_pane)
        self.move_pane_action = make("Move Tab to Other Pane", QKeySequence("Ctrl+Alt+Right"),
                                     self.move_to_other_pane)
        self.focus_pane1_action = make("Focus First Pane", QKeySequence("Ctrl+1"),
                                       lambda: self.focus_pane(1))
        self.focus_pane2_action = make("Focus Second Pane", QKeySequence("Ctrl+2"),
                                       lambda: self.focus_pane(2))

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
        self.select_brackets_action = make("Select Inside Brackets", QKeySequence("Ctrl+Shift+M"),
                                           on_editor("select_in_brackets"))
        self.sort_action = make("Sort Lines", QKeySequence(), on_editor("sort_lines"))
        self.trim_action = make("Trim Trailing Whitespace", QKeySequence(),
                                on_editor("trim_trailing_whitespace"))
        self.upper_action = make("Convert to Uppercase", QKeySequence(), on_editor("to_uppercase"))
        self.lower_action = make("Convert to Lowercase", QKeySequence(), on_editor("to_lowercase"))

        # Go
        self.find_in_files_action = make("Find in Files...", QKeySequence("Ctrl+Shift+F"),
                                         lambda: self.show_find_in_files())
        self.replace_in_files_action = make("Replace in Files...", QKeySequence("Ctrl+Shift+H"),
                                            lambda: self.show_find_in_files(replace=True))
        self.goto_symbol_action = make("Go to Symbol...", QKeySequence("Ctrl+R"),
                                       lambda: self.go_to_symbol())
        self.back_action = make("Jump Back", QKeySequence("Alt+Left"),
                                lambda: self.navigate_history(True))
        self.forward_action = make("Jump Forward", QKeySequence("Alt+Right"),
                                   lambda: self.navigate_history(False))
        self.toggle_bookmark_action = make("Toggle Bookmark", QKeySequence("Ctrl+F2"),
                                           on_editor("toggle_bookmark"))
        self.next_bookmark_action = make("Next Bookmark", QKeySequence("F2"),
                                         lambda: self.current_editor().goto_bookmark(True))
        self.prev_bookmark_action = make("Previous Bookmark", QKeySequence("Shift+F2"),
                                         lambda: self.current_editor().goto_bookmark(False))
        self.clear_bookmarks_action = make("Clear Bookmarks", QKeySequence("Ctrl+Shift+F2"),
                                           on_editor("clear_bookmarks"))
        self.jump_bracket_action = make("Jump to Matching Bracket", QKeySequence("Ctrl+M"),
                                        on_editor("jump_to_matching_bracket"))
        self.next_tab_action = make("Switch to Recent Tab", QKeySequence("Ctrl+Tab"),
                                    lambda: self.show_tab_switcher(True))
        self.prev_tab_action = make("Switch to Older Tab", QKeySequence("Ctrl+Shift+Tab"),
                                    lambda: self.show_tab_switcher(False))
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
        self.save_toggles = [
            (make_toggle("Trim Trailing Whitespace on Save", "trim_trailing_whitespace",
                         self.set_setting), "trim_trailing_whitespace"),
            (make_toggle("Ensure Newline at End on Save", "ensure_final_newline",
                         self.set_setting), "ensure_final_newline"),
            (make_toggle("Auto Save When Window Loses Focus", "auto_save", self.set_setting),
             "auto_save"),
            (make_toggle("Auto Reload Files Changed on Disk", "auto_reload", self.set_setting),
             "auto_reload"),
            (make_toggle("Hot Exit (keep unsaved changes on close)", "hot_exit",
                         self.set_setting), "hot_exit"),
        ]
        self.folding_action = make_toggle("Code Folding", "code_folding", self.set_setting)

        def on_editor(method, **kw):
            def run():
                editor = self.current_editor()
                if editor is not None:
                    getattr(editor, method)(**kw)
            return run
        self.zen_action = QAction("Zen Mode", self)
        self.zen_action.setCheckable(True)
        self.zen_action.setShortcut(QKeySequence("Shift+F11"))
        self.zen_action.triggered.connect(self.set_zen)
        self.fold_action = make("Fold", QKeySequence("Ctrl+Shift+["), on_editor("fold_current"))
        self.unfold_action = make("Unfold", QKeySequence("Ctrl+Shift+]"),
                                  on_editor("fold_current", expand=True))
        self.fold_all_action = make("Fold All", QKeySequence("Ctrl+K, Ctrl+0"),
                                    on_editor("fold_all"))
        self.unfold_all_action = make("Unfold All", QKeySequence("Ctrl+K, Ctrl+J"),
                                      on_editor("fold_all", expand=True))
        self.zoom_in_action = make("Zoom In", QKeySequence("Ctrl+="), lambda: self.zoom(1))
        self.zoom_out_action = make("Zoom Out", QKeySequence("Ctrl+-"), lambda: self.zoom(-1))
        self.zoom_reset_action = make("Reset Zoom", QKeySequence("Ctrl+0"), lambda: self.zoom(0))

        # Build
        self.build_action = make("Build", QKeySequence("F7"), lambda: self.run_build())
        self.build_with_action = make("Build With...", QKeySequence("Ctrl+Shift+B"),
                                      lambda: self.build_with())
        self.cancel_build_action = make("Cancel Build", QKeySequence("Ctrl+Pause"),
                                        lambda: self.build_panel is not None and self.build_panel.cancel())
        self.next_error_action = make("Next Result", QKeySequence("F4"),
                                      lambda: self.build_error(True))
        self.prev_error_action = make("Previous Result", QKeySequence("Shift+F4"),
                                      lambda: self.build_error(False))
        self.show_build_action = make("Show Build Results", QKeySequence("Ctrl+Shift+F7"),
                                      lambda: self.show_build_results())
        self.open_build_systems_action = make("Open Build Systems (JSON)", QKeySequence(),
                                              lambda: self.open_build_systems_file())

        self.font_action = make("Font...", QKeySequence(), lambda: self.choose_font())
        self.settings_action = make("Open Settings (JSON)", QKeySequence("Ctrl+,"),
                                    lambda: self.open_settings())
        self.keybindings_action = make("Open Key Bindings (JSON)", QKeySequence(),
                                       lambda: self.open_keybindings())
        self.default_keybindings_action = make("Open Default Key Bindings", QKeySequence(),
                                               lambda: self.open_default_keybindings())

    def create_menus(self):
        file_menu = self.menuBar().addMenu("&File")
        file_menu.addAction(self.new_action)
        file_menu.addAction(self.scratchpad_action)
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.open_folder_action)
        self.recent_menu = file_menu.addMenu("Open &Recent")
        self.recent_menu.aboutToShow.connect(self.fill_recent_menu)
        file_menu.addSeparator()
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addAction(self.local_history_action)
        file_menu.addSeparator()
        file_menu.addAction(self.close_tab_action)
        file_menu.addAction(self.reopen_action)
        file_menu.addAction(self.exit_action)

        edit_menu = self.menuBar().addMenu("&Edit")
        edit_menu.addAction(self.find_action)
        edit_menu.addAction(self.find_next_action)
        edit_menu.addAction(self.find_prev_action)
        edit_menu.addAction(self.replace_action)
        edit_menu.addAction(self.calc_action)
        edit_menu.addAction(self.find_in_files_action)
        edit_menu.addAction(self.replace_in_files_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.next_occurrence_action)
        edit_menu.addAction(self.select_line_action)
        edit_menu.addAction(self.duplicate_action)
        edit_menu.addAction(self.delete_line_action)
        edit_menu.addAction(self.move_up_action)
        edit_menu.addAction(self.move_down_action)
        edit_menu.addAction(self.comment_action)
        edit_menu.addAction(self.select_brackets_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.sort_action)
        edit_menu.addAction(self.trim_action)
        edit_menu.addAction(self.upper_action)
        edit_menu.addAction(self.lower_action)

        view_menu = self.menuBar().addMenu("&View")
        view_menu.addAction(self.zen_action)
        view_menu.addAction(self.toggle_sidebar_action)
        view_menu.addSeparator()
        split_menu = view_menu.addMenu("Split")
        for action in (self.split_right_action, self.split_down_action, self.single_pane_action,
                       self.move_pane_action, self.focus_pane1_action, self.focus_pane2_action):
            split_menu.addAction(action)
        view_menu.addSeparator()
        view_menu.addAction(self.wrap_action)
        view_menu.addAction(self.whitespace_action)
        view_menu.addAction(self.line_numbers_action)
        view_menu.addAction(self.minimap_action)
        view_menu.addAction(self.folding_action)
        view_menu.addSeparator()
        for action in (self.fold_action, self.unfold_action,
                       self.fold_all_action, self.unfold_all_action):
            view_menu.addAction(action)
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

        git_menu = self.menuBar().addMenu("&Git")
        for index, action in enumerate(self.git_actions):
            action.setText(action.text().replace("Git: ", ""))
            if index in (1, 4, 6, 7, 9):
                git_menu.addSeparator()
            git_menu.addAction(action)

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
        go_menu.addAction(self.goto_symbol_action)
        go_menu.addAction(self.jump_bracket_action)
        go_menu.addSeparator()
        go_menu.addAction(self.back_action)
        go_menu.addAction(self.forward_action)
        go_menu.addSeparator()
        for action in (self.toggle_bookmark_action, self.next_bookmark_action,
                       self.prev_bookmark_action, self.clear_bookmarks_action):
            go_menu.addAction(action)
        go_menu.addSeparator()
        go_menu.addAction(self.next_tab_action)
        go_menu.addAction(self.prev_tab_action)
        go_menu.addSeparator()
        go_menu.addAction(self.palette_action)

        prefs_menu = self.menuBar().addMenu("&Preferences")
        prefs_menu.addAction(self.font_action)
        prefs_menu.addAction(self.settings_action)
        prefs_menu.addAction(self.keybindings_action)
        prefs_menu.addAction(self.default_keybindings_action)
        prefs_menu.addAction(self.open_build_systems_action)
        prefs_menu.addSeparator()
        for action, _key in self.save_toggles:
            prefs_menu.addAction(action)

    # ---------- Status bar ----------
    def create_status_bar(self):
        bar = self.statusBar()
        bar.setSizeGripEnabled(False)
        self.pos_label = QLabel("Line 1, Column 1")
        self.indent_label = QLabel("")
        self.lang_label = QLabel("Plain Text")
        self.eol_label = ClickLabel("")  # line endings: click to convert
        self.enc_label = ClickLabel("")  # encoding: click to reopen / save with another
        self.eol_label.setToolTip("Line endings (click to convert)")
        self.enc_label.setToolTip("Encoding (click to reopen or save with another)")
        self.eol_label.clicked.connect(self.show_eol_menu)
        self.enc_label.clicked.connect(self.show_encoding_menu)
        self.git_label = QLabel("")      # current git branch (hidden outside a repository)
        self.git_label.hide()
        for label in (self.pos_label, self.indent_label, self.eol_label, self.enc_label,
                      self.lang_label, self.git_label):
            label.setContentsMargins(10, 0, 10, 0)
            bar.addPermanentWidget(label)
        self.tabs.currentChanged.connect(lambda *_: self.update_status())
        self.tabs2.currentChanged.connect(lambda *_: self.update_status())
        self.tabs.currentChanged.connect(lambda *_: self.on_tab_changed())
        self.tabs2.currentChanged.connect(lambda *_: self.on_tab_changed())

    def _popup_above(self, menu, label):
        menu.exec(label.mapToGlobal(QPoint(0, -menu.sizeHint().height())))

    def show_eol_menu(self):
        editor = self.current_editor()
        if editor is None:
            return
        menu = QMenu(self)
        group = QActionGroup(menu)
        for name, text in (("LF", "LF  (Unix / macOS)"), ("CRLF", "CRLF  (Windows)"),
                           ("CR", "CR  (classic Mac)")):
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setActionGroup(group)
            action.setChecked(name == editor.eol_name and not editor.mixed_eol)
            action.triggered.connect(lambda _c=False, n=name: self.convert_line_endings(n))
        self._popup_above(menu, self.eol_label)

    def convert_line_endings(self, name):
        editor = self.current_editor()
        if editor is None:
            return
        if editor.convert_eol(name):
            self.statusBar().showMessage(f"Line endings converted to {name}", 3000)
        self.update_status()

    def show_encoding_menu(self):
        editor = self.current_editor()
        if editor is None:
            return
        menu = QMenu(self)
        reopen = menu.addMenu("Reopen with Encoding")
        reopen.setEnabled(editor.path is not None)
        save = menu.addMenu("Save with Encoding")
        for key, label in fileio.ENCODING_LABELS.items():
            action = reopen.addAction(label)
            action.triggered.connect(lambda _c=False, k=key: self.reopen_with_encoding(k))
            action = save.addAction(label)
            action.setCheckable(True)
            action.setChecked(key == editor.encoding)
            action.triggered.connect(lambda _c=False, k=key: self.save_with_encoding(k))
        self._popup_above(menu, self.enc_label)

    def reopen_with_encoding(self, encoding):
        """Decode the file on disk again with a different encoding."""
        editor = self.current_editor()
        if editor is None:
            return
        if editor.path is None:
            self.statusBar().showMessage("Save the file first: only saved files can be reopened", 4000)
            return
        if editor.isModified():
            answer = QMessageBox.question(
                self, "Reopen with Encoding",
                f"{editor.display_name} has unsaved changes. Reopening discards them.\n\nContinue?")
            if answer != QMessageBox.StandardButton.Yes:
                return
        if self.reload_editor(editor, encoding):
            self.statusBar().showMessage(
                f"Reopened as {fileio.ENCODING_LABELS.get(encoding, encoding)}", 3000)

    def save_with_encoding(self, encoding):
        """Save the file (asking for a name if it has none) in a different encoding."""
        editor = self.current_editor()
        if editor is None:
            return
        previous = editor.encoding
        editor.encoding = encoding
        if not self.save_file(editor):
            editor.encoding = previous          # cancelled or failed: nothing changed
        self.update_status()

    # ---------- Jump back / forward (Alt+Left / Alt+Right) ----------
    NAV_JUMP_LINES = 10       # a caret move this long counts as a jump worth remembering
    NAV_LIMIT = 100

    def _nav_loc(self, editor):
        line, index = editor.getCursorPosition()
        return (editor, line, index)

    def _nav_push(self, loc):
        if self.nav_back and self.nav_back[-1][0] is loc[0] and self.nav_back[-1][1] == loc[1]:
            self.nav_back[-1] = loc
        else:
            self.nav_back.append(loc)
            del self.nav_back[:-self.NAV_LIMIT]
        self.nav_forward.clear()

    def track_navigation(self, editor):
        """Called on every caret move of the current tab: a big move (Go to Line, a
        search hit, a bookmark, a symbol, Ctrl+End ...) remembers where we were."""
        if self._navigating:
            return
        here = self._nav_loc(editor)
        last = self.nav_anchor
        if (last is not None and last[0] is editor and not self._restoring
                and abs(here[1] - last[1]) >= self.NAV_JUMP_LINES):
            self._nav_push(last)
        self.nav_anchor = here

    def on_tab_changed(self):
        editor = self.current_editor()
        if editor is None or self._navigating:
            return
        last = self.nav_anchor
        if (last is not None and last[0] is not editor and not self._restoring
                and any(last[0] is e for e in self.editors())):
            self._nav_push(last)
        self.nav_anchor = self._nav_loc(editor)

    def navigate_history(self, backward):
        source, dest = ((self.nav_back, self.nav_forward) if backward
                        else (self.nav_forward, self.nav_back))
        target = None
        while source:
            loc = source.pop()
            if any(loc[0] is e for e in self.editors()):    # skip tabs that were closed
                target = loc
                break
        if target is None:
            self.statusBar().showMessage(
                "No earlier location" if backward else "No later location", 2000)
            return
        current = self.current_editor()
        if current is not None:
            dest.append(self._nav_loc(current))
        editor, line, index = target
        self._navigating = True
        try:
            self.show_editor(editor)
            line = min(line, max(0, editor.lines() - 1))
            editor.setCursorPosition(line, min(index, len(editor.text(line).rstrip("\r\n"))))
            editor.ensureLineVisible(line)
            editor.setFocus()
        finally:
            self._navigating = False
        self.nav_anchor = self._nav_loc(editor)
        self.update_status()

    def on_cursor_moved(self, editor):
        if editor is self.current_editor():
            self.track_navigation(editor)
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
        self.eol_label.setText(eol)
        self.enc_label.setText(fileio.ENCODING_LABELS.get(editor.encoding, editor.encoding))
        self.lang_label.setText(editor.language_name + ("  (large file)" if editor.large else ""))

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
                            (self.folding_action, "code_folding"),
                            *[(a, k) for a, k in self.save_toggles],
                            (self.spaces_action, "translate_tabs_to_spaces")):
            action.setChecked(bool(self.settings.get(key)))
        for action in self.theme_menu.actions():
            action.setChecked(action.text() == self.theme["name"])
        self.update_status()
        self.schedule_git_refresh()

    def set_setting(self, key, value):
        self.settings.set(key, value)
        self.apply_settings_everywhere()

    def set_theme(self, name):
        if name in self.themes:
            self.set_setting("theme", name)

    # ---------- Build ----------
    def run_build(self, system=None, variant=None):
        """F7: build the current file with the build system chosen for its extension."""
        from ui.qt import build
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
        self.show_build_results()
        self.build_panel.start(command, cwd, name, (variant or {}).get("file_regex")
                               or system.get("file_regex"))

    def build_with(self):
        """Ctrl+Shift+B: pick any build system / variant."""
        from ui.qt import build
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
        from ui.qt.palette import CommandPalette
        dialog = CommandPalette([(title, "", lambda s=system, v=variant: self.run_build(s, v))
                                 for title, system, variant in choices], self)
        dialog.show_centered()

    def build_error(self, forward):
        if self.build_panel is None or not self.build_panel.errors:
            self.statusBar().showMessage("No build results", 2000)
            return
        self.build_panel.next_error(forward)

    def open_build_systems_file(self):
        from ui.qt import build
        self.open_path(build.ensure_user_file())

    def open_snippets(self):
        self.open_path(snippets.STORE.ensure_file())

    def open_settings(self):
        self.open_path(self.settings.ensure_file())

    def open_keybindings(self):
        self.open_path(self.keys.ensure_file())

    def open_default_keybindings(self):
        self.apply_keybindings(report=False)        # also refreshes the reference list
        self.open_path(self.keys.write_defaults(self.default_bindings))

    def command_actions(self):
        """Every user-facing command as (name, QAction), in a stable order."""
        found, seen = [], set()
        candidates = [v for k, v in vars(self).items() if k.endswith("_action")]
        candidates += list(self.git_actions) + [a for a, _k in self.save_toggles]
        for action in candidates:
            if isinstance(action, QAction) and id(action) not in seen and action.text():
                seen.add(id(action))
                found.append((keybindings.display_title(action.text()), action))
        return found

    def apply_keybindings(self, startup=False, report=True):
        """(Re)apply keybindings.json on top of the built-in shortcuts."""
        commands = self.command_actions()
        if not hasattr(self, "builtin_shortcuts"):
            self.builtin_shortcuts = {id(a): a.shortcuts() for _t, a in commands}
            self.default_bindings = {
                t: [q.toString(QKeySequence.SequenceFormat.PortableText) for q in a.shortcuts()]
                for t, a in commands}
        overrides, problems = self.keys.load()
        for _title, action in commands:
            self.addAction(action)       # window-level too, so shortcuts work with the menu bar hidden (Zen)
        known = {keybindings.norm_title(t) for t, _a in commands}
        for _norm, (name, _sc) in overrides.items():
            if _norm not in known:
                problems.append(f"\"{name}\" isn't a command (names are shown in the menus "
                                f"and the command palette)")
        final = {}
        for title, action in commands:
            override = overrides.get(keybindings.norm_title(title))
            if override is not None:
                seqs = [QKeySequence(s, QKeySequence.SequenceFormat.PortableText)
                        for s in override[1]]
            else:
                seqs = self.builtin_shortcuts[id(action)]
            action.setShortcuts(seqs)
            final[title] = [q.toString(QKeySequence.SequenceFormat.PortableText) for q in seqs]
        problems += keybindings.find_conflicts(final)
        self.keybinding_problems = problems
        if report and problems:
            extra = f"  (+{len(problems) - 1} more)" if len(problems) > 1 else ""
            self.statusBar().showMessage(f"Key bindings: {problems[0]}{extra}", 10000)
        return problems

    def choose_font(self):
        from ui.qt.fontdialog import FontDialog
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
            self.new_action, self.scratchpad_action, self.open_action, self.open_folder_action,
            self.goto_file_action, self.goto_line_action, self.goto_symbol_action,
            self.next_tab_action, self.save_action,
            self.save_as_action, self.local_history_action, self.close_tab_action, self.reopen_action, self.find_action,
            self.replace_action, self.calc_action, self.find_in_files_action, self.replace_in_files_action, self.next_occurrence_action, self.select_line_action,
            self.duplicate_action, self.delete_line_action, self.move_up_action,
            self.move_down_action, self.comment_action, self.select_brackets_action,
            self.jump_bracket_action, self.back_action, self.forward_action,
            self.toggle_bookmark_action, self.next_bookmark_action, self.prev_bookmark_action,
            self.clear_bookmarks_action, self.sort_action,
            self.trim_action, self.upper_action, self.lower_action,
            self.toggle_sidebar_action, self.zen_action, self.zoom_in_action, self.zoom_out_action,
            self.zoom_reset_action, self.font_action, self.settings_action,
            self.keybindings_action, self.default_keybindings_action, self.build_action,
            self.build_with_action, self.cancel_build_action, self.next_error_action,
            self.prev_error_action, self.show_build_action, self.open_build_systems_action,
            self.split_right_action, self.split_down_action, self.single_pane_action,
            self.move_pane_action, self.fold_action, self.unfold_action,
            self.fold_all_action, self.unfold_all_action,
        ):
            add_action(action)

        for kind in ("folders", "files"):
            for path in self.recent[kind][:10]:
                commands.append((f"Open Recent: {path}", "",
                                 lambda k=kind, p=path: self.open_recent(k, p)))

        for action in self.git_actions:
            title = action.text()
            commands.append((title if title.startswith("Git") else f"Git: {title}",
                             action.shortcut().toString(), action.trigger))

        for action, _key in self.save_toggles:
            commands.append((f"Preferences: Toggle {action.text()}", "", action.trigger))

        for action, name in ((self.wrap_action, "Word Wrap"),
                             (self.whitespace_action, "Show Whitespace"),
                             (self.line_numbers_action, "Line Numbers"),
                             (self.minimap_action, "Minimap"),
                             (self.folding_action, "Code Folding"),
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

        for name in ("LF", "CRLF", "CR"):
            commands.append((f"Line Endings: Convert to {name}", "",
                             lambda n=name: self.convert_line_endings(n)))
        for key, label in fileio.ENCODING_LABELS.items():
            commands.append((f"Encoding: Reopen with {label}", "",
                             lambda k=key: self.reopen_with_encoding(k)))
            commands.append((f"Encoding: Save with {label}", "",
                             lambda k=key: self.save_with_encoding(k)))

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
        if sys.platform == "win32":
            commands.append(("Windows: Add \"Open with Quill\" to Explorer Menu", "",
                             lambda: self.windows_integration(True)))
            commands.append(("Windows: Remove \"Open with Quill\" from Explorer Menu", "",
                             lambda: self.windows_integration(False)))
        commands.append(("File: Exit", "Ctrl+Q", self.close))
        return commands

    def windows_integration(self, add):
        from quill_core.infrastructure import winintegration
        try:
            (winintegration.register if add else winintegration.unregister)()
        except OSError as exc:
            QMessageBox.warning(self, "Explorer integration", f"Couldn't change the registry:\n{exc}")
            return
        self.statusBar().showMessage("Explorer menu entry " + ("added" if add else "removed"), 4000)

    # ---------- Zen mode ----------
    zen_state = None

    def set_zen(self, on):
        """Distraction-free: full screen with only the editor. Everything comes back as it was."""
        if on == (self.zen_state is not None):
            return
        groups = (self.tabs, self.tabs2)
        if on:
            docks = [d for d in (self.dock, self.fif_dock, self.build_dock) if d is not None]
            self.zen_state = {
                "menu": self.menuBar().isVisible(),
                "status": self.statusBar().isVisible(),
                "docks": [(d, d.isVisible()) for d in docks],
                "bars": [(g.tabBar(), g.tabBar().isVisible()) for g in groups],
                "full": self.isFullScreen(),
                "maximized": self.isMaximized(),
            }
            self.menuBar().hide()
            self.statusBar().hide()
            for d in docks:
                d.hide()
            for g in groups:
                g.tabBar().hide()
            self.showFullScreen()
        else:
            state, self.zen_state = self.zen_state, None
            self.menuBar().setVisible(state["menu"])
            self.statusBar().setVisible(state["status"])
            for d, visible in state["docks"]:
                d.setVisible(visible)
            for bar, visible in state["bars"]:
                bar.setVisible(visible)
            if not state["full"]:
                self.showMaximized() if state["maximized"] else self.showNormal()
        self.zen_action.setChecked(self.zen_state is not None)
        editor = self.current_editor()
        if editor is not None:
            editor.setFocus()

    def set_syntax(self, lexer_class):
        editor = self.current_editor()
        if editor is not None:
            editor.set_language(lexer_class)
            self.update_status()

    def reload_settings(self):
        self.settings.load()
        self.themes = themes.load_all(self.settings.dir)
        self.apply_settings_everywhere()
        self.apply_keybindings()

    def show_palette(self):
        from ui.qt.palette import CommandPalette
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
                              "scroll": editor.firstVisibleLine(),
                              "bookmarks": editor.bookmark_lines()})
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
        self._restoring = True
        try:
            self._restore_session()
        finally:
            self._restoring = False

    def _restore_session(self):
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
                editor.set_bookmarks([int(n) for n in item.get("bookmarks", [])])
                if data.get("current") == item["path"]:
                    current = editor
            if current is not None:
                self.show_editor(current)
                current.setFocus()
        except (KeyError, TypeError, ValueError):
            pass

    # ---------- Find in Files ----------
    def ensure_find_in_files(self):
        if self.fif is not None:
            return
        from ui.qt.findinfiles import FindInFiles
        self.fif = FindInFiles(lambda: self.project_dir, self.has_unsaved_edits)
        self.fif.openRequested.connect(self.open_at)
        self.fif.filesChanged.connect(self.reload_replaced)
        self.fif_dock = QDockWidget("FIND IN FILES", self)
        self.fif_dock.setWidget(self.fif)
        self.fif_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.fif.closeRequested.connect(self.hide_find_in_files)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.fif_dock)
        if self.build_dock is not None:
            self.tabifyDockWidget(self.build_dock, self.fif_dock)
        self.fif_dock.hide()

    def ensure_build_panel(self):
        if self.build_panel is not None:
            return
        from ui.qt import build
        self.build_panel = build.BuildPanel()
        self.build_panel.openRequested.connect(
            lambda path, line, col: self.open_at(path, line, col - 1, 0))
        self.build_panel.closeRequested.connect(lambda: self.build_dock.hide())
        self.build_dock = QDockWidget("BUILD RESULTS", self)
        self.build_dock.setWidget(self.build_panel)
        self.build_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.build_dock)
        if self.fif_dock is not None:
            self.tabifyDockWidget(self.fif_dock, self.build_dock)
        self.build_dock.hide()

    def show_build_results(self):
        self.ensure_build_panel()
        self.build_dock.show()
        self.build_dock.raise_()

    def show_find_in_files(self, replace=False):
        if self.project_dir is None:
            self.open_folder()
            if self.project_dir is None:
                return
        editor = self.current_editor()
        selected = editor.selectedText() if editor is not None and editor.hasSelectedText() else ""
        self.ensure_find_in_files()
        self.fif_dock.show()
        self.fif.focus_search(selected, replace)
        if selected and "\n" not in selected:
            self.fif.search()

    def has_unsaved_edits(self, path):
        for editor in self.editors():
            if editor.path is not None and editor.isModified() and self._same_file(editor.path, path):
                return True
        return False

    @staticmethod
    def _same_file(a, b):
        try:
            return Path(a).resolve() == Path(b).resolve()
        except OSError:
            return False

    def reload_replaced(self, paths):
        """Replace in Files rewrote these files: refresh any open, unmodified tab."""
        for editor in self.editors():
            if editor.path is None or editor.isModified():
                continue
            if any(self._same_file(editor.path, p) for p in paths):
                self.reload_editor(editor)

    def hide_find_in_files(self):
        if self.fif_dock is not None:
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
        return self.active_tabs.currentWidget()

    def editors(self):
        return [group.widget(i) for group in (self.tabs, self.tabs2)
                for i in range(group.count())]

    # ---------- Split panes ----------
    def group_of(self, editor):
        for group in (self.tabs, self.tabs2):
            if group.indexOf(editor) != -1:
                return group
        return None

    def other_group(self, group=None):
        return self.tabs2 if (group or self.active_tabs) is self.tabs else self.tabs

    def show_editor(self, editor):
        """Switch to the tab holding this editor, in whichever pane it is."""
        group = self.group_of(editor)
        if group is not None:
            group.setCurrentWidget(editor)
            self.active_tabs = group

    def on_focus_changed(self, _old, new):
        if new is None or self.tabs2.isHidden():
            return
        for group in (self.tabs, self.tabs2):
            if group.isAncestorOf(new) and group is not self.active_tabs:
                self.active_tabs = group
                self.update_window_title()
                self.update_status()
                return

    def split_panes(self, orientation):
        """Show the current tab in a second pane next to / below the first."""
        if not self.tabs2.isHidden():          # already split: just rotate the layout
            self.splitter.setOrientation(orientation)
            return
        editor = self.current_editor()
        if editor is None:
            return
        self.splitter.setOrientation(orientation)
        if self.tabs.count() == 1:             # keep something in the first pane
            self.active_tabs = self.tabs
            self.add_tab()
            self.show_editor(editor)
        self.tabs2.show()
        total = self.splitter.width() if orientation == Qt.Orientation.Horizontal else self.splitter.height()
        self.splitter.setSizes([total // 2, total // 2])
        self.move_editor(editor, self.tabs2)
        editor.setFocus()

    def move_editor(self, editor, dest):
        src = self.group_of(editor)
        if src is None or src is dest:
            return
        src.removeTab(src.indexOf(editor))
        dest.addTab(editor, editor.display_name)
        self.update_tab_title(editor)
        dest.setCurrentWidget(editor)
        self.active_tabs = dest
        editor.show()
        self.settle_empty_panes()
        editor.setFocus()

    def move_to_other_pane(self):
        if self.tabs2.isHidden():
            self.split_panes(Qt.Orientation.Horizontal)
        else:
            editor = self.current_editor()
            if editor is not None:
                self.move_editor(editor, self.other_group())

    def focus_pane(self, number):
        group = self.tabs if number == 1 else self.tabs2
        if group.isHidden() or group.currentWidget() is None:
            return
        self.active_tabs = group
        group.currentWidget().setFocus()

    def single_pane(self):
        """Merge the second pane's tabs back into the first and hide it."""
        for editor in [self.tabs2.widget(i) for i in range(self.tabs2.count())]:
            self.tabs2.removeTab(self.tabs2.indexOf(editor))
            self.tabs.addTab(editor, editor.display_name)
            self.update_tab_title(editor)
        self.tabs2.hide()
        self.active_tabs = self.tabs
        current = self.tabs.currentWidget()
        if current is None:
            self.add_tab()
        else:
            current.setFocus()

    def settle_empty_panes(self):
        """Called after tabs leave a pane: collapse the split or keep one tab open."""
        if self.tabs2.isHidden():
            if self.tabs.count() == 0:
                self.add_tab()
        elif self.tabs2.count() == 0:
            self.single_pane()
        elif self.tabs.count() == 0:
            self.single_pane()
        self.update_window_title()
        self.update_status()

    def add_tab(self, path=None, text="", info=None):
        editor = Editor(path, self.settings, self.theme)
        if info is not None:
            editor.apply_file_info(info)
        editor.filesDropped.connect(self.open_dropped)
        editor.statusMessage.connect(lambda msg: self.statusBar().showMessage(msg, 3000))
        editor.eolChanged.connect(lambda e=editor: self.on_cursor_moved(e))
        editor.cursorPositionChanged.connect(lambda *_a, e=editor: self.on_cursor_moved(e))
        editor.selectionChanged.connect(lambda e=editor: self.on_cursor_moved(e))
        if text:
            editor.setText(text)
        editor.setModified(False)
        editor.modificationChanged.connect(
            lambda _modified, e=editor: self.update_tab_title(e)
        )
        self.schedule_git_refresh()
        editor.installEventFilter(self)
        editor.textChanged.connect(lambda e=editor: self.on_editor_text_changed(e))
        self.schedule_backup()
        index = self.active_tabs.addTab(editor, editor.display_name)
        self.active_tabs.setCurrentIndex(index)
        editor.setFocus()
        return editor

    def update_tab_title(self, editor):
        group = self.group_of(editor)
        if group is None:
            return
        index = group.indexOf(editor)
        star = "*" if editor.isModified() and not editor.is_scratch else ""
        group.setTabText(index, f"{editor.display_name}{star}")
        group.setTabToolTip(index, str(editor.path) if editor.path else "untitled")
        if editor is self.current_editor():
            self.update_window_title()

    def update_window_title(self, *_):
        editor = self.current_editor()
        if editor is None:
            return
        if editor in self.mru:
            self.mru.remove(editor)
        self.mru.insert(0, editor)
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
        if event.type() == QEvent.Type.KeyPress and isinstance(obj, Editor):
            # Ctrl+Tab / Ctrl+Shift+Tab: Scintilla would swallow it, so catch it first
            if (event.modifiers() & Qt.KeyboardModifier.ControlModifier
                    and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)):
                # whatever command the user bound to this key (Ctrl+Tab by default)
                combo = event.keyCombination()
                if event.key() == Qt.Key.Key_Backtab:     # Shift+Tab arrives as Backtab
                    combo = QKeyCombination(combo.keyboardModifiers()
                                            | Qt.KeyboardModifier.ShiftModifier, Qt.Key.Key_Tab)
                pressed = QKeySequence(combo)
                for _title, action in self.command_actions():
                    if any(q.matches(pressed) == QKeySequence.SequenceMatch.ExactMatch
                           for q in action.shortcuts()):
                        action.trigger()
                        return True
            return False
        if obj in (self.tabs.tabBar(), self.tabs2.tabBar()):
            if event.type() == QEvent.Type.MouseButtonPress:
                group = self.tabs if obj is self.tabs.tabBar() else self.tabs2
                if group is not self.active_tabs:
                    self.active_tabs = group
                    self.update_window_title()
                    self.update_status()
        if obj in (self.tabs.tabBar(), self.tabs2.tabBar()) and event.type() in (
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
            self.schedule_git_refresh()
        elif state == Qt.ApplicationState.ApplicationInactive and self.settings.get("auto_save"):
            self.auto_save_all()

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
            if not editor.isModified() and self.settings.get("auto_reload"):
                # nothing of yours to lose: just show what is on disk now
                if self.reload_editor(editor):
                    self.statusBar().showMessage(f"{name} reloaded (changed on disk)", 4000)
                return
            if editor.isModified():
                text = (f"{name} was changed by another program, and you also have "
                        "unsaved changes here.\n\nReload from disk and lose your "
                        "changes?")
            else:
                text = f"{name} was changed by another program.\n\nReload it?"
            self.show_editor(editor)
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

    def reload_editor(self, editor, encoding=None):
        try:
            info = fileio.read_file(editor.path, encoding)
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
                self.show_editor(editor)
                self.add_recent("files", editor.path)
                return

        try:
            info = fileio.read_file(path)
        except fileio.FileIOError as e:
            QMessageBox.critical(self, "Error", f"Could not open {path.name}:\n{e}")
            return
        text = info.text
        self.add_recent("files", path)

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

    def calculate(self):
        """Selection -> its result. No selection -> append " = result" to the line's expression."""
        editor = self.current_editor()
        if editor is None:
            return
        try:
            if editor.hasSelectedText():
                text = editor.selectedText()
                result = calc.calculate_text(text)
                value = calc.evaluate(text)[0]
                editor.replaceSelectedText(result)
                shown = text.strip()
            else:
                line, _index = editor.getCursorPosition()
                body = editor.text(line).rstrip("\r\n")
                new_line, shown, result, value = calc.calculate_line(body)
                editor.beginUndoAction()
                editor.setSelection(line, 0, line, len(body))
                editor.replaceSelectedText(new_line)
                editor.endUndoAction()
                editor.setCursorPosition(line, len(new_line))
        except calc.CalcError as e:
            self.statusBar().showMessage(f"Calculate: {e}", 5000)
            return
        extra = calc.extras(value)
        self.statusBar().showMessage(f"{shown} = {result}" + (f"    ({extra})" if extra else ""), 8000)

    def keep_baseline(self, path):
        """First save of a file Quill has no history for: keep what is on disk, so the
        version from before your edits can be restored too."""
        if not self.settings.get("local_history") or self.history.has_history(path):
            return
        try:
            if path.is_file():
                self.history.snapshot(path, fileio.read_file(path).text)
        except (fileio.FileIOError, OSError):
            pass

    def show_local_history(self):
        editor = self.current_editor()
        if editor is None:
            return
        if editor.path is None:
            QMessageBox.information(self, "Local History",
                                    "Save this file first: history is kept for saved files.")
            return
        dialog = history.HistoryDialog(self.history, editor.path, editor.text(),
                                       QFont(self.settings.get("font_family"),
                                             max(9, self.settings.get("font_size") - 1)), self)
        if dialog.exec() and dialog.restored_text is not None:
            # as one undoable edit, so Ctrl+Z brings the current text back
            editor.beginUndoAction()
            editor.selectAll()
            editor.replaceSelectedText(dialog.restored_text)
            editor.endUndoAction()
            editor.setCursorPosition(0, 0)
            self.statusBar().showMessage("Version restored - Ctrl+Z undoes it, Ctrl+S saves it", 8000)

    def _write(self, editor, path):
        editor.prepare_for_save(path, self.settings.get("trim_trailing_whitespace"),
                                self.settings.get("ensure_final_newline"))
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
        self.keep_baseline(path)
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
        if self.settings.get("local_history"):
            self.history.snapshot(path, text)
        self.update_status()
        self.schedule_git_refresh()
        self.schedule_backup()
        if path != editor.path:
            self.add_recent("files", path)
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
        try:
            is_keys = path.resolve() == self.keys.path.resolve()
        except OSError:
            is_keys = False
        if is_keys:
            problems = self.apply_keybindings(report=False)   # keybindings.json applies on save
            if problems:
                QMessageBox.warning(self, "Key bindings",
                                    "Some key bindings were not applied:\n\n- "
                                    + "\n- ".join(problems))
            else:
                self.statusBar().showMessage("Key bindings applied", 3000)
        return True

    # ---------- Closing ----------
    def maybe_save(self, editor):
        """Ask to save unsaved changes. Returns False if the user cancels."""
        if not editor.isModified():
            return True
        if editor.is_scratch:
            self.flush_scratch()
            return True

        self.show_editor(editor)  # show the user which file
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
        self.close_tab(self.active_tabs.currentIndex(), self.active_tabs)

    def close_tab(self, index, group=None):
        group = group or self.active_tabs
        editor = group.widget(index)
        if editor is None or not self.maybe_save(editor):
            return
        if editor.path:
            self.closed_paths.append(editor.path)
        group.removeTab(index)
        editor.deleteLater()
        self.schedule_backup()
        self.settle_empty_panes()  # collapses an emptied split, always keeps one tab

    def closeEvent(self, event):
        self.flush_scratch()
        self.set_zen(False)           # so the saved session has the real layout
        if self.build_panel is not None:
            self.build_panel.cancel()
        if self.settings.get("hot_exit") and self.backups_enabled:
            self.backup_timer.stop()
            self.save_backups()       # unsaved work is kept and restored on the next start
        else:
            for editor in self.editors():
                if not self.maybe_save(editor):
                    event.ignore()
                    return
            self.backup_timer.stop()
            if self.backups_enabled:
                self.prune_backups(set())
        if self.settings.get("restore_session"):
            self.save_session()
        event.accept()


def resource_path(name):
    """Bundled data file: next to the script, or inside the PyInstaller bundle."""
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, name)


def main():
    if sys.platform == "win32" and ("--register-shell" in sys.argv or "--unregister-shell" in sys.argv):
        from quill_core.infrastructure import winintegration            # per-user Explorer menu, no admin; used by the installer too
        (winintegration.register if "--register-shell" in sys.argv else winintegration.unregister)()
        return 0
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
    window.backups_enabled = "--new-instance" not in sys.argv   # one backup folder, one window
    window.show()
    if server is not None:
        server.pathsReceived.connect(window.on_files_from_other_launch)
        app.aboutToQuit.connect(server.close)

    if not args and settings.get("restore_session"):
        window.restore_session()
    window.open_targets(targets)
    window.restore_backups()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
