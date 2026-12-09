
import ctypes
import os
import selectors
import shutil
import subprocess
import sys
import threading

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2


def _hidden_exe(sub: str, default: str) -> str:
    exe = os.path.realpath(sys.executable)
    cand = os.path.join(os.path.dirname(exe), sub, "voiceclip")
    if os.path.isfile(cand) and os.access(cand, os.X_OK):
        return cand
    found = shutil.which(default)
    if found is None:
        raise FileNotFoundError(default)
    return found


class MicCapture:

    def __init__(self, on_chunk, latency_ms: int = 50):
        self.on_chunk = on_chunk
        self.latency_ms = latency_ms
        self._proc: subprocess.Popen | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.error: str | None = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self.error = None
        exe = _hidden_exe("audio", "pw-cat")
        cmd = [
            exe,
            "--record",
            "--format", "s16",
            "--rate", str(SAMPLE_RATE),
            "--channels", str(CHANNELS),
            "--latency", f"{self.latency_ms}ms",
            "-",
        ]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
        except FileNotFoundError:
            self.error = "microphone capture unavailable (PipeWire required)"
            raise RuntimeError(self.error)
        threading.Thread(target=self._drain_stderr, daemon=True).start()
        self._thread = threading.Thread(target=self._read_loop, daemon=True)
        self._thread.start()

    def _drain_stderr(self) -> None:
        proc = self._proc
        if proc is None or proc.stderr is None:
            return
        try:
            for _line in proc.stderr:
                pass
        except Exception:
            pass

    def _read_loop(self) -> None:
        proc = self._proc
        sel = selectors.DefaultSelector()
        sel.register(proc.stdout, selectors.EVENT_READ)
        total = 0
        try:
            while not self._stop.is_set():
                events = sel.select(timeout=0.1)
                if not events:
                    if proc.poll() is not None:
                        break
                    continue
                data = os.read(proc.stdout.fileno(), 8192)
                if not data:
                    break
                if len(data) % SAMPLE_WIDTH:
                    data = data[: len(data) - (len(data) % SAMPLE_WIDTH)]
                if data:
                    total += len(data)
                    try:
                        self.on_chunk(data)
                    except Exception:
                        pass
        finally:

            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            try:
                rest = proc.stdout.read()
                if rest and len(rest) % SAMPLE_WIDTH == 0:
                    try:
                        self.on_chunk(rest)
                    except Exception:
                        pass
            except Exception:
                pass

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
        self._proc = None
