
import os
import socket
import threading

from .config import RUNTIME_DIR, SOCKET_PATH

BUFFER = 4096

def cleanup_socket() -> None:
    try:
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()
    except OSError:
        pass

class IpcServer:
    def __init__(self, handler):
        self.handler = handler
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        cleanup_socket()
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        self._sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self._sock.bind(str(SOCKET_PATH))
        try:
            os.chmod(SOCKET_PATH, 0o600)
        except OSError:
            pass
        self._sock.listen(4)
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while True:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                break
            try:
                data = conn.recv(BUFFER)
                cmd = data.decode("utf-8", "replace").strip()
                reply = self.handler(cmd) if cmd else "error empty"
                conn.sendall(reply.encode("utf-8"))
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self) -> None:
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        cleanup_socket()

def send_command(cmd: str, timeout: float = 1.5) -> str | None:
    if not SOCKET_PATH.exists():
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(SOCKET_PATH))
            s.sendall(cmd.encode("utf-8"))
            data = s.recv(BUFFER)
            return data.decode("utf-8", "replace")
    except (OSError, ConnectionError):
        return None
