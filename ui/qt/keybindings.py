"""Custom keyboard shortcuts, no code editing needed.

Preferences > Open Key Bindings (JSON) opens <config dir>/keybindings.json. Saving it applies
the changes immediately. The file maps a command name (exactly as shown in the menus and the
command palette, "..." optional) to a shortcut:

    {
        "Duplicate Line": "Ctrl+Alt+D",          // one shortcut
        "Go to Line": ["Ctrl+G", "Ctrl+Alt+G"],   // several shortcuts for one command
        "Fold All": "Ctrl+K, Ctrl+0",             // key chords: comma between the steps
        "Toggle Bookmark": null                   // null / "" / [] removes the shortcut
    }

(Plain JSON has no comments; the lines above are only an illustration.)
Commands you don't list keep their default. Names starting with "_" are ignored, so they can
be used for notes. Mistakes (unknown command, unreadable shortcut, two commands on the same key)
are reported and never stop the editor from starting.
<config dir>/keybindings.default.json lists every command with its built-in shortcut; it is
rewritten each time you open it, so edit keybindings.json instead.
"""
import json
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeySequence

from quill_core.infrastructure.settings import config_dir

FILE_NAME = "keybindings.json"
DEFAULT_FILE_NAME = "keybindings.default.json"

STARTER = {
    "_help": ("Map a command name to a shortcut, e.g. \"Duplicate Line\": \"Ctrl+Alt+D\". "
              "Use null to remove a shortcut, a list for several. Command names and the "
              "built-in shortcuts are listed in keybindings.default.json "
              "(Preferences > Open Default Key Bindings)."),
}


def display_title(text):
    """Menu text -> the name used in the file ("&Open..." -> "Open")."""
    return text.replace("&", "").strip().rstrip(".").strip()


def norm_title(text):
    return display_title(text).lower()


def parse_shortcuts(value):
    """JSON value -> (list of portable shortcut strings, error or None)."""
    if value is None or value == "" or value == []:
        return [], None
    items = value if isinstance(value, list) else [value]
    out = []
    for item in items:
        if not isinstance(item, str):
            return [], f"{item!r} is not a shortcut (use text like \"Ctrl+Shift+K\")"
        text = item.strip()
        if not text:
            continue
        seq = QKeySequence(text, QKeySequence.SequenceFormat.PortableText)
        if seq.count() == 0 or any(seq[i].key() in (Qt.Key.Key_unknown, Qt.Key.Key_Shift,
                                                     Qt.Key.Key_Control, Qt.Key.Key_Alt,
                                                     Qt.Key.Key_Meta)
                                    for i in range(seq.count())):
            return [], f"can't read the shortcut \"{item}\""
        out.append(seq.toString(QKeySequence.SequenceFormat.PortableText))
    return out, None


def find_conflicts(bindings):
    """bindings: {title: [shortcut strings]} -> list of problem texts for shortcuts that two
    commands share, or where one is the first half of another's chord (Ctrl+K vs Ctrl+K, Ctrl+0).
    Qt fires neither command in those cases."""
    entries = []
    for title, shortcuts in bindings.items():
        for text in shortcuts:
            entries.append((title, text, QKeySequence(text, QKeySequence.SequenceFormat.PortableText)))
    problems, seen = [], set()
    for i, (t1, s1, q1) in enumerate(entries):
        for t2, s2, q2 in entries[i + 1:]:
            if t1 == t2:
                continue
            exact = q1.matches(q2) == QKeySequence.SequenceMatch.ExactMatch
            partial = (q1.matches(q2) == QKeySequence.SequenceMatch.PartialMatch
                       or q2.matches(q1) == QKeySequence.SequenceMatch.PartialMatch)
            if not (exact or partial):
                continue
            key = (t1, t2, s1, s2)
            if key in seen:
                continue
            seen.add(key)
            if exact:
                problems.append(f"\"{t1}\" and \"{t2}\" both use {s1}, so neither will work")
            else:
                problems.append(f"{s1} (\"{t1}\") clashes with the longer chord {s2} (\"{t2}\")")
    return problems


class KeyBindings:
    def __init__(self):
        self.dir = config_dir()
        self.path = self.dir / FILE_NAME
        self.default_path = self.dir / DEFAULT_FILE_NAME

    def load(self):
        """-> ({normalized title: (name as written, [shortcuts])}, [problems])"""
        if not self.path.exists():
            return {}, []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except OSError:
            return {}, []
        except ValueError as exc:
            return {}, [f"{FILE_NAME} isn't valid JSON ({exc}); using the default shortcuts"]
        if not isinstance(data, dict):
            return {}, [f"{FILE_NAME} must be a JSON object like {{\"Save\": \"Ctrl+S\"}}"]
        overrides, problems = {}, []
        for name, value in data.items():
            if name.startswith("_"):
                continue
            shortcuts, error = parse_shortcuts(value)
            if error:
                problems.append(f"\"{name}\": {error}")
                continue
            overrides[norm_title(name)] = (name, shortcuts)
        return overrides, problems

    def ensure_file(self):
        if not self.path.exists():
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(STARTER, indent=4) + "\n", encoding="utf-8")
            except OSError:
                pass
        return self.path

    def write_defaults(self, defaults):
        """defaults: {title: [shortcut strings]} -> reference file listing every command."""
        data = {"_note": "Reference only - rewritten every time it is opened. Put your changes "
                         "in keybindings.json."}
        for title, shortcuts in defaults.items():
            data[title] = shortcuts[0] if len(shortcuts) == 1 else (shortcuts or "")
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self.default_path.write_text(json.dumps(data, indent=4) + "\n", encoding="utf-8")
        except OSError:
            pass
        return self.default_path
