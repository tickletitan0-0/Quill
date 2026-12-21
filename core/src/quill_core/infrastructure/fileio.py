"""Reading and writing files without changing them behind the user's back.

* Encoding is detected (BOM, then UTF-8, then Windows-1252, then Latin-1) and
  remembered so a file is saved back in the encoding it was opened with.
* Line endings are never translated: bytes are decoded and encoded as-is and
  the dominant EOL style is reported so the editor can keep using it.
* Binary and very large files are refused with a readable message.
* Saves go to a temp file in the same folder and are moved over the original
  with os.replace, so a crash or a full disk cannot leave a truncated file.
"""
import codecs
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 50 * 1024 * 1024      # refuse anything bigger than this
BINARY_SNIFF = 8192               # look for NUL bytes in this many leading bytes

ENCODING_LABELS = {
    "utf-8": "UTF-8",
    "utf-8-sig": "UTF-8 with BOM",
    "utf-16": "UTF-16",
    "cp1252": "Windows-1252",
    "latin-1": "Latin-1",
}


class FileIOError(Exception):
    """An error whose message is fit to show to the user as-is."""


@dataclass
class FileInfo:
    text: str
    encoding: str = "utf-8"
    eol: str = "LF"           # "LF", "CRLF" or "CR": the dominant style
    mixed_eol: bool = False   # more than one style found in the file
    stamp: tuple = None       # file_stamp() taken just before reading


def file_stamp(path):
    """(mtime_ns, size) of a file, or None if it does not exist. Used to notice
    that something else changed the file after we read or saved it."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def detect_eol(text):
    """Return (dominant EOL name, whether several styles occur)."""
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    cr = text.count("\r") - crlf
    counts = {"LF": lf, "CRLF": crlf, "CR": cr}
    used = [name for name, n in counts.items() if n]
    if not used:
        return "LF" if os.linesep == "\n" else "CRLF", False
    return max(counts, key=counts.get), len(used) > 1


def decode_bytes(data):
    """Return (text, encoding). Never raises: Latin-1 accepts every byte."""
    if data.startswith(codecs.BOM_UTF8):
        return data.decode("utf-8-sig"), "utf-8-sig"
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        try:
            return data.decode("utf-16"), "utf-16"
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8", "cp1252"):
        try:
            return data.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1"), "latin-1"


def read_file(path, encoding=None):
    """Read and decode a file. `encoding` forces a codec ("Reopen with Encoding")
    instead of detecting one; a file that does not fit it raises FileIOError."""
    path = Path(path)
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)   # taken before reading, so a
        size = st.st_size                      # change mid-read is still noticed
        if size > MAX_BYTES:
            raise FileIOError(
                f"{path.name} is {size / 1048576:.0f} MB, which is over the "
                f"{MAX_BYTES // 1048576} MB limit for opening in this editor.")
        data = path.read_bytes()
    except OSError as e:
        raise FileIOError(str(e)) from e
    has_utf16_bom = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    if not has_utf16_bom and encoding != "utf-16" and b"\x00" in data[:BINARY_SNIFF]:
        raise FileIOError(f"{path.name} looks like a binary file, so it was not opened.")
    if encoding is None:
        text, encoding = decode_bytes(data)
    else:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError as e:
            label = ENCODING_LABELS.get(encoding, encoding)
            raise FileIOError(f"{path.name} cannot be decoded as {label} ({e.reason}).") from e
    eol, mixed = detect_eol(text)
    return FileInfo(text, encoding, eol, mixed, stamp)


def encode_text(text, encoding):
    """Encode without touching line endings. Raises UnicodeEncodeError."""
    if encoding == "utf-16":
        # explicit BOM + little endian, the same bytes Notepad writes
        return codecs.BOM_UTF16_LE + text.encode("utf-16-le")
    return text.encode(encoding)


def write_atomic(path, data):
    """Write bytes to path via a temp file in the same directory."""
    path = Path(path)
    real = Path(os.path.realpath(path))        # keep symlinks intact
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=real.parent, prefix=f".{real.name}.", suffix=".tmp")
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if real.exists():
            try:
                shutil.copymode(real, tmp)
            except OSError:
                pass
        os.replace(tmp, real)
        tmp = None
    except PermissionError:
        # Cannot create files in this folder, but the file itself may be
        # writable. Fall back to an in-place write rather than refusing to save.
        if tmp is not None:
            _silent_unlink(tmp)
            tmp = None
        if real.exists() and os.access(real, os.W_OK):
            with open(real, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        else:
            raise
    finally:
        if tmp is not None:
            _silent_unlink(tmp)


def _silent_unlink(p):
    try:
        os.unlink(p)
    except OSError:
        pass


def write_file(path, text, encoding="utf-8"):
    """Encode text and save it atomically. Returns the new file_stamp().
    Raises UnicodeEncodeError or OSError."""
    write_atomic(path, encode_text(text, encoding))
    return file_stamp(path)
