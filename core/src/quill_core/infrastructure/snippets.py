"""Snippets: type a trigger and press Tab.

Body syntax:  $1 $2 ... tab stops,  ${1:default} stop with placeholder text,
$0 final caret position,  \\t = one indent level,  \\n = new line.
User snippets live in <config dir>/snippets.json:
    {"python": {"pr": "print($1)$0"}, "all": {"todo": "TODO: $0"}}
"""
import json
import re

from quill_core.infrastructure.settings import config_dir

BUILTIN = {
    "python": {
        "def": "def ${1:name}(${2:args}):\n\t${3:pass}",
        "class": "class ${1:Name}:\n\tdef __init__(self${2:, args}):\n\t\t${3:pass}",
        "if": "if ${1:condition}:\n\t${2:pass}",
        "ife": "if ${1:condition}:\n\t${2:pass}\nelse:\n\t${3:pass}",
        "for": "for ${1:item} in ${2:items}:\n\t${3:pass}",
        "while": "while ${1:condition}:\n\t${2:pass}",
        "try": "try:\n\t${1:pass}\nexcept ${2:Exception} as e:\n\t${3:raise}",
        "with": "with ${1:open(path)} as ${2:f}:\n\t${3:pass}",
        "main": "if __name__ == \"__main__\":\n\t${1:main()}",
        "imp": "import ${1:module}",
        "from": "from ${1:module} import ${2:name}",
    },
    "javascript": {
        "fn": "function ${1:name}(${2:args}) {\n\t$0\n}",
        "afn": "const ${1:name} = (${2:args}) => {\n\t$0\n};",
        "log": "console.log($1);$0",
        "if": "if (${1:condition}) {\n\t$0\n}",
        "for": "for (let ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n\t$0\n}",
        "forof": "for (const ${1:item} of ${2:items}) {\n\t$0\n}",
        "cls": "class ${1:Name} {\n\tconstructor(${2:args}) {\n\t\t$0\n\t}\n}",
        "try": "try {\n\t$1\n} catch (${2:e}) {\n\t$0\n}",
    },
    "html": {
        "html5": ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n\t<meta charset=\"UTF-8\">\n"
                  "\t<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
                  "\t<title>${1:Document}</title>\n</head>\n<body>\n\t$0\n</body>\n</html>"),
        "div": "<div class=\"${1}\">\n\t$0\n</div>",
        "a": "<a href=\"${1:#}\">${2:link}</a>$0",
        "script": "<script>\n\t$0\n</script>",
        "link": "<link rel=\"stylesheet\" href=\"${1:style.css}\">$0",
        "ul": "<ul>\n\t<li>$1</li>\n\t$0\n</ul>",
    },
    "css": {
        "flex": "display: flex;\nalign-items: ${1:center};\njustify-content: ${2:center};$0",
        "grid": "display: grid;\ngrid-template-columns: ${1:repeat(3, 1fr)};\ngap: ${2:1rem};$0",
        "media": "@media (max-width: ${1:768px}) {\n\t$0\n}",
    },
    "cpp": {
        "main": "int main(int argc, char **argv) {\n\t$0\n\treturn 0;\n}",
        "for": "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n\t$0\n}",
        "if": "if (${1:condition}) {\n\t$0\n}",
        "inc": "#include <${1:iostream}>$0",
    },
    "java": {
        "main": "public static void main(String[] args) {\n\t$0\n}",
        "sout": "System.out.println($1);$0",
        "for": "for (int ${1:i} = 0; ${1:i} < ${2:n}; ${1:i}++) {\n\t$0\n}",
        "if": "if (${1:condition}) {\n\t$0\n}",
    },
    "bash": {
        "if": "if [ ${1:condition} ]; then\n\t$0\nfi",
        "for": "for ${1:i} in ${2:list}; do\n\t$0\ndone",
        "shebang": "#!/usr/bin/env bash\nset -euo pipefail\n$0",
    },
    "sql": {
        "sel": "SELECT ${1:*}\nFROM ${2:table}\nWHERE ${3:condition};$0",
        "ins": "INSERT INTO ${1:table} (${2:cols})\nVALUES (${3:values});$0",
    },
}

PLACEHOLDER = re.compile(r"\$\{(\d+):([^}]*)\}|\$(\d+)")


class SnippetStore:
    def __init__(self):
        self.path = config_dir() / "snippets.json"
        self.user = {}
        self.load()

    def load(self):
        self.user = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            for lang, table in data.items():
                if isinstance(table, dict):
                    self.user[lang] = {k: v for k, v in table.items()
                                       if isinstance(k, str) and isinstance(v, str)}

    def for_language(self, lang):
        """Merged {trigger: body} for a language key (user snippets win)."""
        merged = {}
        for source in (BUILTIN, self.user):
            merged.update(source.get("all", {}))
            if lang:
                merged.update(source.get(lang, {}))
        return merged

    def ensure_file(self):
        if not self.path.exists():
            example = {"python": {"pr": "print($1)$0"}, "all": {"todo": "TODO: $0"}}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(example, indent=4) + "\n", encoding="utf-8")
            except OSError:
                pass
        return self.path


STORE = SnippetStore()


def parse(body):
    """Return (text, stops) where stops = [(start_char, end_char)] in visit order."""
    text, found, last = [], {}, 0
    pos = 0
    for m in PLACEHOLDER.finditer(body):
        text.append(body[last:m.start()])
        pos += m.start() - last
        number = int(m.group(1) if m.group(1) is not None else m.group(3))
        default = m.group(2) or ""
        text.append(default)
        found.setdefault(number, (pos, pos + len(default)))   # first occurrence wins
        pos += len(default)
        last = m.end()
    text.append(body[last:])
    out = "".join(text)
    ordered = [found[n] for n in sorted(k for k in found if k != 0)]
    ordered.append(found.get(0, (len(out), len(out))))
    return out, ordered
