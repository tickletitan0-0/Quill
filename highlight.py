"""Syntax highlighting: maps every lexer style to a semantic category, then to a theme color.

Before, only styles whose name contained a handful of words got a color; operators, identifiers,
builtins, types, escapes, CSS properties, JSON keys ... all fell back to the plain text color.
Now every style is classified (comment, string, number, keyword, type, builtin, function, class,
operator, property, tag, attribute, variable, escape, regex, ...) and each theme has a color for each.
"""
from PyQt6.QtGui import QColor, QFont
from PyQt6.Qsci import (
    QsciLexerPython, QsciLexerJavaScript, QsciLexerCPP, QsciLexerJava,
    QsciLexerYAML, QsciLexerJSON, QsciLexerCSS, QsciLexerSQL,
)

# (substring of the style's description, category) - first match wins, so order matters.
RULES = [
    ("unclosed", "error"), ("error", "error"), ("parsing", "error"),
    ("javadoc keyword", "doc_keyword"),
    ("task marker", "todo"),
    ("comment", "comment"), ("strike", "comment"), ("block quote", "comment"),
    ("regular expression", "regex"),
    ("escape", "escape"), ("entity", "escape"),
    ("highlighted identifier", "builtin"),
    ("secondary keyword", "type"), ("global class", "type"), ("user defined", "type"),
    ("string", "string"), ("verbatim", "string"), ("here document", "string"),
    ("backtick", "string"), ("cdata", "string"), ("unquoted html value", "string"),
    ("code", "string"), ("character", "string"), ("user-defined literal", "string"),
    ("number", "number"),
    ("pre-processor", "preprocessor"), ("preprocessor", "preprocessor"),
    ("document delimiter", "preprocessor"), ("@-rule", "preprocessor"), ("media rule", "preprocessor"),
    ("class name", "class"), ("class selector", "class"), ("id selector", "class"),
    ("decorator", "decorator"),
    ("function", "function"), ("method", "function"),
    ("pseudo", "type"),
    ("keyword", "keyword"), ("important", "keyword"),
    ("operator", "operator"), ("special", "operator"), ("horizontal rule", "operator"),
    ("start of", "tag"), ("end of a tag", "tag"), ("script tag", "tag"), ("tag", "tag"),
    ("attribute", "attribute"), ("property", "property"),
    ("scalar", "variable"), ("parameter expansion", "variable"), ("variable", "variable"),
    ("reference", "variable"),
    ("header", "heading"), ("level", "heading"),
    ("strong", "bold"), ("emphasis", "italic"),
    ("link", "link"), ("iri", "link"),
    ("symbol", "operator"), ("text block", "operator"),
    ("list item", "keyword"), ("value", "number"),
]

# Styles where the generic rules are wrong for one lexer: {lexer class: {style id: category}}
OVERRIDES = {
    QsciLexerPython: {14: "builtin"},                # set 2 words: builtins, self, True/False/None
    QsciLexerJavaScript: {16: "builtin", 19: "type"},
    QsciLexerCPP: {16: "type", 19: "type"},
    QsciLexerJava: {16: "type", 19: "type"},
    QsciLexerYAML: {2: "property", 3: "keyword"},     # YAML keys are "identifiers"
    QsciLexerJSON: {4: "property", 11: "keyword", 12: "keyword"},
    QsciLexerCSS: {8: "string", 23: "variable"},
    QsciLexerSQL: {23: "property"},
}

# Extra keyword sets so more words get their own color.
PY_BUILTINS = (
    "self cls True False None print len range int str float bool list dict set tuple type "
    "isinstance issubclass super open enumerate zip map filter sorted reversed sum min max abs "
    "any all input iter next id hash repr format getattr setattr hasattr callable object "
    "Exception ValueError TypeError KeyError IndexError RuntimeError OSError StopIteration "
    "__name__ __init__ __file__ NotImplemented Ellipsis bytes bytearray frozenset"
)
JS_BUILTINS = (
    "console window document Math JSON Object Array String Number Boolean Promise Date Map Set "
    "WeakMap WeakSet RegExp Error Symbol undefined null true false NaN Infinity this super "
    "require module exports process globalThis setTimeout setInterval fetch parseInt parseFloat"
)
C_TYPES = (
    "int char float double void long short unsigned signed bool size_t ssize_t wchar_t "
    "int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t FILE string vector map set "
    "unordered_map unordered_set list deque array pair tuple unique_ptr shared_ptr auto nullptr NULL "
    "true false std"
)
JAVA_TYPES = (
    "boolean byte char double float int long short void String Integer Long Double Boolean Object "
    "List ArrayList Map HashMap Set HashSet Optional Exception RuntimeException System Math "
    "null true false"
)
EXTRA_SETS = {
    QsciLexerPython: (2, PY_BUILTINS),
    QsciLexerJavaScript: (2, JS_BUILTINS),
    QsciLexerCPP: (2, C_TYPES),
    QsciLexerJava: (2, JAVA_TYPES),
}

# Categories that get a font variation
ITALIC = {"comment", "doc_keyword", "italic"}
BOLD = {"heading", "bold"}


def classify(lexer_class, style, description):
    """Return the category name for one lexer style (or None = plain text)."""
    d = description.lower()
    if not d:
        return None
    over = OVERRIDES.get(lexer_class, {})
    if style in over:
        return over[style]
    d = d.replace("inactive ", "")        # greyed-out #if 0 blocks: treat like the normal style
    if d in ("default", "html default", "identifier", "sgml default", "other text in a tag") \
            or d.endswith(" default") or d.endswith(" identifier"):
        return None
    for needle, category in RULES:
        if needle in d:
            return category
    return None


_SUBCLASSES = {}


def make_lexer(lexer_class, parent):
    """Create the lexer; for languages in EXTRA_SETS use a subclass that supplies a second word list
    (builtins / types) and removes those words from the normal keyword list."""
    extra = EXTRA_SETS.get(lexer_class)
    if not extra:
        return lexer_class(parent)
    cls = _SUBCLASSES.get(lexer_class)
    if cls is None:
        index, words = extra
        wanted = set(words.split())

        def keywords(self, set_no, _super=lexer_class.keywords):
            if set_no == index:
                return words
            base = _super(self, set_no)
            if set_no == 1 and base:
                return " ".join(w for w in base.split() if w not in wanted)
            return base

        cls = type(lexer_class.__name__ + "Themed", (lexer_class,), {"keywords": keywords})
        _SUBCLASSES[lexer_class] = cls
    return cls(parent)


def apply_colors(lexer, lexer_class, theme, font):
    """Color every style of `lexer` from `theme["syntax"]`."""
    t = theme
    syn = t["syntax"]
    fg = QColor(t["fg"])

    lexer.setDefaultFont(font)
    lexer.setDefaultPaper(QColor(t["bg"]))
    lexer.setDefaultColor(fg)
    lexer.setFont(font)
    lexer.setPaper(QColor(t["bg"]))
    lexer.setColor(fg)

    italic = QFont(font)
    italic.setItalic(True)
    bold = QFont(font)
    bold.setBold(True)

    for style in range(128):
        description = lexer.description(style)
        if not description:
            continue
        category = classify(lexer_class, style, description)
        if category is None:
            continue
        color = syn.get(category) or syn.get("keyword")
        lexer.setColor(QColor(color), style)
        if category in ITALIC:
            lexer.setFont(italic, style)
        elif category in BOLD:
            lexer.setFont(bold, style)
