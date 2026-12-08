"""Language icons for the file tree: a small colored badge per file type (Py, JS, TS, {} ...).
Folders keep the system icon. Drawn with QPainter at startup, so there are no image files
to ship; add a type by adding a line to BADGES (extension) or NAMES (whole file name)."""
from PyQt6.QtCore import QFileInfo, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QFileIconProvider

# extension -> (label, background color)
BADGES = {
    ".py": ("Py", "#3776AB"), ".pyw": ("Py", "#3776AB"), ".pyi": ("Py", "#3776AB"),
    ".js": ("JS", "#F0DB4F"), ".mjs": ("JS", "#F0DB4F"), ".cjs": ("JS", "#F0DB4F"),
    ".jsx": ("Jx", "#20A6C9"), ".ts": ("TS", "#3178C6"), ".tsx": ("Tx", "#3178C6"),
    ".html": ("<>", "#E34F26"), ".htm": ("<>", "#E34F26"), ".vue": ("V", "#41B883"),
    ".css": ("#", "#1572B6"), ".scss": ("Sc", "#CD6799"), ".sass": ("Sa", "#CD6799"),
    ".less": ("Le", "#1D365D"),
    ".json": ("{}", "#CBA32C"), ".jsonc": ("{}", "#CBA32C"),
    ".md": ("Md", "#519ABA"), ".markdown": ("Md", "#519ABA"), ".rst": ("Rs", "#6D8A9F"),
    ".c": ("C", "#5C6BC0"), ".h": ("H", "#7E57C2"),
    ".cpp": ("C+", "#00599C"), ".cc": ("C+", "#00599C"), ".cxx": ("C+", "#00599C"),
    ".hpp": ("H+", "#7E57C2"), ".cs": ("C#", "#68217A"),
    ".java": ("Jv", "#E76F00"), ".kt": ("Kt", "#7F52FF"), ".kts": ("Kt", "#7F52FF"),
    ".swift": ("Sw", "#F05138"), ".go": ("Go", "#00ADD8"), ".rs": ("Rs", "#CE422B"),
    ".php": ("php", "#777BB4"), ".rb": ("Rb", "#CC342D"), ".lua": ("Lu", "#2C2D72"),
    ".dart": ("Da", "#0175C2"), ".r": ("R", "#276DC3"), ".pl": ("Pl", "#39457E"),
    ".sh": (">_", "#4EAA25"), ".bash": (">_", "#4EAA25"), ".zsh": (">_", "#4EAA25"),
    ".bat": (">_", "#5B6770"), ".cmd": (">_", "#5B6770"), ".ps1": (">_", "#2671BE"),
    ".sql": ("DB", "#E38C00"), ".csv": ("Cs", "#217346"), ".tsv": ("Ts", "#217346"),
    ".xml": ("<>", "#0060AC"), ".svg": ("Sv", "#E8A317"),
    ".yml": ("Y", "#CB171E"), ".yaml": ("Y", "#CB171E"), ".toml": ("T", "#9C4221"),
    ".ini": ("Ini", "#6D7B8A"), ".cfg": ("Cfg", "#6D7B8A"), ".conf": ("Cfg", "#6D7B8A"),
    ".log": ("Lg", "#8A949E"),            # .txt and unknown types get the plain page icon
    ".ico": ("Ic", "#9B59B6"), ".png": ("Im", "#26A69A"), ".jpg": ("Im", "#26A69A"),
    ".jpeg": ("Im", "#26A69A"), ".gif": ("Im", "#26A69A"), ".webp": ("Im", "#26A69A"),
    ".zip": ("Zp", "#B08D57"), ".7z": ("Zp", "#B08D57"), ".rar": ("Zp", "#B08D57"),
    ".pdf": ("Pd", "#D32F2F"), ".exe": ("Ex", "#607D8B"), ".dll": ("Dl", "#607D8B"),
    ".iss": ("Is", "#2F6F9F"), ".lock": ("Lk", "#8A949E"),
}
# whole file names (lower case) that decide the badge regardless of extension
NAMES = {
    "dockerfile": ("Dk", "#2496ED"), "makefile": ("Mk", "#6D8086"),
    "cmakelists.txt": ("Cm", "#064F8C"), "requirements.txt": ("Py", "#3776AB"),
    "license": ("Li", "#8A949E"), "readme": ("Md", "#519ABA"),
    ".gitignore": ("Gi", "#F05032"), ".gitattributes": ("Gi", "#F05032"),
    ".editorconfig": ("Ec", "#6D7B8A"), ".env": ("En", "#ECD53F"),
    "package.json": ("Np", "#CB3837"), "package-lock.json": ("Np", "#CB3837"),
}
GENERIC = ("", "#7B8794")        # unknown type: plain page
SIZES = (16, 24, 32, 48)         # rendered sizes; Qt picks the best one for the screen scaling


def _light(color):
    return (0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()) > 170


def badge_icon(label, color_hex):
    color = QColor(color_hex)
    icon = QIcon()
    for size in SIZES:
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        pad = size * 0.06
        rect = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)
        if label:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(rect, size * 0.2, size * 0.2)
            font = QFont("Segoe UI")
            font.setBold(True)
            font.setPixelSize(max(6, round(size * (0.50 if len(label) == 1 else
                                                    0.44 if len(label) == 2 else 0.34))))
            p.setFont(font)
            p.setPen(QColor("#1b1b1b") if _light(color) else QColor("#ffffff"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, label)
        else:                                   # plain page with a folded corner and text lines
            fold = size * 0.28
            page = QPainterPath()
            page.moveTo(rect.left() + size * 0.08, rect.top())
            page.lineTo(rect.right() - size * 0.08 - fold, rect.top())
            page.lineTo(rect.right() - size * 0.08, rect.top() + fold)
            page.lineTo(rect.right() - size * 0.08, rect.bottom())
            page.lineTo(rect.left() + size * 0.08, rect.bottom())
            page.closeSubpath()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawPath(page)
            p.setPen(QPen(QColor("#ffffff"), max(1.0, size * 0.07)))
            for i in range(3):
                y = rect.top() + size * (0.50 + 0.16 * i)
                p.drawLine(int(rect.left() + size * 0.26), int(y), int(rect.right() - size * 0.26), int(y))
        p.end()
        icon.addPixmap(pix)
    return icon


def badge_for(name):
    lower = name.lower()
    if lower in NAMES:
        return NAMES[lower]
    dot = lower.rfind(".")
    return BADGES.get(lower[dot:], GENERIC) if dot > 0 else GENERIC


class LanguageIconProvider(QFileIconProvider):
    """Files get a language badge; drives, folders and everything else keep the system icon."""

    def __init__(self):
        super().__init__()
        self._cache = {}

    def icon(self, arg):
        if isinstance(arg, QFileInfo) and not arg.isDir():
            key = badge_for(arg.fileName())
            icon = self._cache.get(key)
            if icon is None:
                icon = self._cache[key] = badge_icon(*key)
            return icon
        return super().icon(arg)
