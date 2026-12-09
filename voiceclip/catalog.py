
import json
import threading
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .config import BUNDLED_MODELS_DIR, USER_MODELS_DIR

MIRROR = "https://hf-mirror.com"

@dataclass
class ModelInfo:
    id: str
    name: str
    language: str
    size: str
    repo: str
    bundled: bool = False
    # Short performance note shown in the Model Manager (speed vs. accuracy).
    notes: str = ""
    # Which backend the engine should use: "" = auto-detect (streaming transducer),
    # "whisper" = offline whisper, "nemo_transducer" = offline NeMo (parakeet).
    engine: str = ""

CATALOG = [
    ModelInfo(
        id="en-kroko-2025",
        name="English (Best, 2025)",
        language="English",
        size="~71 MB",
        repo="csukuangfj/sherpa-onnx-streaming-zipformer-en-kroko-2025-08-06",
        bundled=True,
        notes="Streaming - live partial text as you speak. Best all-round English model.",
        engine="",
    ),
    ModelInfo(
        id="parakeet-v3",
        name="Parakeet v3 (Multilingual)",
        language=(
            "English + German + French + Spanish + Italian + Portuguese + Dutch + "
            "Polish + Russian + Ukrainian + Greek + Czech + Danish + Swedish + "
            "Norwegian + Finnish + Estonian + Latvian + Lithuanian + Hungarian + "
            "Romanian + Slovak + Croatian + Bulgarian + Maltese"
        ),
        size="~640 MB",
        repo="csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8",
        bundled=False,
        notes=(
            "NVIDIA NeMo, 25 languages. Highest multilingual accuracy; "
            "text appears when you release the hotkey (offline model)."
        ),
        engine="nemo_transducer",
    ),
    ModelInfo(
        id="whisper-tiny",
        name="Whisper Tiny (Multilingual)",
        language="Multilingual (99 languages)",
        size="~100 MB",
        repo="csukuangfj/sherpa-onnx-whisper-tiny",
        bundled=False,
        notes="Fastest download and decode; basic accuracy. Good for quick drafts.",
        engine="whisper",
    ),
    ModelInfo(
        id="whisper-base",
        name="Whisper Base (Multilingual)",
        language="Multilingual (99 languages)",
        size="~150 MB",
        repo="csukuangfj/sherpa-onnx-whisper-base",
        bundled=False,
        notes="Quick on any CPU; better accuracy than Tiny.",
        engine="whisper",
    ),
    ModelInfo(
        id="whisper-small",
        name="Whisper Small (Multilingual)",
        language="Multilingual (99 languages)",
        size="~360 MB",
        repo="csukuangfj/sherpa-onnx-whisper-small",
        bundled=False,
        notes="Balanced speed and accuracy; solid multilingual support.",
        engine="whisper",
    ),
    ModelInfo(
        id="whisper-medium",
        name="Whisper Medium (Multilingual)",
        language="Multilingual (99 languages)",
        size="~900 MB",
        repo="csukuangfj/sherpa-onnx-whisper-medium",
        bundled=False,
        notes="High accuracy; noticeably slower on CPU.",
        engine="whisper",
    ),
    ModelInfo(
        id="whisper-large-v3",
        name="Whisper Large v3 (Multilingual)",
        language="Multilingual (99 languages)",
        size="~1.7 GB",
        repo="csukuangfj/sherpa-onnx-whisper-large-v3",
        bundled=False,
        notes="Highest accuracy of all; slow on CPU - best on a powerful machine.",
        engine="whisper",
    ),
]

# Models that used to ship in the catalog but were removed. The config migrates
# any of these ids back to the bundled default instead of failing to load.
REMOVED_MODEL_IDS = {
    "en-tiny-20m",
    "en-accurate-80m",
    "multi-8lang-2025",
    "zh-tiny-14m",
    "zh-multi-accurate",
    "zh-en-bilingual",
    "es-kroko",
    "fr-kroko",
    "de-kroko",
    "ru-small-int8",
}

_catalog_by_id = {m.id: m for m in CATALOG}

def get(model_id: str) -> ModelInfo | None:
    return _catalog_by_id.get(model_id) or _custom_by_id().get(model_id)

def _custom_by_id() -> dict:
    out = {}
    if USER_MODELS_DIR.is_dir():
        for d in sorted(USER_MODELS_DIR.iterdir()):
            if not d.is_dir() or not _dir_has_tokens(d):
                continue
            if d.name in _catalog_by_id:
                continue
            meta = {}
            try:
                meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
            size_mb = sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) // (1024 * 1024)
            out[d.name] = ModelInfo(
                id=d.name,
                name=meta.get("name") or d.name.replace("-", " ").replace("_", " ").title(),
                language=meta.get("language") or "Custom",
                size=f"{size_mb} MB",
                repo=meta.get("repo") or "",
                bundled=False,
            )
    return out

def all_models() -> list[ModelInfo]:
    extras = [m for k, m in _custom_by_id().items()]
    return list(CATALOG) + extras

def _dir_has_tokens(d: Path) -> bool:
    """tokens.txt for transducer repos, <name>-tokens.txt for whisper repos."""
    try:
        return any(
            f.is_file() and (f.name == "tokens.txt" or f.name.endswith("-tokens.txt"))
            for f in d.iterdir()
        )
    except OSError:
        return False


def model_dir(model_id: str) -> Path | None:
    user_dir = USER_MODELS_DIR / model_id
    if _dir_has_tokens(user_dir):
        return user_dir
    bundled = BUNDLED_MODELS_DIR / model_id
    if _dir_has_tokens(bundled):
        return bundled
    return None

def is_installed(model_id: str) -> bool:
    return model_dir(model_id) is not None

def installed_models() -> list[ModelInfo]:
    return [m for m in all_models() if is_installed(m.id)]

def _api_json(url: str) -> dict:
    import time as _time

    last_exc = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "voiceclip/0.0.1"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_exc = exc
            _time.sleep(1.5 * (attempt + 1))
    raise last_exc

def list_repo_files(repo: str) -> list[str]:
    data = _api_json(f"{MIRROR}/api/models/{repo}")
    names = [s["rfilename"] for s in data.get("siblings", [])]
    onnx = [n for n in names if n.endswith(".onnx")]
    int8 = [n for n in onnx if n.endswith(".int8.onnx")]
    chosen = int8 if int8 else onnx
    chosen = [n for n in chosen if not n.startswith("test")]
    # Whisper repos ship a prefixed token file (e.g. ``small-tokens.txt``),
    # transducer repos ship plain ``tokens.txt``; accept both plus bpe.model.
    extras = [
        n
        for n in names
        if (lambda b: b == "tokens.txt" or b == "bpe.model" or b.endswith("-tokens.txt"))(
            n.rsplit("/", 1)[-1]
        )
    ]
    return chosen + extras

def _fetch_url_to(url: str, target: Path, progress_cb=None, label: str = "") -> None:
    import time as _time

    last_exc = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "voiceclip/0.0.1"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                declared = resp.headers.get("Content-Length")
                declared = int(declared) if declared else None
                received = 0
                with open(target, "wb") as fh:
                    while True:
                        chunk = resp.read(1 << 16)
                        if not chunk:
                            break
                        fh.write(chunk)
                        received += len(chunk)
                        if progress_cb:
                            progress_cb(label or target.name, received, declared)
            if declared is not None and target.stat().st_size < declared:
                raise RuntimeError("incomplete download")
            return
        except Exception as exc:
            last_exc = exc
            _time.sleep(1.5 * (attempt + 1))
    raise last_exc

def _write_meta(dest: Path, info: ModelInfo | None, repo: str, engine: str) -> None:
    """Persist install metadata so the loader picks the right backend later."""
    meta = {
        "name": (info.name if info else repo.split("/")[-1]),
        "repo": repo,
        "language": (info.language if info else "Custom"),
        "engine": engine,
    }
    if engine == "whisper":
        # "" means automatic language detection for multilingual whisper models;
        # English-only (.en) variants get a fixed "en".
        repo_tail = repo.split("/")[-1].lower()
        meta["whisper_language"] = "en" if repo_tail.endswith(".en") else ""
    (dest / "meta.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )


def _validate_install(dest: Path, timeout: int = 600) -> None:
    """Load the model once in a subprocess.

    sherpa-onnx aborts the *process* (not a Python exception) on a bad model
    config, so validating in-process would take the whole app down. A subprocess
    keeps that failure contained and reportable.
    """
    import subprocess
    import sys

    lib = str(Path(__file__).resolve().parent.parent)
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from voiceclip.engine import SpeechEngine;"
        "SpeechEngine(sys.argv[2], num_threads=2)"
    )
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code, lib, str(dest)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError("model validation timed out")
    if proc.returncode != 0:
        lines = [ln for ln in (proc.stderr or "").splitlines() if ln.strip()]
        detail = lines[-1] if lines else f"exit code {proc.returncode}"
        raise RuntimeError(f"the engine rejected this model: {detail}")


def download_model(
    model_id: str,
    progress_cb=None,
    done_cb=None,
) -> None:
    info = get(model_id)

    def work():
        try:
            if info is None:
                raise RuntimeError(f"Unknown model: {model_id}")
            dest = USER_MODELS_DIR / model_id
            dest.mkdir(parents=True, exist_ok=True)
            files = list_repo_files(info.repo)
            if not files:
                raise RuntimeError("No downloadable files found")
            total_bytes = 0
            for rel in files:
                url = f"{MIRROR}/{info.repo}/resolve/main/{rel}"
                target = dest / Path(rel).name
                _fetch_url_to(url, target, progress_cb, label=Path(rel).name)
                total_bytes += target.stat().st_size
            if not _dir_has_tokens(dest):
                raise RuntimeError("Download finished but the token file is missing")
            _write_meta(dest, info, info.repo, info.engine)
            _validate_install(dest)
            if progress_cb:
                progress_cb("done", total_bytes, total_bytes)
            if done_cb:
                done_cb(True, f"Installed {info.name}")
        except Exception as exc:
            if done_cb:
                done_cb(False, str(exc))

    threading.Thread(target=work, daemon=True).start()

def remove_model(model_id: str) -> tuple[bool, str]:
    info = get(model_id)
    if info is None:
        return False, "Unknown model"
    if info.bundled:
        return False, "Bundled models cannot be removed"
    target = USER_MODELS_DIR / model_id
    if not target.is_dir():
        return False, "Not installed"
    import shutil

    shutil.rmtree(target, ignore_errors=True)
    return True, f"Removed {info.name}"

def parse_hf_url(url: str) -> str | None:
    import re

    url = (url or "").strip().rstrip("/")
    if not url:
        return None
    m = re.match(
        r"^(?:https?://)?(?:huggingface\.co|hf-mirror\.com)/([^/\s]+)/([^/\s?#]+)",
        url,
    )
    if m:
        return f"{m.group(1)}/{m.group(2)}"
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", url):
        return url
    return None

def _slug(repo: str) -> str:
    import re

    last = repo.split("/")[-1].lower()
    slug = re.sub(r"[^a-z0-9._-]+", "-", last).strip("-") or "model"
    dest = USER_MODELS_DIR / slug
    n = 2
    while dest.exists():
        dest = USER_MODELS_DIR / f"{slug}-{n}"
        n += 1
    return dest.name

def fetch_custom(url: str, progress_cb=None, done_cb=None) -> None:

    def fail(msg: str):
        if done_cb:
            done_cb(False, msg)

    def work():
        import shutil

        repo = parse_hf_url(url)
        if not repo:
            fail("That is not a valid Hugging Face link (expected huggingface.co/org/repo)")
            return
        try:
            files = list_repo_files(repo)
        except Exception as exc:
            fail(f"Could not read repository '{repo}': {exc}")
            return
        onnx = [f for f in files if f.endswith(".onnx")]

        def has(stem):
            return any(Path(f).name.startswith(stem) for f in onnx)

        has_tokens = any(
            Path(f).name == "tokens.txt" or Path(f).name.endswith("-tokens.txt")
            for f in files
        )
        is_transducer = has("encoder") and has("decoder") and has("joiner")
        is_whisper = has("encoder") and has("decoder") and not has("joiner")
        if not ((is_transducer or is_whisper) and has_tokens):
            fail(
                "Not compatible: the engine needs a sherpa-onnx transducer model "
                "(encoder + decoder + joiner .onnx and tokens.txt) or a whisper "
                "model (encoder + decoder .onnx and *-tokens.txt)"
            )
            return

        existing = next((m for m in CATALOG if m.repo == repo), None)
        model_id = existing.id if existing is not None else _slug(repo)
        dest = USER_MODELS_DIR / model_id
        if dest.exists():
            import shutil as _sh

            _sh.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        try:
            for rel in files:

                name = Path(rel).name
                if name.startswith("test") or not (
                    name.endswith(".onnx")
                    or name in ("tokens.txt", "bpe.model")
                    or name.endswith("-tokens.txt")
                ):
                    continue
                if (not name.endswith(".int8.onnx")) and any(
                    f.endswith(".int8.onnx") and Path(f).name.startswith(Path(rel).name[:-5])
                    for f in onnx
                ):

                    if name.endswith(".onnx") and not name.endswith(".int8.onnx"):
                        continue
                url_dl = f"{MIRROR}/{repo}/resolve/main/{rel}"
                _fetch_url_to(url_dl, dest / name, progress_cb, label=name)
            if not _dir_has_tokens(dest):
                raise RuntimeError("download finished but the token file is missing")
        except Exception as exc:
            shutil.rmtree(dest, ignore_errors=True)
            fail(f"Download failed: {exc}")
            return

        engine_kind = (existing.engine if existing else "") or (
            "whisper" if is_whisper else ""
        )
        _write_meta(dest, existing, repo, engine_kind)
        try:
            _validate_install(dest)
        except Exception as exc:
            shutil.rmtree(dest, ignore_errors=True)
            fail(f"Downloaded, but {exc}")
            return

        if progress_cb:
            progress_cb("done", 1, 1)
        if done_cb:
            done_cb(True, f"Installed and verified: {repo}")

    threading.Thread(target=work, daemon=True).start()
