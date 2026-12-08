"""Windows Explorer integration without an installer (per-user, HKCU, no admin needed).

    Quill.exe --register-shell      adds "Open with Quill" to the right-click menu of files,
                                    folders and folder backgrounds, and lists Quill under
                                    "Open with" for common text / code file types
    Quill.exe --unregister-shell    removes all of it again

Also in the command palette on Windows. The installer (installer.iss) writes the same keys.
Windows itself decides the *default* program for a file type: use "Open with > Choose another
app > Always" once, Quill will be in the list.
"""
import os
import sys
from pathlib import Path

PROGID = "Quill.File"
MENU_TEXT = "Open with Quill"
EXTENSIONS = [
    ".txt", ".md", ".markdown", ".log", ".py", ".pyw", ".js", ".mjs", ".ts", ".jsx", ".tsx",
    ".json", ".html", ".htm", ".css", ".scss", ".xml", ".svg", ".yml", ".yaml", ".toml",
    ".ini", ".cfg", ".conf", ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".go", ".rs",
    ".php", ".rb", ".sh", ".bat", ".cmd", ".ps1", ".sql", ".csv", ".lua", ".kt", ".swift",
]


def launch_command():
    """(program, icon path) that starts Quill: the exe when frozen, else pythonw + main.py."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"', sys.executable
    exe = sys.executable
    pythonw = os.path.join(os.path.dirname(exe), "pythonw.exe")   # no console window
    if os.path.exists(pythonw):
        exe = pythonw
    script = str(Path(__file__).resolve().parents[4] / "main.py")
    icon = os.path.join(os.path.dirname(script), "quill.ico")
    return f'"{exe}" "{script}"', icon


def registry_entries(command, icon):
    """-> [(key path under HKCU\\Software\\Classes, value name, data)]; '' name = (Default)."""
    entries = []
    for root, arg in (("*", "%1"), ("Directory", "%1"), ("Directory\\Background", "%V")):
        key = f"{root}\\shell\\Quill"
        entries += [(key, "", MENU_TEXT), (key, "Icon", icon),
                    (f"{key}\\command", "", f'{command} "{arg}"')]
    entries += [(PROGID, "", "Quill document"),
                (f"{PROGID}\\DefaultIcon", "", icon),
                (f"{PROGID}\\shell\\open\\command", "", f'{command} "%1"')]
    for ext in EXTENSIONS:
        entries.append((f"{ext}\\OpenWithProgids", PROGID, ""))
    return entries


def _delete_tree(winreg, root, path):
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_ALL_ACCESS) as key:
            while True:
                try:
                    child = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(winreg, root, f"{path}\\{child}")
        winreg.DeleteKey(root, path)
    except OSError:
        pass


def register(winreg=None):
    if winreg is None:
        import winreg
    command, icon = launch_command()
    base = "Software\\Classes\\"
    for path, name, data in registry_entries(command, icon):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, base + path, 0,
                                winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, data)
    _notify()


def unregister(winreg=None):
    if winreg is None:
        import winreg
    base = "Software\\Classes\\"
    for path in ("*\\shell\\Quill", "Directory\\shell\\Quill",
                 "Directory\\Background\\shell\\Quill", PROGID):
        _delete_tree(winreg, winreg.HKEY_CURRENT_USER, base + path)
    for ext in EXTENSIONS:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, f"{base}{ext}\\OpenWithProgids", 0,
                                winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, PROGID)
        except OSError:
            pass
    _notify()


def _notify():
    """Tell Explorer the associations changed so the menu shows up without a restart."""
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)   # SHCNE_ASSOCCHANGED
    except Exception:
        pass
