"""One editor window per user: a second launch hands its arguments to the first.

The first instance listens on a QLocalServer (a named pipe on Windows, a unix
socket elsewhere). A later launch connects, sends the paths it was given as
JSON, waits for an acknowledgement, and exits. If anything goes wrong (no
server, no acknowledgement) the caller just starts a normal window, so a stuck
instance can never make the editor impossible to open.
"""
import getpass
import hashlib
import json
import sys

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

MAX_MESSAGE = 1024 * 1024
ACK = b"ok\n"


def server_name(config_dir):
    try:
        user = getpass.getuser()
    except Exception:
        user = "user"
    tag = hashlib.sha1(str(config_dir).encode("utf-8", "replace")).hexdigest()[:10]
    return f"quill-{user}-{tag}"


def send_to_running(name, paths, timeout_ms=2000):
    """Give paths to an already running instance. True if it acknowledged."""
    sock = QLocalSocket()
    sock.connectToServer(name)
    if not sock.waitForConnected(timeout_ms):
        return False
    if sys.platform.startswith("win"):
        try:    # let the running window take the foreground when we exit
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        except Exception:
            pass
    sock.write(json.dumps({"paths": paths}).encode("utf-8") + b"\n")
    sock.flush()
    ok = False
    if sock.waitForBytesWritten(timeout_ms):
        # the server replies once it has accepted the paths
        while sock.bytesAvailable() < len(ACK):
            if not sock.waitForReadyRead(timeout_ms):
                break
        ok = bytes(sock.readAll()).startswith(ACK)
    sock.disconnectFromServer()
    return ok


class InstanceServer(QObject):
    """Listens for later launches; emits pathsReceived(list[str])."""
    pathsReceived = pyqtSignal(list)

    def __init__(self, name, parent=None):
        super().__init__(parent)
        self.name = name
        self.server = QLocalServer(self)
        self.server.newConnection.connect(self._accept)

    def listen(self):
        QLocalServer.removeServer(self.name)    # clear a stale socket file (unix)
        return self.server.listen(self.name)

    def close(self):
        self.server.close()

    def _accept(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock._buf = bytearray()
            sock.readyRead.connect(lambda s=sock: self._read(s))
            sock.disconnected.connect(sock.deleteLater)

    def _read(self, sock):
        sock._buf += bytes(sock.readAll())
        if len(sock._buf) > MAX_MESSAGE:
            sock.abort()
            return
        if b"\n" not in sock._buf:
            return
        line = bytes(sock._buf).split(b"\n", 1)[0]
        sock._buf = bytearray()
        paths = []
        try:
            data = json.loads(line.decode("utf-8"))
            if isinstance(data, dict) and isinstance(data.get("paths"), list):
                paths = [p for p in data["paths"] if isinstance(p, str)]
        except (ValueError, UnicodeDecodeError):
            pass
        self.pathsReceived.emit(paths)      # data only: the window decides what to open
        sock.write(ACK)
        sock.flush()
        sock.disconnectFromServer()
