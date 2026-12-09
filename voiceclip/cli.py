
import os
import subprocess
import sys

from . import VERSION_LABEL
from .config import SOCKET_PATH
from .ipc import send_command

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def _spawn_gui(start_recording: bool = False) -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = PROJECT_ROOT + (":" + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    cmd = [sys.executable, "-m", "voiceclip"]
    if start_recording:
        cmd.append("--start-recording")
    subprocess.Popen(
        cmd,
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

def _selftest() -> int:
    import array
    import time
    import wave
    from pathlib import Path

    from . import catalog, config
    from .config import DEFAULTS
    from .engine import SpeechEngine

    model_id = DEFAULTS["model_id"]
    model_dir = catalog.model_dir(model_id)
    if model_dir is None:

        installed = catalog.installed_models()
        if not installed:
            print("FAIL: no model installed")
            return 1
        model_id = installed[0].id
        model_dir = catalog.model_dir(model_id)
    wav = model_dir / "test_wavs" / "0.wav"
    if not wav.is_file():
        print("FAIL: test wav missing")
        return 1
    expected = (model_dir / "test_wavs" / "trans.txt").read_text(encoding="utf-8")
    expected_line = next(
        (ln.split(" ", 1)[1] for ln in expected.splitlines() if ln.startswith("0.wav")), ""
    )
    t0 = time.time()
    engine = SpeechEngine(model_dir, num_threads=config.load().get("num_threads", 8))
    load_t = time.time() - t0
    with wave.open(str(wav)) as w:
        raw = w.readframes(w.getnframes())
    samples = array.array("h")
    samples.frombytes(raw)
    stream = engine.create_stream()
    recog = engine.recognizer
    t0 = time.time()
    for i in range(0, len(samples), 1600):
        chunk = samples[i : i + 1600]
        engine.feed(stream, chunk)
        engine.decode_ready(stream, recog)
    engine.decode_ready(stream, recog)
    text = engine.result(stream, recog)
    proc_t = time.time() - t0
    audio_s = len(samples) / 16000
    print(f"model      : {model_id} ({model_dir})")
    print(f"model load : {load_t:.2f}s")
    print(f"processing : {proc_t:.2f}s for {audio_s:.1f}s audio")
    print(f"transcript : {text}")
    print(f"expected   : {expected_line}")
    if not text.strip():
        print("FAIL: empty transcript")
        return 1

    got = set(text.upper().split())
    exp = set(expected_line.upper().split())
    overlap = len(got & exp) / max(len(exp), 1)
    print(f"word match : {overlap * 100:.0f}%")
    if overlap < 0.6:
        print("FAIL: transcript too far from reference")
        return 1
    print("PASS")
    return 0

def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    if argv and argv[0] == "--version":
        print(f"voiceclip {VERSION_LABEL}")
        return 0

    if argv and argv[0] == "selftest":
        return _selftest()

    if argv and argv[0] in ("toggle", "show", "status", "quit", "models", "settings", "about"):
        reply = send_command(argv[0])
        if reply is not None:
            if argv[0] == "status":
                print(reply)
            return 0 if reply.startswith("ok") else 1

        if argv[0] == "quit":
            print("not running")
            return 1
        if argv[0] == "status":
            print("not running")
            return 1
        _spawn_gui(start_recording=(argv[0] == "toggle"))
        return 0

    start_recording = "--start-recording" in argv
    reply = send_command("show")
    if reply is not None and not start_recording:
        return 0
    if reply is not None and start_recording:
        send_command("toggle")
        return 0
    _spawn_gui(start_recording=start_recording)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
