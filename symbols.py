"""Ctrl+R "Go to Symbol": find functions, classes and headings with a few regexes.

No parsing and no language server: each language gets a short list of line patterns.
Nesting (for the indented list) comes from how far each symbol is indented.
"""
import re
from collections import namedtuple
from pathlib import Path

Symbol = namedtuple("Symbol", "line depth kind name")   # line is 0-based

MAX_LINES = 200_000
NOT_METHODS = {"if", "for", "while", "switch", "catch", "function", "return", "else", "do",
               "try", "with", "await", "new", "typeof", "sizeof", "delete", "throw", "case",
               "using", "lock", "foreach", "elif", "match", "when", "super", "this"}

# each pattern: (kind label, compiled regex, group holding the name)
PY = [("class", re.compile(r"^\s*class\s+(\w+)"), 1),
      ("def", re.compile(r"^\s*(?:async\s+)?def\s+(\w+)"), 1)]

JS = [("class", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)"), 1),
      ("function", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)"), 1),
      ("const", re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=\s*"
                           r"(?:async\s*)?(?:function\b|\([^)]*\)\s*(?::[^=]+)?=>|\w+\s*=>)"), 1),
      ("interface", re.compile(r"^\s*(?:export\s+)?(?:declare\s+)?interface\s+(\w+)"), 1),
      ("type", re.compile(r"^\s*(?:export\s+)?(?:declare\s+)?type\s+(\w+)\s*(?:<[^=]*>)?\s*="), 1),
      ("enum", re.compile(r"^\s*(?:export\s+)?(?:declare\s+)?(?:const\s+)?enum\s+(\w+)"), 1),
      ("method", re.compile(r"^\s+(?:(?:public|private|protected|static|readonly|override|async)\s+)*"
                            r"(?:(?:get|set)\s+)?\*?(\w+)\s*(?:<[^>]*>)?\s*\([^)]*\)\s*(?::\s*[^{;]+)?\{\s*$"), 1)]

C_TYPES = re.compile(r"^\s*(?:(?:public|private|protected|internal|static|abstract|final|sealed|partial|"
                     r"export|open|data|inline|template\s*<[^>]*>)\s+)*"
                     r"(class|struct|interface|enum|namespace|record|trait|union)\s+(\w+)")
C_FUNC = re.compile(r"^(?!\s*(?:%s)\b)[ \t]*(?:[\w:<>,\[\]\*&~]+[ \t]+)+[\*&]*([\w:~]+)[ \t]*\([^;]*?\)?"
                    r"[ \t]*(?:const|noexcept|override|final|throws\s+[\w., ]+)*[ \t]*\{?[ \t]*$"
                    % "|".join(sorted(NOT_METHODS)))
C = [("type", C_TYPES, 2), ("function", C_FUNC, 1)]

GO = [("func", re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)"), 1),
      ("type", re.compile(r"^type\s+(\w+)"), 1)]
RUST = [("fn", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:const\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+(\w+)"), 1),
        ("type", re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(struct|enum|trait|mod|impl|union)(?:\s+|(?=<))(?:<[^>]*>\s*)?([\w:]+)"), 2)]
RUBY = [("class", re.compile(r"^\s*(?:class|module)\s+([\w:]+)"), 1),
        ("def", re.compile(r"^\s*def\s+([\w.?!=]+)"), 1)]
PHP = [("class", re.compile(r"^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait|enum)\s+(\w+)"), 1),
       ("function", re.compile(r"^\s*(?:(?:public|private|protected|static|abstract|final)\s+)*function\s+&?(\w+)"), 1)]
SHELL = [("function", re.compile(r"^\s*(?:function\s+(\w[\w-]*)|(\w[\w-]*)\s*\(\)\s*\{?)"), 0)]
LUA = [("function", re.compile(r"^\s*(?:local\s+)?function\s+([\w.:]+)"), 1)]
SQL = [("create", re.compile(r"^\s*create\s+(?:or\s+replace\s+)?(?:table|view|function|procedure|index|trigger)\s+"
                             r"(?:if\s+not\s+exists\s+)?([\w.\"`\[\]]+)", re.I), 1)]
CSS = [("rule", re.compile(r"^([.#@\w][^{};]*?)\s*\{\s*$"), 1)]
GENERIC = [("class", re.compile(r"^\s*(?:class|struct|interface|module|trait)\s+(\w+)"), 1),
           ("function", re.compile(r"^\s*(?:def|function|func|fn|sub|proc|fun)\s+(\w+)"), 1)]

BY_SUFFIX = {
    ".py": PY, ".pyw": PY,
    ".js": JS, ".jsx": JS, ".ts": JS, ".tsx": JS, ".mjs": JS, ".cjs": JS,
    ".c": C, ".h": C, ".cpp": C, ".cc": C, ".cxx": C, ".hpp": C, ".hh": C,
    ".java": C, ".cs": C, ".kt": C, ".kts": C, ".scala": C, ".swift": C, ".dart": C,
    ".go": GO, ".rs": RUST, ".rb": RUBY, ".php": PHP,
    ".sh": SHELL, ".bash": SHELL, ".zsh": SHELL,
    ".lua": LUA, ".sql": SQL, ".css": CSS, ".scss": CSS, ".less": CSS,
}
MARKDOWN = {".md", ".markdown"}
MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def find_symbols(text, suffix=""):
    suffix = (suffix or "").lower()
    lines = text.splitlines()[:MAX_LINES]
    if suffix in MARKDOWN:
        return _markdown(lines)
    patterns = BY_SUFFIX.get(suffix, GENERIC)
    in_docstring = None
    found = []
    for number, line in enumerate(lines):
        if suffix in (".py", ".pyw"):       # ignore "def x" written inside docstrings
            if in_docstring:
                if in_docstring in line:
                    in_docstring = None
                continue
            for quote in ('"""', "'''"):
                if line.count(quote) % 2 == 1:
                    in_docstring = quote
                    break
            if in_docstring:
                # a line that merely opens a docstring cannot also define a symbol
                continue
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "//", "*", "/*", "--")):
            continue
        for kind, regex, group in patterns:
            match = regex.match(line)
            if not match:
                continue
            name = match.group(group) if group else next((g for g in match.groups() if g), None)
            if not name or name in NOT_METHODS:
                continue
            if regex.groups >= 2 and group == 2:
                kind = match.group(1)         # "struct Foo": the keyword is the kind
            indent = len(line) - len(line.lstrip())
            found.append((number, indent, kind, name))
            break
    return _with_depth(found)


def _with_depth(found):
    """Turn indentation into nesting levels (a symbol is nested in the nearest less-indented one)."""
    result, stack = [], []
    for number, indent, kind, name in found:
        while stack and stack[-1] >= indent:
            stack.pop()
        result.append(Symbol(number, len(stack), kind, name))
        stack.append(indent)
    return result


def _markdown(lines):
    result, fenced, base = [], False, None
    for number, line in enumerate(lines):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
            continue
        match = None if fenced else MD_HEADING.match(line)
        if match:
            level = len(match.group(1))
            base = level if base is None else min(base, level)
            result.append((number, level, match.group(2)))
    return [Symbol(n, max(0, level - (base or 1)), f"h{level}", title) for n, level, title in result]


def suffix_of(path):
    return Path(path).suffix if path else ""
