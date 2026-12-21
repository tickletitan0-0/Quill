"""Basic git support: runs the `git` command line in background threads.

- snapshot():   branch, changed files, and the HEAD version of the open files
- line_marks(): which lines of a buffer were added / modified / deleted vs HEAD
- GitMonitor:   runs snapshots and commands off the UI thread and reports back by signal

Everything degrades quietly when git is missing or the folder is not a repository.
"""
import difflib
import os
import subprocess
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
MAX_DIFF_LINES = 5000


def norm(path):
    return os.path.normcase(os.path.normpath(str(path)))


def run(cwd, *args, timeout=30, optional_locks=False):
    """Run `git <args>` in cwd. Returns (returncode, stdout_bytes, stderr_bytes)."""
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")     # fail instead of waiting for a password
    if not optional_locks:
        env["GIT_OPTIONAL_LOCKS"] = "0"                  # don't fight other git processes
    try:
        proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,
                              timeout=timeout, creationflags=_FLAGS, env=env)
    except (OSError, subprocess.SubprocessError) as e:    # git missing, timeout, bad cwd...
        return 127, b"", str(e).encode("utf-8", "replace")
    return proc.returncode, proc.stdout, proc.stderr


def text(data):
    return data.decode("utf-8", "replace")


def find_root(base):
    base = Path(base)
    folder = base if base.is_dir() else base.parent
    code, out, _ = run(folder, "rev-parse", "--show-toplevel")
    if code != 0:
        return None
    return Path(text(out).strip())


def current_branch(root):
    code, out, _ = run(root, "symbolic-ref", "--short", "-q", "HEAD")
    if code == 0 and out.strip():
        return text(out).strip()
    code, out, _ = run(root, "rev-parse", "--short", "HEAD")
    return f"({text(out).strip()})" if code == 0 else "(no commits)"


def parse_status(root, data):
    """`git status --porcelain=v1 -z` -> ({abs path: kind}, {dirs containing changes})."""
    files, dirs = {}, set()
    parts = data.split(b"\0")
    i = 0
    while i < len(parts):
        entry = parts[i]
        i += 1
        if len(entry) < 4:
            continue
        xy, rel = text(entry[:2]), text(entry[3:]).rstrip("/")
        if xy[0] in "RC":
            i += 1                       # the next token is the original name
        if xy == "??":
            kind = "untracked"
        elif "U" in xy or xy in ("AA", "DD"):
            kind = "conflict"
        elif xy[0] == "A":
            kind = "added"
        elif "D" in xy:
            kind = "deleted"
        else:
            kind = "modified"
        path = Path(root) / rel
        files[norm(path)] = kind
        for parent in path.parents:
            key = norm(parent)
            if key in dirs or len(parent.parts) < len(Path(root).parts):
                break
            dirs.add(key)
    return files, dirs


def snapshot(base, editor_paths):
    """Everything the UI needs to know about the repository around `base`."""
    if base is None:
        return {"root": None}
    root = find_root(base)
    if root is None:
        return {"root": None}
    code, out, _ = run(root, "status", "--porcelain=v1", "-z", "--untracked-files=normal")
    files, dirs = parse_status(root, out) if code == 0 else ({}, set())
    heads = {}
    root_key = norm(root)
    for path in editor_paths:
        key = norm(path)
        if not key.startswith(root_key + os.sep):
            continue
        rel = Path(os.path.relpath(path, root)).as_posix()
        code, out, _ = run(root, "show", f"HEAD:{rel}")
        heads[key] = text(out) if code == 0 else None     # None: untracked / new file
    return {"root": root, "branch": current_branch(root), "files": files, "dirs": dirs,
            "dirty": bool(files), "heads": heads}


def line_marks(base_text, current_text):
    """{0-based line: 'added' | 'modified' | 'deleted'} for current_text vs base_text."""
    a, b = base_text.splitlines(), current_text.splitlines()
    if len(a) > MAX_DIFF_LINES or len(b) > MAX_DIFF_LINES:
        return {}
    marks = {}
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            for j in range(j1, j2):
                marks[j] = "added"
        elif tag == "replace":
            for j in range(j1, j2):
                marks[j] = "modified"
        elif tag == "delete":
            marks.setdefault(max(0, min(j1, len(b) - 1)), "deleted")
    return marks


class GitMonitor(QObject):
    updated = pyqtSignal(object)            # snapshot() result
    commandDone = pyqtSignal(str, int, str)  # label, return code, output

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._again = None
        self.updated.connect(self._finished)   # bound method: runs on the UI thread

    def refresh(self, base, editor_paths):
        if self._busy:
            self._again = (base, editor_paths)   # run once more when the current one ends
            return
        self._busy = True
        threading.Thread(target=self._work, args=(base, list(editor_paths)),
                         daemon=True).start()

    def _work(self, base, editor_paths):
        try:
            result = snapshot(base, editor_paths)
        except Exception:                         # never let a worker thread die noisily
            result = {"root": None}
        self.updated.emit(result)

    def _finished(self, _result):
        self._busy = False
        if self._again is not None:
            again, self._again = self._again, None
            self.refresh(*again)

    def command(self, label, root, args):
        threading.Thread(target=self._command, args=(label, root, args), daemon=True).start()

    def _command(self, label, root, args):
        code, out, err = run(root, *args, timeout=120, optional_locks=True)
        output = (text(out) + text(err)).strip()
        self.commandDone.emit(label, code, output)
