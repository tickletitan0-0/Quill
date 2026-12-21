"""User settings stored as JSON (Preferences > Open Settings).

Location: ~/.quill/settings.json  (override with QUILL_HOME)
Unknown keys are kept, missing keys fall back to DEFAULTS, and a broken file
never stops the editor from starting.
"""
import json
import os
from pathlib import Path

DEFAULTS = {
    "theme": "Dark",
    "font_family": "Consolas",
    "font_size": 12,
    "tab_size": 4,
    "translate_tabs_to_spaces": True,
    "word_wrap": False,
    "show_whitespace": False,
    "line_numbers": True,
    "highlight_line": True,
    "auto_indent": True,
    "indent_guides": True,       # vertical lines at each indentation level
    "code_folding": True,        # fold arrows in the gutter + fold commands
    "git": True,                 # branch in status bar, tree colors, gutter marks, Git menu
    "hot_exit": True,            # closing keeps unsaved changes and restores them next start (no prompts)
    "trim_trailing_whitespace": False,   # on save (not for Markdown, where it means a line break)
    "ensure_final_newline": False,       # on save
    "auto_save": False,          # save modified files when the window loses focus
    "local_history": True,       # keep a snapshot on every save (File > Local History...)
    "auto_reload": True,         # file changed by another program and no unsaved edits here: reload silently
    "auto_close_brackets": True,  # auto-insert closing ) ] } " ' `
    "auto_close_tags": True,     # HTML / XML: typing > adds </tag>, typing </ completes the open tag
    "save_before_build": True,   # save modified files before F7 / Build With
    "restore_session": True,     # reopen last tabs + folder on start
    "auto_complete": True,       # word completion popup from the current file
    "auto_complete_threshold": 3,
    "minimap": True,            # code overview on the right edge
    "minimap_width": 110,       # pixels (40 - 300)
    "rulers": [],               # e.g. [80, 120]  (column guides)
    "large_file_lines": 100000,  # above this many lines (or the size below) folding, minimap and git marks switch off
    "large_file_size_mb": 8,
    "single_instance": True,    # opening a file hands it to the running window
}

TYPES = {
    "theme": str, "font_family": str, "font_size": int, "tab_size": int,
    "translate_tabs_to_spaces": bool, "word_wrap": bool, "show_whitespace": bool,
    "line_numbers": bool, "highlight_line": bool, "auto_indent": bool,
    "indent_guides": bool, "auto_close_brackets": bool, "save_before_build": bool,
    "rulers": list, "restore_session": bool, "auto_complete": bool,
    "auto_complete_threshold": int, "minimap": bool, "minimap_width": int,
    "single_instance": bool, "code_folding": bool, "git": bool,
    "hot_exit": bool, "trim_trailing_whitespace": bool, "ensure_final_newline": bool,
    "auto_save": bool, "auto_close_tags": bool, "auto_reload": bool, "local_history": bool,
    "large_file_lines": int, "large_file_size_mb": (int, float),
}


def config_dir():
    base = os.environ.get("QUILL_HOME") or os.environ.get("SUBLIME_LITE_HOME")
    if base:
        return Path(base)
    new, old = Path.home() / ".quill", Path.home() / ".sublime_lite"
    # keep using the old folder if it exists so existing settings/session survive the rename
    return old if old.exists() and not new.exists() else new


class Settings:
    def __init__(self):
        self.dir = config_dir()
        self.path = self.dir / "settings.json"
        self.values = dict(DEFAULTS)
        self.load()

    def load(self):
        self.values = dict(DEFAULTS)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for key, value in data.items():
            want = TYPES.get(key)
            # bool is an int subclass, so check it explicitly
            if (want is int or want == (int, float)) and isinstance(value, bool):
                continue
            if want is None or isinstance(value, want):
                self.values[key] = value
        self.values["font_size"] = min(72, max(6, self.values["font_size"]))
        self.values["tab_size"] = min(16, max(1, self.values["tab_size"]))
        self.values["large_file_lines"] = max(1000, self.values["large_file_lines"])
        self.values["large_file_size_mb"] = max(0.1, self.values["large_file_size_mb"])

    def get(self, key):
        return self.values.get(key, DEFAULTS.get(key))

    def set(self, key, value):
        """Change a value and persist it (only the keys that differ from defaults
        or that the user already had in their file are written)."""
        self.values[key] = value
        self.save()

    def save(self):
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            try:
                existing = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(existing, dict):
                    existing = {}
            except (OSError, ValueError):
                existing = {}
            for key, value in self.values.items():
                if key in existing or value != DEFAULTS.get(key):
                    existing[key] = value
            self.path.write_text(json.dumps(existing, indent=4) + "\n", encoding="utf-8")
        except OSError:
            pass

    def ensure_file(self):
        """Create a commented-by-example settings file so 'Open Settings' has something to open."""
        if not self.path.exists():
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(DEFAULTS, indent=4) + "\n", encoding="utf-8")
            except OSError:
                pass
        return self.path
