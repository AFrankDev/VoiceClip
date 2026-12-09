
import re
import threading

from .config import DATA_DIR

PUNCT_DIR = DATA_DIR / "punctuation"
MODEL_FILE = PUNCT_DIR / "model.onnx"

MODEL_REPO = (
    "csukuangfj/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12"
)
MODEL_URL = f"https://hf-mirror.com/{MODEL_REPO}/resolve/main/model.onnx"

_lock = threading.Lock()
_obj = None
_loading = False
_enabled = True
_cjk = re.compile(r"[぀-鿿가-힯豈-﫿]")

def configure(enabled: bool) -> None:
    global _enabled
    _enabled = bool(enabled)

def enabled() -> bool:
    return _enabled

def is_installed() -> bool:
    try:
        return MODEL_FILE.is_file() and MODEL_FILE.stat().st_size > 100_000_000
    except OSError:
        return False

def is_ready() -> bool:
    return _obj is not None

def model_path():
    return str(MODEL_FILE)

def warmup() -> None:
    global _loading
    if not (_enabled and is_installed()):
        return
    with _lock:
        if _obj is not None or _loading:
            return
        _loading = True

    def work():
        global _obj, _loading
        try:
            import sherpa_onnx as _pe

            cfg = _pe.OfflinePunctuationConfig(
                model=_pe.OfflinePunctuationModelConfig(
                    ct_transformer=str(MODEL_FILE), num_threads=4
                )
            )
            obj = _pe.OfflinePunctuation(cfg)
            with _lock:
                _obj = obj
        except Exception:
            pass
        finally:
            with _lock:
                _loading = False

    threading.Thread(target=work, daemon=True).start()

def install(progress_cb=None, done_cb=None) -> None:
    if is_installed():
        warmup()
        if done_cb:
            done_cb(True, "Punctuation model already installed")
        return

    def work():
        import os

        from .catalog import _fetch_url_to

        try:
            PUNCT_DIR.mkdir(parents=True, exist_ok=True)
            tmp = MODEL_FILE.with_suffix(".part")
            _fetch_url_to(MODEL_URL, tmp, progress_cb, label="punctuation-model.onnx")
            if tmp.stat().st_size < 100_000_000:
                raise RuntimeError("download incomplete")
            os.replace(tmp, MODEL_FILE)
            if progress_cb:
                progress_cb("done", 1, 1)
            if done_cb:
                done_cb(True, "Punctuation model installed")
            warmup()
        except Exception as exc:
            try:
                MODEL_FILE.with_suffix(".part").unlink(missing_ok=True)
            except OSError:
                pass
            if done_cb:
                done_cb(False, str(exc))

    threading.Thread(target=work, daemon=True).start()

def ensure_ready(progress_cb=None, done_cb=None) -> None:
    if is_installed():
        warmup()
        if done_cb:
            done_cb(True, "Punctuation ready")
    else:
        install(progress_cb=progress_cb, done_cb=done_cb)

def _to_ascii(text: str) -> str:
    if _cjk.search(text):
        return text
    table = str.maketrans(
        {
            "，": ",",
            "。": ".",
            "？": "?",
            "！": "!",
            "：": ":",
            "；": ";",
            "（": "(",
            "）": ")",
            "“": '"',
            "”": '"',
            "‘": "'",
            "’": "'",
            "、": ",",
        }
    )
    return text.translate(table)

def punctuate(text: str) -> str:
    if not text or not text.strip() or not _enabled:
        return text
    if any(c in text for c in ".,!?;:"):
        return text
    obj = _obj
    if obj is None:
        return text
    try:
        out = obj.add_punctuation(text)
    except Exception:
        return text
    out = _to_ascii(out)

    out = re.sub(r"([.!?])([a-z])", r"\1 \2", out)
    out = re.sub(r"([,;:])([A-Za-z])", r"\1 \2", out)
    out = re.sub(r"([.!?]) ([a-z])", lambda m: m.group(1) + " " + m.group(2).upper(), out)
    out = re.sub(r"([,;:]) ([a-z])", lambda m: m.group(1) + " " + m.group(2), out)
    return re.sub(r"  +", " ", out).strip()
