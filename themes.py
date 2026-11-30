"""Built-in color themes. Users can add more as JSON files in <config dir>/themes/.

A theme is a flat dict. Any key missing from a user theme falls back to "Dark".
"syntax" colors by category: comment, doc_keyword, todo, string, escape, number, keyword, type, builtin,
class, function, decorator, preprocessor, operator, variable, property, tag, attribute, regex, error,
heading, bold, italic, link.
"""
import json
from pathlib import Path

DARK = {
    "name": "Dark",
    "bg": "#1e1e1e", "fg": "#d4d4d4",
    "caret": "#ffffff", "caret_line": "#2a2a2a",
    "selection": "#2f6fb0", "selection_fg": "#ffffff",
    "margin_bg": "#252526", "margin_fg": "#858585",
    "chrome_bg": "#252526", "chrome_fg": "#d4d4d4", "chrome_alt": "#333333",
    "highlight": "#094771",
    "brace_bg": "#3a3d41", "brace_fg": "#ffd700",
    "bad_brace_bg": "#5a1d1d", "bad_brace_fg": "#ff6b6b",
    "whitespace": "#4a4a4a",
    "syntax": {
        "comment": "#6a9955", "doc_keyword": "#7ab36a", "todo": "#ffcc66",
        "string": "#ce9178", "escape": "#d7ba7d", "number": "#b5cea8",
        "keyword": "#c586c0", "type": "#4ec9b0", "builtin": "#569cd6",
        "class": "#4ec9b0", "function": "#dcdcaa", "decorator": "#d7ba7d",
        "preprocessor": "#e06c9f", "operator": "#8ec8d8", "variable": "#9cdcfe",
        "property": "#9cdcfe", "tag": "#569cd6", "attribute": "#92c5f8",
        "regex": "#d16969", "error": "#f44747", "heading": "#4fc1ff",
        "bold": "#ffb86c", "italic": "#c586c0", "link": "#3794ff",
    },
}

MONOKAI = {
    "name": "Monokai",
    "bg": "#272822", "fg": "#f8f8f2",
    "caret": "#f8f8f0", "caret_line": "#3e3d32",
    "selection": "#6a6850", "selection_fg": "#f8f8f2",
    "margin_bg": "#272822", "margin_fg": "#90908a",
    "chrome_bg": "#1e1f1c", "chrome_fg": "#f8f8f2", "chrome_alt": "#3e3d32",
    "highlight": "#49483e",
    "brace_bg": "#49483e", "brace_fg": "#e6db74",
    "bad_brace_bg": "#5a1d1d", "bad_brace_fg": "#f92672",
    "whitespace": "#49483e",
    "syntax": {
        "comment": "#75715e", "doc_keyword": "#a09a7a", "todo": "#fd971f",
        "string": "#e6db74", "escape": "#ae81ff", "number": "#ae81ff",
        "keyword": "#f92672", "type": "#66d9ef", "builtin": "#66d9ef",
        "class": "#a6e22e", "function": "#a6e22e", "decorator": "#fd971f",
        "preprocessor": "#f06cae", "operator": "#ff7fa8", "variable": "#fd971f",
        "property": "#66d9ef", "tag": "#f92672", "attribute": "#a6e22e",
        "regex": "#fd971f", "error": "#ff5555", "heading": "#a6e22e",
        "bold": "#fd971f", "italic": "#66d9ef", "link": "#66d9ef",
    },
}

SOLARIZED_DARK = {
    "name": "Solarized Dark",
    "bg": "#002b36", "fg": "#93a1a1",
    "caret": "#d33682", "caret_line": "#073642",
    "selection": "#2a7388", "selection_fg": "#eee8d5",
    "margin_bg": "#002b36", "margin_fg": "#586e75",
    "chrome_bg": "#00212b", "chrome_fg": "#93a1a1", "chrome_alt": "#073642",
    "highlight": "#0b4f60",
    "brace_bg": "#073642", "brace_fg": "#b58900",
    "bad_brace_bg": "#5a1d1d", "bad_brace_fg": "#dc322f",
    "whitespace": "#0f4552",
    "syntax": {
        "comment": "#586e75", "doc_keyword": "#657b83", "todo": "#cb4b16",
        "string": "#2aa198", "escape": "#cb4b16", "number": "#d33682",
        "keyword": "#859900", "type": "#b58900", "builtin": "#268bd2",
        "class": "#b58900", "function": "#268bd2", "decorator": "#cb4b16",
        "preprocessor": "#cb4b16", "operator": "#6c71c4", "variable": "#cb4b16",
        "property": "#268bd2", "tag": "#268bd2", "attribute": "#b58900",
        "regex": "#dc322f", "error": "#dc322f", "heading": "#268bd2",
        "bold": "#cb4b16", "italic": "#2aa198", "link": "#6c71c4",
    },
}

DRACULA = {
    "name": "Dracula",
    "bg": "#282a36", "fg": "#f8f8f2",
    "caret": "#f8f8f0", "caret_line": "#323443",
    "selection": "#5f66a0", "selection_fg": "#f8f8f2",
    "margin_bg": "#282a36", "margin_fg": "#6272a4",
    "chrome_bg": "#21222c", "chrome_fg": "#f8f8f2", "chrome_alt": "#343746",
    "highlight": "#44475a",
    "brace_bg": "#44475a", "brace_fg": "#f1fa8c",
    "bad_brace_bg": "#5a1d1d", "bad_brace_fg": "#ff5555",
    "whitespace": "#3b3d4d",
    "syntax": {
        "comment": "#6272a4", "doc_keyword": "#8a98c9", "todo": "#ffb86c",
        "string": "#f1fa8c", "escape": "#ff79c6", "number": "#bd93f9",
        "keyword": "#ff79c6", "type": "#8be9fd", "builtin": "#8be9fd",
        "class": "#8be9fd", "function": "#50fa7b", "decorator": "#50fa7b",
        "preprocessor": "#ffb86c", "operator": "#ff9cd6", "variable": "#ffb86c",
        "property": "#8be9fd", "tag": "#ff79c6", "attribute": "#50fa7b",
        "regex": "#ffb86c", "error": "#ff5555", "heading": "#bd93f9",
        "bold": "#ffb86c", "italic": "#f1fa8c", "link": "#8be9fd",
    },
}

# Old syntax keys -> current categories (see highlight.py for the full list of categories)
LEGACY_KEYS = {"class name": "class", "method": "function", "character": "string",
               "heredoc": "string", "regular": "regex"}

BUILTIN = {t["name"]: t for t in (DARK, MONOKAI, SOLARIZED_DARK, DRACULA)}


def _merge(theme):
    """Fill gaps in a (user) theme from the Dark theme."""
    merged = dict(DARK)
    merged.update({k: v for k, v in theme.items() if k != "syntax"})
    user = dict(theme.get("syntax", {}))
    for old, new in LEGACY_KEYS.items():          # older theme files used the previous key names
        if old in user and new not in user:
            user[new] = user[old]
    merged["syntax"] = {**DARK["syntax"], **user}
    return merged


def load_all(config_dir):
    """Return {name: theme} including any *.json files in <config_dir>/themes."""
    themes = dict(BUILTIN)
    folder = Path(config_dir) / "themes"
    if folder.is_dir():
        for file in sorted(folder.glob("*.json")):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
                data.setdefault("name", file.stem)
                themes[data["name"]] = _merge(data)
            except (OSError, ValueError, AttributeError):
                continue   # ignore broken theme files
    return themes
