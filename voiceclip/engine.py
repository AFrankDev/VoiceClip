import array
import json
import threading

import sherpa_onnx as _eng

SAMPLE_RATE = 16000

class ModelLoadError(RuntimeError):
    pass

def _pick(files: list[str], stem: str) -> str | None:
    hits = [f for f in files if stem in f and f.endswith(".onnx")]
    int8 = [f for f in hits if f.endswith(".int8.onnx")]
    if int8:
        return int8[0]
    return hits[0] if hits else None

def _find_tokens(files: list[str]) -> str | None:
    # Transducer models ship ``tokens.txt``; sherpa Whisper models ship ``*-tokens.txt``
    # (e.g. ``tiny-tokens.txt``). Match the exact one first, then any *-tokens.txt.
    if "tokens.txt" in files:
        return "tokens.txt"
    cand = [f for f in files if f.endswith("-tokens.txt")]
    return cand[0] if cand else None

def _read_meta(d) -> dict:
    try:
        return json.loads((Path(d) / "meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}

from pathlib import Path  # noqa: E402


class _BaseEngine:
    """Common interface + static helpers shared by every engine.

    ``feed``/``decode_ready``/``result``/``level`` are stateless helpers operating on an
    explicit ``(stream, recognizer)`` pair so the controller can drive either backend with
    one code path. ``accept_waveform`` exists on both the online (transducer) and offline
    (whisper) stream types, so per-chunk feeding works for both; whisper simply does not
    emit partials until :meth:`finalize`.
    """

    is_offline = False
    # Offline engines may cap the audio one decode accepts (whisper: 30 s).
    max_seconds: float | None = None
    # Minimum tokens per active-speech second for a decode to count as
    # COMPLETE. The TDT/whisper decoders sometimes return text that stops
    # early (truncated) instead of empty; full parakeet decodes run 6.1-6.5
    # tokens/s of speech while truncated ones run ~3/s, and a decode missing
    # ~1/3 of its content still runs ~4/s (measured 2026-12-09) - 5.0 catches
    # all of those with margin. whisper ~4/s full (its own value below).
    min_token_rate = 5.0

    def __init__(self, model_dir, num_threads: int = 2, language: str = ""):
        self.model_dir = model_dir
        self.num_threads = num_threads
        self.language = language or ""   # pinned whisper code ("" = auto-detect)
        self._ctor_language = ""         # language the recognizer was BUILT with
        self.last_detected_lang = ""     # lang whisper reported on the last decode
        self._lock = threading.Lock()
        self.recognizer = None
        self.load()

    def set_language(self, code: str) -> None:
        """Live-update the pinned language ("" = auto-detect). Whisper honours it
        on every NEW stream; transducers ignore it (their output is script-
        validated in the controller instead - sherpa's nemo has no language switch)."""
        self.language = code or ""

    def _pin_stream(self, stream) -> None:
        """Apply per-stream options right after create_stream(), before decode.

        Overridden by whisper to push the pinned language onto each fresh stream
        (proven to work without a recognizer reload). Base = no-op so transducers
        and any future backend stay unaffected."""

    def load(self) -> None:  # pragma: no cover - overridden
        raise NotImplementedError

    def create_stream(self):
        with self._lock:
            return self.recognizer.create_stream()

    @staticmethod
    def feed(stream, samples: array.array) -> None:
        if not samples:
            return
        stream.accept_waveform(SAMPLE_RATE, [s / 32768.0 for s in samples])

    @staticmethod
    def decode_ready(stream, recognizer) -> None:
        while recognizer.is_ready(stream):
            recognizer.decode_stream(stream)

    @staticmethod
    def result(stream, recognizer) -> str:
        return recognizer.get_result(stream)

    @staticmethod
    def level(samples: array.array) -> float:
        if not samples:
            return 0.0
        peak = max(abs(s) for s in samples)
        return min(peak / 32768.0, 1.0)

    @staticmethod
    def to_floats(samples: array.array) -> list:
        return [s / 32768.0 for s in samples]

    def decode_buffer(self, samples) -> str:
        """Decode a standalone snapshot of cleaned audio in a fresh stream.

        Used by the controller for live partials while recording with an
        offline model, and for the final result. Each call gets its own stream
        so repeated decodes never interfere with each other; ``_lock`` inside
        ``finalize`` serializes recognizer access across threads.
        """
        if not samples:
            return ""
        stream = self.create_stream()
        self._pin_stream(stream)
        self.feed(stream, samples)
        return self.finalize(stream) or ""

    def decode_buffer_parts(self, samples):
        """Like decode_buffer but also returns (tokens, timestamps).

        Used by the controller's robust range decoder: parakeet's TDT greedy
        search can emit EMPTY output for ~41% of slice start alignments
        (measured 2026-12-09), so a failed decode is retried with context-
        extended bounds and the result is trimmed back to the wanted time
        range using these per-token timestamps. When a decode yields no text
        it also yields no tokens, so callers can treat empty as "retry".
        """
        if not samples:
            return "", [], []
        stream = self.create_stream()
        self._pin_stream(stream)
        self.feed(stream, samples)
        text = self.finalize(stream) or ""
        res = getattr(stream, "result", None)
        toks = list(getattr(res, "tokens", []) or []) if res is not None else []
        ts = list(getattr(res, "timestamps", []) or []) if res is not None else []
        return text, toks, ts


class _TransducerEngine(_BaseEngine):
    """Streaming zipformer transducer (encoder + decoder + joiner)."""

    is_offline = False

    def load(self) -> None:
        d = Path(self.model_dir)
        if not d.is_dir():
            raise ModelLoadError(f"Model directory not found: {d}")
        all_files = sorted(p.name for p in d.iterdir())
        onnx = [f for f in all_files if f.endswith(".onnx")]
        tokens = _find_tokens(all_files)
        encoder = _pick(onnx, "encoder")
        decoder = _pick(onnx, "decoder")
        joiner = _pick(onnx, "joiner")
        if not (encoder and decoder and joiner and tokens):
            raise ModelLoadError(
                f"Model in {d} is not a transducer model "
                "(need encoder + decoder + joiner .onnx and tokens.txt)"
            )
        tokpath = d / tokens
        with self._lock:
            self.recognizer = _eng.OnlineRecognizer.from_transducer(
                encoder=str(d / encoder),
                decoder=str(d / decoder),
                joiner=str(d / joiner),
                tokens=str(tokpath),
                num_threads=self.num_threads,
                sample_rate=SAMPLE_RATE,
                feature_dim=80,
                decoding_method="greedy_search",
                enable_endpoint_detection=False,
            )

    def finalize(self, stream) -> str:
        # End-of-utterance for a streaming transducer: signal end of input, drain the
        # decoder, then read the final result. Identical behaviour to the pre-refactor code.
        try:
            stream.input_finished()
            with self._lock:
                self.decode_ready(stream, self.recognizer)
        except Exception:
            pass
        return self.result(stream, self.recognizer) or ""


def _quiet_split_point(samples, lo: int, hi: int) -> int:
    """Index in ``[hi-3s, hi)`` with the lowest energy (100 ms window).

    Whisper cannot decode more than 30 s at once, so longer clips are cut into
    segments; cutting at the quietest point near the limit avoids slicing words
    mid-syllable, which is what makes stitched output "not make sense".
    """
    win = 1600  # 100 ms
    # Search the last 3 s (docstring: [hi-3s, hi)). Was ``hi - 3 * 1600`` =
    # only the last 0.3 s - a units bug that made every cut land mid-word
    # (seam artifacts like "night... fall" in stitched output, measured
    # 2026-12-09), because with lo=hi-3s the max() below picked hi-0.3s.
    start = max(lo + win, hi - 3 * SAMPLE_RATE)
    best_i, best_e = hi, None
    i = start
    while i + win <= hi:
        e = 0
        for k in range(i, i + win, 4):
            s = samples[k]
            e += s * s
        if best_e is None or e < best_e:
            best_e, best_i = e, i
        i += win
    return best_i


class _WhisperEngine(_BaseEngine):
    """Offline Whisper (encoder + decoder, no joiner). Needs the whole clip before it can
    transcribe, so partials are suppressed and the result comes from :meth:`finalize`."""

    is_offline = True
    max_seconds = 29.0  # sherpa-onnx whisper caps a pass at 30 s; leave margin
    min_token_rate = 3.0  # whisper BPE tokens run ~4/s of speech (measured)

    def load(self) -> None:
        d = Path(self.model_dir)
        if not d.is_dir():
            raise ModelLoadError(f"Model directory not found: {d}")
        all_files = sorted(p.name for p in d.iterdir())
        onnx = [f for f in all_files if f.endswith(".onnx")]
        tokens = _find_tokens(all_files)
        encoder = _pick(onnx, "encoder")
        decoder = _pick(onnx, "decoder")
        if not (encoder and decoder and tokens):
            raise ModelLoadError(
                f"Model in {d} is not a whisper model "
                "(need encoder + decoder .onnx and *-tokens.txt)"
            )
        meta = _read_meta(d)
        # A language pinned in Settings wins; otherwise the model meta decides
        # ("" = auto-detect per decode for multilingual models, absent -> English).
        if self.language:
            language = self.language
        elif "whisper_language" in meta:
            language = meta["whisper_language"]
        else:
            language = "en"
        self._ctor_language = language
        task = meta.get("task") or "transcribe"
        with self._lock:
            self.recognizer = _eng.OfflineRecognizer.from_whisper(
                encoder=str(d / encoder),
                decoder=str(d / decoder),
                tokens=str(d / tokens),
                language=language,
                task=task,
                num_threads=self.num_threads,
            )

    def decode_buffer(self, samples) -> str:
        # Split clips longer than the 30 s per-pass limit at quiet points and
        # stitch the segment texts; short clips go through the normal path.
        limit = int(self.max_seconds * SAMPLE_RATE)
        if len(samples) <= limit:
            return super().decode_buffer(samples)
        parts = []
        start = 0
        n = len(samples)
        while start < n:
            hi = min(start + limit, n)
            end = _quiet_split_point(samples, start, hi) if hi < n else hi
            if end <= start:
                end = hi
            text = super().decode_buffer(samples[start:end])
            if text:
                parts.append(text)
            start = end
        return " ".join(parts)

    def _pin_stream(self, stream) -> None:
        # Push the pinned language onto this fresh stream. Verified empirically:
        # set_option after create_stream / before decode works with NO model
        # reload, so a live Settings change takes effect on the next decode.
        if self.language:
            try:
                stream.set_option("language", self.language)
            except Exception:
                pass

    def finalize(self, stream) -> str:
        # One-shot: decode the accumulated buffer once and read ``stream.result.text``.
        try:
            with self._lock:
                self.recognizer.decode_stream(stream)
            res = getattr(stream, "result", None)
            text = getattr(res, "text", "") if res is not None else ""
            self.last_detected_lang = getattr(res, "lang", "") or ""
        except Exception as exc:
            return f"[whisper decode error: {exc}]"
        return (text or "").strip()


class _OfflineNemoTransducerEngine(_BaseEngine):
    """Offline NeMo transducer (encoder + decoder + joiner), e.g. NVIDIA Parakeet.

    Non-streaming like whisper: the whole cleaned clip is decoded in one shot at
    :meth:`finalize`, so the controller's offline path drives it exactly like whisper.
    """

    is_offline = True

    def load(self) -> None:
        d = Path(self.model_dir)
        if not d.is_dir():
            raise ModelLoadError(f"Model directory not found: {d}")
        all_files = sorted(p.name for p in d.iterdir())
        onnx = [f for f in all_files if f.endswith(".onnx")]
        tokens = _find_tokens(all_files)
        encoder = _pick(onnx, "encoder")
        decoder = _pick(onnx, "decoder")
        joiner = _pick(onnx, "joiner")
        if not (encoder and decoder and joiner and tokens):
            raise ModelLoadError(
                f"Model in {d} is not a NeMo transducer model "
                "(need encoder + decoder + joiner .onnx and tokens.txt)"
            )
        with self._lock:
            self.recognizer = _eng.OfflineRecognizer.from_transducer(
                encoder=str(d / encoder),
                decoder=str(d / decoder),
                joiner=str(d / joiner),
                tokens=str(d / tokens),
                num_threads=self.num_threads,
                sample_rate=SAMPLE_RATE,
                feature_dim=80,
                model_type="nemo_transducer",
            )

    def finalize(self, stream) -> str:
        try:
            with self._lock:
                self.recognizer.decode_stream(stream)
            res = getattr(stream, "result", None)
            text = getattr(res, "text", "") if res is not None else ""
            # Parakeet exposes no detected language (lang == ""), but record it
            # anyway so the controller's auto-mode path can fall back to a script
            # majority vote on the output text.
            self.last_detected_lang = getattr(res, "lang", "") or ""
        except Exception as exc:
            return f"[parakeet decode error: {exc}]"
        return (text or "").strip()


def SpeechEngine(model_dir, num_threads: int = 2, language: str = "") -> _BaseEngine:
    """Factory: pick the right engine from ``meta.json`` when present, otherwise
    from the model files on disk.

    * ``engine`` in meta ("whisper" / "nemo_transducer") -> that backend
    * has joiner + encoder + decoder + tokens  -> streaming transducer
    * has encoder + decoder + tokens (no joiner) -> offline whisper
    * otherwise                                 -> ModelLoadError (keeps downloads honest)
    """
    d = Path(model_dir)
    all_files = sorted(p.name for p in d.iterdir()) if d.is_dir() else []
    onnx = [f for f in all_files if f.endswith(".onnx")]
    has_joiner = any("joiner" in f and f.endswith(".onnx") for f in onnx)
    has_enc = any("encoder" in f and f.endswith(".onnx") for f in onnx)
    has_dec = any("decoder" in f and f.endswith(".onnx") for f in onnx)

    kind = _read_meta(d).get("engine")
    if kind == "nemo_transducer":
        return _OfflineNemoTransducerEngine(model_dir, num_threads=num_threads, language=language)
    if kind == "whisper":
        return _WhisperEngine(model_dir, num_threads=num_threads, language=language)

    if has_joiner and has_enc and has_dec and _find_tokens(all_files):
        return _TransducerEngine(model_dir, num_threads=num_threads, language=language)
    if has_enc and has_dec and _find_tokens(all_files):
        return _WhisperEngine(model_dir, num_threads=num_threads, language=language)
    raise ModelLoadError(
        f"Unrecognized model in {model_dir}: need a sherpa-onnx transducer "
        "(encoder+decoder+joiner+tokens) or whisper (encoder+decoder+*-tokens.txt)"
    )
