"""Build systems (F7 Build, Ctrl+Shift+B Build With..., F4 next error, Ctrl+Pause cancel).

A build system is a dict:
    {"name": "Python", "selector": [".py"], "cmd": "$python -u $file",
     "working_dir": "$file_path", "file_regex": "optional regex with groups file,line[,col]",
     "variants": [{"name": "Run with -m", "cmd": "$python -m $file_base_name"}]}

Variables (already shell-quoted): $file  $file_path  $file_name  $file_base_name
$file_extension  $project_path  $python
User build systems live in <config dir>/build_systems.json (a list of the dicts above)
and are checked before the built-in ones. The file is re-read on every build.
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PyQt6.QtCore import Qt, QProcess, QProcessEnvironment, pyqtSignal
from PyQt6.QtGui import QFont, QTextCursor
from PyQt6.QtWidgets import (
    QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from quill_core.infrastructure.settings import config_dir

IS_WIN = sys.platform.startswith("win")
CREATE_NO_WINDOW = 0x08000000   # keeps a --noconsole exe from flashing console windows


def _hide_console(args):
    """QProcess.setCreateProcessArgumentsModifier hook (Windows only)."""
    try:
        args.flags |= CREATE_NO_WINDOW
    except Exception:
        pass

BUILTIN = [
    {"name": "Python", "selector": [".py", ".pyw"], "cmd": "$python -u $file"},
    {"name": "Node.js", "selector": [".js", ".mjs", ".cjs"], "cmd": "node $file"},
    {"name": "TypeScript (ts-node)", "selector": [".ts"], "cmd": "npx ts-node $file"},
    {"name": "Bash", "selector": [".sh"], "cmd": "bash $file"},
    {"name": "C", "selector": [".c"],
     "cmd": "gcc $file -o $file_base_name.out && ./$file_base_name.out" if not IS_WIN
     else "gcc $file -o $file_base_name.exe && $file_base_name.exe"},
    {"name": "C++", "selector": [".cpp"],
     "cmd": "g++ -std=c++17 $file -o $file_base_name.out && ./$file_base_name.out" if not IS_WIN
     else "g++ -std=c++17 $file -o $file_base_name.exe && $file_base_name.exe"},
    {"name": "Java", "selector": [".java"], "cmd": "javac $file && java $file_base_name"},
    {"name": "HTML (open in browser)", "selector": [".html", ".htm"], "cmd": "$python -m webbrowser $file"},
]

EXAMPLE_FILE = [
    {
        "name": "Make",
        "selector": [".c", ".h"],
        "cmd": "make",
        "working_dir": "$project_path",
        "variants": [{"name": "Make clean", "cmd": "make clean"}],
    }
]

# Default patterns that turn an output line into file:line[:col]
DEFAULT_REGEXES = [
    r'File "(?P<file>[^"]+)", line (?P<line>\d+)',                          # Python traceback
    r'(?P<file>(?:[A-Za-z]:)?[^\s:"\'()<>|*?]+?\.\w+):(?P<line>\d+)(?::(?P<col>\d+))?',  # gcc, node, javac...
    r'(?P<file>(?:[A-Za-z]:)?[^\s:"\'()<>|*?]+?\.\w+)\((?P<line>\d+)(?:,(?P<col>\d+))?\)',  # msvc / tsc
]

STYLE = """
BuildPanel { background: #252526; }
QPlainTextEdit { background: #1e1e1e; color: #d4d4d4; border: none; selection-background-color: #264f78; }
QPushButton { background: transparent; color: #d4d4d4; border: 1px solid transparent;
              padding: 3px 8px; border-radius: 2px; }
QPushButton:hover { background: #3a3d41; }
QPushButton:disabled { color: #6b6b6b; }
QLabel { color: #c5c5c5; }
"""


def user_build_file():
    return config_dir() / "build_systems.json"


def ensure_user_file():
    path = user_build_file()
    if not path.exists():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(EXAMPLE_FILE, indent=4) + "\n", encoding="utf-8")
        except OSError:
            pass
    return path


def load_systems():
    """User systems first, then built-ins."""
    systems = []
    try:
        data = json.loads(user_build_file().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data = [data]
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict) and isinstance(item.get("cmd"), str):
                item.setdefault("name", item["cmd"].split()[0])
                item["user"] = True
                systems.append(item)
    except (OSError, ValueError):
        pass
    return systems + [dict(b) for b in BUILTIN]


def systems_for(path, systems):
    ext = Path(path).suffix.lower() if path else ""
    return [s for s in systems if ext and ext in [e.lower() for e in s.get("selector", [])]]


def quote(value):
    return f'"{value}"' if IS_WIN else shlex.quote(str(value))


class PythonNotFound(Exception):
    """$python was requested from a frozen exe and no real interpreter exists."""


def _usable(path):
    """Skip the Microsoft Store 'python.exe' alias: it is a stub that opens the Store."""
    try:
        return os.stat(path).st_size > 0 or "WindowsApps" not in str(path)
    except OSError:
        return "WindowsApps" not in str(path)


def python_command():
    """Command prefix that runs a real Python interpreter, already quoted.

    From source that is sys.executable. In a frozen exe (PyInstaller) it is the
    editor itself, so running it would open another editor window; look for an
    interpreter on PATH or the Windows 'py' launcher instead.
    """
    if not getattr(sys, "frozen", False):
        return quote(sys.executable) if sys.executable else "python"
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found and _usable(found):
            return quote(found)
    if IS_WIN:
        launcher = shutil.which("py")
        if launcher:
            return f"{quote(launcher)} -3"
    raise PythonNotFound(
        "No Python interpreter was found. This build command needs one, and the "
        "editor's own executable can't run scripts.\n\n"
        "Install Python from python.org (tick 'Add python.exe to PATH'), or "
        "edit the build system's command in Preferences > Open Build Systems (JSON).")


def expand(template, editor_path, project_dir):
    p = Path(editor_path) if editor_path else None
    values = {
        "file": quote(p) if p else "",
        "file_path": quote(p.parent) if p else "",
        "file_name": quote(p.name) if p else "",
        "file_base_name": quote(p.stem) if p else "",
        "file_extension": p.suffix.lstrip(".") if p else "",
        "project_path": quote(project_dir) if project_dir else (quote(p.parent) if p else "."),
    }
    if "$python" in template:
        values["python"] = python_command()    # may raise PythonNotFound
    # longest names first so $file_name isn't eaten by $file
    for key in sorted(values, key=len, reverse=True):
        template = template.replace("$" + key, values[key])
    return template


def expand_dir(template, editor_path, project_dir):
    """Working dir: same variables but unquoted."""
    p = Path(editor_path) if editor_path else None
    values = {"file_path": str(p.parent) if p else "", "project_path": str(project_dir or (p.parent if p else "."))}
    for key in sorted(values, key=len, reverse=True):
        template = template.replace("$" + key, values[key])
    return template


class OutputView(QPlainTextEdit):
    lineActivated = pyqtSignal(int)

    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        self.lineActivated.emit(self.textCursor().blockNumber())


class BuildPanel(QWidget):
    openRequested = pyqtSignal(object, int, int)     # path, line, column
    closeRequested = pyqtSignal()
    finished = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self.proc = None
        self.started_at = 0.0
        self.cwd = "."
        self.regexes = [re.compile(r) for r in DEFAULT_REGEXES]
        self.errors = []          # [(block_number, Path, line, col)]
        self.current = -1
        self._buffer = ""
        self.title = QLabel("No build run yet")
        self.stop_btn = QPushButton("Stop")
        self.stop_btn.setEnabled(False)
        self.clear_btn = QPushButton("Clear")
        close_btn = QPushButton("✕")
        close_btn.setToolTip("Close panel")

        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        for w in (self.stop_btn, self.clear_btn, close_btn):
            top.addWidget(w)

        self.output = OutputView()
        self.output.setReadOnly(True)
        self.output.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        font = QFont("Consolas")
        font.setStyleHint(QFont.StyleHint.Monospace)
        font.setFixedPitch(True)
        self.output.setFont(font)
        self.output.lineActivated.connect(self._line_activated)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)
        layout.addLayout(top)
        layout.addWidget(self.output, 1)

        self.stop_btn.clicked.connect(self.cancel)
        self.clear_btn.clicked.connect(self.clear)
        close_btn.clicked.connect(self.closeRequested)

    # ---------- running ----------
    @property
    def running(self):
        return self.proc is not None and self.proc.state() != QProcess.ProcessState.NotRunning

    def clear(self):
        self.output.clear()
        self.errors = []
        self.current = -1
        self._buffer = ""

    def start(self, command, cwd, name, file_regex=None):
        if self.running:
            self.cancel()
        self.clear()
        self.cwd = cwd
        self.regexes = list(map(re.compile, DEFAULT_REGEXES))
        if file_regex:
            try:
                self.regexes.insert(0, re.compile(file_regex, re.M))
            except re.error:
                self.write(f"[invalid file_regex ignored: {file_regex}]\n")
        self.title.setText(f"Building: {name}")
        self.write(f"[Cmd: {command}]\n[Dir: {cwd}]\n\n")

        proc = QProcess(self)
        proc.setWorkingDirectory(cwd)
        proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        proc.setProcessEnvironment(env)
        if IS_WIN and hasattr(proc, "setCreateProcessArgumentsModifier"):
            proc.setCreateProcessArgumentsModifier(_hide_console)
        proc.readyReadStandardOutput.connect(self._read)
        proc.finished.connect(self._finished)
        proc.errorOccurred.connect(self._error)
        self.proc = proc
        self.started_at = time.monotonic()
        self.stop_btn.setEnabled(True)
        if IS_WIN:
            # Pass the command line verbatim: QProcess would otherwise escape the
            # inner quotes as \" which cmd.exe doesn't understand. /s strips the outer pair.
            proc.setProgram("cmd.exe")
            proc.setNativeArguments(f'/s /c "{command}"')
            proc.start()
        else:
            proc.start("/bin/sh", ["-c", command])

    def cancel(self):
        if not self.running:
            return
        proc = self.proc
        proc.blockSignals(True)
        # kill children too (the shell may have spawned the real program)
        if IS_WIN:
            subprocess.call(["taskkill", "/F", "/T", "/PID", str(proc.processId())],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=CREATE_NO_WINDOW)
        proc.kill()
        proc.waitForFinished(1000)
        proc.blockSignals(False)
        self._flush()
        self.write(f"\n[Build cancelled after {time.monotonic() - self.started_at:.1f}s]\n")
        self.title.setText("Build cancelled")
        self.stop_btn.setEnabled(False)
        self.proc = None

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput())
        self.write(data.decode("utf-8", errors="replace"))

    def _error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.write("[Failed to start the build command]\n")
            self.title.setText("Build failed to start")
            self.stop_btn.setEnabled(False)

    def _finished(self, code, _status):
        self._read()
        self._flush()
        secs = time.monotonic() - self.started_at
        suffix = "" if code == 0 else f" with exit code {code}"
        self.write(f"\n[Finished in {secs:.1f}s{suffix}]\n")
        n = len(self.errors)
        self.title.setText(("Build succeeded" if code == 0 else "Build failed")
                           + (f" - {n} error location{'s' if n != 1 else ''} (F4)" if n else ""))
        self.stop_btn.setEnabled(False)
        self.finished.emit(code)

    # ---------- output + error parsing ----------
    def write(self, text):
        self._buffer += text.replace("\r\n", "\n").replace("\r", "\n")
        *lines, self._buffer = self._buffer.split("\n")
        if lines:
            self._append("\n".join(lines) + "\n")

    def _flush(self):
        if self._buffer:
            tail, self._buffer = self._buffer, ""
            self._append(tail + "\n")

    def _append(self, text):
        bar = self.output.verticalScrollBar()
        stick = bar.value() >= bar.maximum() - 4
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        start_block = self.output.document().blockCount() - 1
        # the last block is the (empty) one we are appending to
        cursor.insertText(text)
        for offset, line in enumerate(text.split("\n")[:-1]):
            hit = self.parse_line(line)
            if hit:
                self.errors.append((start_block + offset, *hit))
        if stick:
            bar.setValue(bar.maximum())

    def resolve(self, name):
        path = Path(name)
        if not path.is_absolute():
            path = Path(self.cwd) / path
        return path if path.is_file() else None

    def parse_line(self, line):
        for regex in self.regexes:
            for m in regex.finditer(line):
                groups = m.groupdict()
                if "file" not in groups or "line" not in groups:
                    continue
                path = self.resolve(groups["file"])
                if path:
                    col = groups.get("col")
                    return path, int(groups["line"]), int(col) if col else 1
        return None

    # ---------- navigation ----------
    def _line_activated(self, block):
        for i, err in enumerate(self.errors):
            if err[0] == block:
                self.goto(i)
                return

    def goto(self, index):
        if not self.errors:
            return False
        self.current = index % len(self.errors)
        block, path, line, col = self.errors[self.current]
        cursor = QTextCursor(self.output.document().findBlockByNumber(block))
        cursor.select(QTextCursor.SelectionType.LineUnderCursor)
        self.output.setTextCursor(cursor)
        self.output.centerCursor()
        self.openRequested.emit(path, line, col)
        return True

    def next_error(self, forward=True):
        if not self.errors:
            return False
        step = 1 if forward else -1
        return self.goto(self.current + step if self.current >= 0 else (0 if forward else -1))
