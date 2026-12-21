"""Crash reporting for a windowed (--noconsole) exe, which has no stderr.

install() routes uncaught exceptions (main thread, worker threads, and
exceptions raised inside Qt slots/events) to <config dir>/crash.log and shows
a dialog. The editor keeps running afterwards so unsaved work can be saved.
Hard crashes (segfaults) are written to the same file through faulthandler.
"""
import datetime
import faulthandler
import platform
import sys
import threading
import traceback

LOG_NAME = "crash.log"
MAX_LOG_BYTES = 1024 * 1024        # stop appending past this; rotated on startup

_log_path = None
_fault_file = None                 # kept open for faulthandler for the whole run
_dialog_open = False
_suppressed = 0
_reporter = None


def log_path():
    return _log_path


def _rotate(path):
    try:
        if path.exists() and path.stat().st_size > MAX_LOG_BYTES // 2:
            path.replace(path.with_name(path.name + ".1"))
    except OSError:
        pass


def _write_log(text):
    """Append to the log. Never raises: a broken log must not hide the crash."""
    if _log_path is None:
        return False
    try:
        if _log_path.exists() and _log_path.stat().st_size > MAX_LOG_BYTES:
            return False
        with open(_log_path, "a", encoding="utf-8", errors="replace") as f:
            f.write(text)
        return True
    except OSError:
        return False


def _header():
    now = datetime.datetime.now().isoformat(timespec="seconds")
    frozen = " (frozen exe)" if getattr(sys, "frozen", False) else ""
    return (f"=== {now}  Python {platform.python_version()}  "
            f"{platform.platform()}{frozen} ===\n")


def format_exception(exc_type, exc, tb):
    return "".join(traceback.format_exception(exc_type, exc, tb))


def _show_dialog(summary, details):
    """Runs in the GUI thread. One dialog at a time; extra errors are only logged."""
    global _dialog_open
    if _dialog_open:
        return
    _dialog_open = True
    try:
        from PyQt6.QtWidgets import QApplication, QMessageBox
        if QApplication.instance() is None:
            _native_message(summary)
            return
        box = QMessageBox(QMessageBox.Icon.Critical, "Quill - unexpected error",
                          "Quill hit an unexpected error.")
        where = f"\n\nDetails were saved to:\n{_log_path}" if _log_path else ""
        box.setInformativeText(
            "You can usually keep working. Save your files soon, in case "
            "something else is wrong." + where)
        box.setDetailedText(details)
        box.exec()
    except Exception:
        pass
    finally:
        _dialog_open = False


def _native_message(text):
    """Last resort before QApplication exists (Windows only)."""
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, f"Quill could not start:\n\n{text}\n\nLog: {_log_path}",
                "Quill", 0x10)
        except Exception:
            pass


def _report(exc_type, exc, tb, origin=""):
    global _suppressed
    details = format_exception(exc_type, exc, tb)
    label = f" [{origin}]" if origin else ""
    _write_log(f"{_header().rstrip()}{label}\n{details}\n")
    summary = f"{exc_type.__name__}: {exc}"
    if _dialog_open:
        _suppressed += 1       # e.g. an error repeating in paintEvent
        return
    try:
        from PyQt6.QtWidgets import QApplication
        have_app = QApplication.instance() is not None
    except Exception:
        have_app = False
    if not have_app:
        _native_message(summary)
        return
    if _reporter is not None:
        _reporter.show.emit(summary, details)   # queued to the GUI thread if needed
    else:
        _show_dialog(summary, details)


def _excepthook(exc_type, exc, tb):
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    try:
        _report(exc_type, exc, tb)
    except Exception:
        pass                    # the hook itself must never raise


def _thread_hook(args):
    if args.exc_type is SystemExit:
        return
    try:
        _report(args.exc_type, args.exc_value, args.exc_traceback,
                origin=f"thread {getattr(args.thread, 'name', '?')}")
    except Exception:
        pass


def _unraisable_hook(unraisable):
    try:
        _report(type(unraisable.exc_value), unraisable.exc_value,
                unraisable.exc_traceback, origin=f"unraisable in {unraisable.object!r}")
    except Exception:
        pass


def install(config_dir):
    """Call first thing in __main__, before the QApplication is created."""
    global _log_path, _fault_file
    try:
        config_dir.mkdir(parents=True, exist_ok=True)
        _log_path = config_dir / LOG_NAME
        _rotate(_log_path)
    except OSError:
        _log_path = None

    sys.excepthook = _excepthook
    threading.excepthook = _thread_hook
    sys.unraisablehook = _unraisable_hook

    # Segfaults and other hard crashes: faulthandler needs a real file because
    # sys.stderr is None in a windowed exe.
    if _log_path is not None:
        try:
            _fault_file = open(_log_path, "a", encoding="utf-8", errors="replace")
            faulthandler.enable(file=_fault_file)
        except (OSError, RuntimeError, ValueError):
            _fault_file = None


def attach_gui():
    """Call once the QApplication exists so errors from worker threads reach the
    GUI thread safely (a signal emitted off-thread is queued, not run inline)."""
    global _reporter
    from PyQt6.QtCore import QObject, pyqtSignal

    class Reporter(QObject):
        show = pyqtSignal(str, str)

    _reporter = Reporter()
    _reporter.show.connect(_show_dialog)
