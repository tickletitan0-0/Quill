"""Tag helpers for auto-closing HTML / XML tags (pure functions, no Qt).

* tag_just_opened(fragment): the element name to close when ">" is typed right
  after `fragment` (text from the last "<" up to the caret), or None.
* unclosed_tag(text): the innermost element still open at the end of `text`,
  used by the "</" completion.

HTML void elements (br, img, input ...) are never closed. In XML every element
is closed, and a trailing "/" (`<item/>`) always means self-closing.
"""
import re

VOID = frozenset((
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link",
    "meta", "param", "source", "track", "wbr",
))

_NAME = r"[A-Za-z_][\w:.\-]*"
_ATTRS = r"(?:\"[^\"]*\"|'[^']*'|[^<>\"'])*"

_FRAGMENT = re.compile(rf"<({_NAME})({_ATTRS})", re.S)
_TAG = re.compile(
    rf"<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>|<![^>]*>|<(/?)({_NAME})({_ATTRS})>",
    re.S)


def tag_just_opened(fragment, html):
    m = _FRAGMENT.fullmatch(fragment)
    if not m:
        return None
    name, rest = m.groups()
    if rest.rstrip().endswith("/"):
        return None                       # <br/ : self-closing
    if html and name.lower() in VOID:
        return None
    return name


def unclosed_tag(text, html):
    stack = []                            # (comparison key, name as written)
    for m in _TAG.finditer(text):
        closing, name, rest = m.groups()
        if name is None:
            continue                      # comment, CDATA, <?xml ?>, <!DOCTYPE>
        key = name.lower() if html else name
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == key:    # also closes anything left open inside it
                    del stack[i:]
                    break
        elif not rest.rstrip().endswith("/") and not (html and key in VOID):
            stack.append((key, name))
    return stack[-1][1] if stack else None
