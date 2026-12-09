
import array
import queue
import threading
import time

from . import audio, catalog, clipboard, config
from .audio import SAMPLE_RATE
from .dsp import SpectrumAnalyzer
from .engine import SpeechEngine, _quiet_split_point
try:
    from .pipeline import AudioPipeline, DEFAULT_PRESET as _DEFAULT_PRESET
except Exception:  # pipeline is optional; degrade to raw audio if unavailable
    AudioPipeline = None
    _DEFAULT_PRESET = "meeting"

_SENTINEL = object()

# --- language enforcement -------------------------------------------------
# Settings stores the language as a lowercased human name (app._language_options
# splits each catalog ModelInfo.language on " + "). Map that name to the whisper
# ISO-639-1 code sherpa-onnx expects, and map each code to the Unicode script(s)
# its output should use. "auto" / "multilingual ..." / unknown names -> "" = auto.
LANG_NAME_TO_CODE: dict[str, str] = {
    "english": "en", "german": "de", "french": "fr", "spanish": "es",
    "italian": "it", "portuguese": "pt", "dutch": "nl", "polish": "pl",
    "russian": "ru", "ukrainian": "uk", "greek": "el", "czech": "cs",
    "danish": "da", "swedish": "sv", "norwegian": "no", "finnish": "fi",
    "estonian": "et", "latvian": "lv", "lithuanian": "lt", "hungarian": "hu",
    "romanian": "ro", "slovak": "sk", "croatian": "hr", "bulgarian": "bg",
    "maltese": "mt", "chinese": "zh", "japanese": "ja", "korean": "ko",
    "arabic": "ar", "hindi": "hi", "thai": "th", "hebrew": "he",
    "turkish": "tr", "vietnamese": "vi", "persian": "fa",
}

# whisper code -> expected output Unicode script(s). With a language pinned, any
# decode whose dominant script isn't here, or that carries >15% foreign-script
# characters, is dropped - this is what stops whisper/parakeet drifting into
# CJK/Cyrillic/Arabic hallucinations for English speech.
LANG_SCRIPTS: dict[str, list[str]] = {
    "en": ["latin"], "de": ["latin"], "fr": ["latin"], "es": ["latin"],
    "it": ["latin"], "pt": ["latin"], "nl": ["latin"], "pl": ["latin"],
    "ru": ["cyrillic"], "uk": ["cyrillic"], "bg": ["cyrillic"],
    "el": ["greek"], "cs": ["latin"], "da": ["latin"], "sv": ["latin"],
    "no": ["latin"], "fi": ["latin"], "et": ["latin"], "lv": ["latin"],
    "lt": ["latin"], "hu": ["latin"], "ro": ["latin"], "sk": ["latin"],
    "hr": ["latin"], "sl": ["latin"], "mt": ["latin"], "tr": ["latin"],
    "vi": ["latin"],
    "zh": ["cjk"], "ja": ["cjk"], "ko": ["cjk"],
    "ar": ["arabic"], "fa": ["arabic"], "he": ["hebrew"],
    "hi": ["devanagari"], "th": ["thai"],
}

def _script_of(cp: int) -> str:
    if 0x0041 <= cp <= 0x005A or 0x0061 <= cp <= 0x007A \
            or 0x00C0 <= cp <= 0x024F or 0x1E00 <= cp <= 0x1EFF:
        return "latin"
    if 0x0400 <= cp <= 0x052F:
        return "cyrillic"
    if 0x0370 <= cp <= 0x03FF or 0x1F00 <= cp <= 0x1FFF:
        return "greek"
    if 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F or 0x08A0 <= cp <= 0x08FF:
        return "arabic"
    if 0x0590 <= cp <= 0x05FF:
        return "hebrew"
    if 0x0900 <= cp <= 0x097F:
        return "devanagari"
    if 0x0E00 <= cp <= 0x0E7F:
        return "thai"
    if 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF \
            or 0x3040 <= cp <= 0x30FF or 0xAC00 <= cp <= 0xD7AF \
            or 0xF900 <= cp <= 0xFAFF:
        return "cjk"
    return ""

def _script_counts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for ch in text:
        s = _script_of(ord(ch))
        if not s:
            continue
        counts[s] = counts.get(s, 0) + 1
    return counts

def _dominant_script(text: str) -> str:
    counts = _script_counts(text)
    if not counts:
        return ""
    return max(counts, key=counts.get)

VOICE_RMS = 250
# Voice gate runs on the CLEANED (post-pipeline) audio, not raw: AGC lifts quiet
# speech well above this while the VAD zeroes stationary noise to 0. Measured
# 2026-12-07: with the old raw-audio gate (500), 10%-amplitude speech (RMS 154)
# was never "voiced" -> final text dropped as "No speech detected", while loud
# noise (RMS 800) passed as voiced -> whisper hallucinations were shown.
VOICE_MIN_RMS = 100      # clip mean RMS floor: quiet speech >=226, faint noise = 6
VOICE_MIN_CV = 0.5       # temporal burstiness (std/mean): speech 0.77-0.91, stationary
                         # noise 0.14 at EVERY volume (measured sigma120..3000)
VOICE_MIN_BURST = 2.0    # max/median of active chunks: speech 2.5-3.4, noise 1.8 -
                         # protects short no-pause speech clips where cv dips

# Offline live-partial windowing (silence-anchored block commit). Offline models
# cannot stream, so instead of re-decoding the WHOLE buffer on every update (cost
# grows with speech length - measured baseline: parakeet gap mean 3.7s / max 10s
# over a 66 s session), audio before _block_start is committed once at a quiet
# point and live updates decode only a bounded window. Measured 2026-12-09: an
# 8 s window decodes in 0.6-0.7 s (parakeet) / 1.1-1.2 s (whisper-base) at ANY
# offset, while the full buffer costs 6.5 s / 17.3 s at 66 s.
PARTIAL_WINDOW_S = 8.0    # max window decoded per live update
PARTIAL_CUT_DEPTH_S = 3.0 # quiet-point search depth before the window end
PARTIAL_MIN_GAP_S = 0.4   # re-arm floor between live decodes (was 1.0)
PARTIAL_MIN_AUDIO_S = 1.0 # min buffered audio before the first live decode

# Pending-block commit strategies, tried ONE PER LIVE ROUND (see
# _try_kind notes): parakeet's TDT decoder returns empty or
# truncated text for many slice alignments (~46% empty measured on pipeline
# audio), and each strategy is deterministic for fixed bounds - so instead of
# running the whole ladder inside one round (which made rounds take 5-18 s),
# each ~1-2 s round tries the next strategy until one passes the completeness
# gate. ctx = context-extended decode trimmed back via token timestamps
# (escapes bad START positions - the top rescuers, so they come first),
# endN = plain decode with the end pushed out N seconds (the commit then
# consumes up to that point).
BLOCK_ATTEMPTS = ("plain", "ctx22", "ctx80", "ctx13", "ctx31", "end2", "end5", "end8")
# Live-window escape rotation: while a block is stuck the window inherits its
# (fixed, bad-start) bounds, so plain can fail forever and freeze the display.
# Rotate one strategy per round. ctx80 (8 s backward context, trimmed back)
# is special: for block_start <= 8 s it decodes FROM SAMPLE 0 - the one start
# position that empirically always works - so early stuck windows recover fast.
WINDOW_ATTEMPTS = ("plain", "ctx80", "ctx22", "ctx13", "ctx31", "end2", "end5")

STATE_IDLE = "idle"
STATE_LOADING = "loading"
STATE_RECORDING = "recording"
STATE_FINISHING = "finishing"

class DictationController:
    def __init__(self, cfg: dict, emit):
        self.cfg = cfg
        self.emit = emit
        self.state = STATE_IDLE
        self.engine: SpeechEngine | None = None
        self.model_id = cfg.get("model_id", "en-kroko-2025")
        self._mic: audio.MicCapture | None = None
        self._q: queue.Queue | None = None
        self._worker: threading.Thread | None = None
        self._stream = None
        self._recog = None
        self._last_partial = ""
        self._lock = threading.Lock()
        self._spectrum = SpectrumAnalyzer()
        self._pipeline = None
        self._last_use = time.monotonic()
        # Live-decode state for offline models (parakeet/whisper): at most one
        # background decode at a time, never more often than max(2 s, last decode).
        self._partial_busy = False
        self._partial_next = 0.0
        self._partial_seen_voiced = 0
        self._partial_thread: threading.Thread | None = None
        self._session_id = 0
        # Auto-mode language stabilization: lock onto a detected language / output
        # script once it repeats, then reject decodes that disagree (so a session
        # can't flip scripts). Reset per dictation in start().
        self._session_lang_lock: str | None = None
        self._session_lang_votes: dict[str, int] = {}
        # Offline block-commit state (see PARTIAL_WINDOW_S note). Invariants:
        # written ONLY by _partial_worker while _partial_busy, only after
        # session-id checks; read by the loop only when scheduling (busy==False)
        # and by the stop path after joining _partial_thread.
        # clean_buf itself is never trimmed (16 kB/s, keeps absolute indices valid).
        self._committed_text = ""
        self._block_start = 0  # sample index: audio before this is committed
        self._block_attempt = 0  # index into BLOCK_ATTEMPTS rotation
        self._win_attempt = 0  # index into WINDOW_ATTEMPTS rotation
        # last non-empty window display text for _win_stale_start bounds
        self._win_stale = ""
        self._win_stale_start = -1
        self._win_stale_end = 0

    def _cfg_language_code(self) -> str:
        """Whisper ISO code pinned in Settings ("" = auto-detect)."""
        name = str(self.cfg.get("language", "auto")).strip().lower()
        if not name or name == "auto":
            return ""
        return LANG_NAME_TO_CODE.get(name, "")

    def set_language(self, name: str) -> None:
        """Apply a Settings language change live (name like "english" or "auto").

        Whisper honours the pin on the next new stream (no reload needed);
        transducers ignore it but the controller script-filters their output.
        Any in-session language lock is reset so the new choice starts clean."""
        code = ""
        if name and name != "auto":
            code = LANG_NAME_TO_CODE.get(str(name).strip().lower(), "")
        with self._lock:
            eng = self.engine
        if eng is not None:
            eng.set_language(code)
        self._session_lang_lock = None
        self._session_lang_votes = {}

    def load_model(self, model_id: str, then_record: bool = False) -> None:
        with self._lock:
            if self.state == STATE_RECORDING:
                self.emit({"type": "error", "message": "Stop recording before switching models"})
                return
            if self.state == STATE_LOADING:
                self.emit({"type": "status", "message": "Model already loading"})
                return
            self.state = STATE_LOADING
        self.emit({"type": "state", "state": STATE_LOADING, "model_id": model_id})

        def work():
            try:
                model_dir = catalog.model_dir(model_id)
                if model_dir is None:
                    raise RuntimeError(f"Model '{model_id}' is not installed")
                engine = SpeechEngine(model_dir, num_threads=int(self.cfg.get("num_threads", 2)))
                engine.set_language(self._cfg_language_code())
                with self._lock:
                    self.engine = engine
                    self.model_id = model_id
                    self.state = STATE_IDLE
                self.emit({"type": "state", "state": STATE_IDLE, "model_id": model_id})
                self._touch()
                self.emit({"type": "model_loaded", "model_id": model_id})
                if then_record:
                    self.start()
            except Exception as exc:
                with self._lock:
                    self.state = STATE_IDLE
                self.emit({"type": "state", "state": STATE_IDLE})
                self.emit({"type": "error", "message": str(exc)})

        threading.Thread(target=work, daemon=True).start()

    def _touch(self) -> None:
        self._last_use = time.monotonic()

    @property
    def model_loaded(self) -> bool:
        with self._lock:
            return self.engine is not None

    @property
    def idle_seconds(self) -> float:
        return time.monotonic() - self._last_use

    def offload_model(self) -> bool:
        with self._lock:
            if self.engine is None:
                return False
            self.engine = None
            self.state = STATE_IDLE
        self._touch()
        self.emit({"type": "state", "state": STATE_IDLE, "offloaded": True})
        return True

    def toggle(self) -> None:
        with self._lock:
            state = self.state
        if state == STATE_RECORDING:
            self.stop()
        elif state == STATE_LOADING:
            self.emit({"type": "status", "message": "Model is still loading, one moment"})
        else:
            self.start()

    def start(self) -> None:
        with self._lock:
            if self.state == STATE_FINISHING:
                self.emit({"type": "status", "message": "Finishing previous dictation"})
                return
            if self.state != STATE_IDLE:
                return
            if self.engine is None:
                self.load_model(self.model_id, then_record=True)
                return
            self._touch()
            self.state = STATE_RECORDING
            engine = self.engine
        self._last_partial = ""
        self._q = queue.Queue(maxsize=200)
        self._spectrum = SpectrumAnalyzer()
        self._spec_dbg = 0
        self._partial_busy = False
        self._partial_next = 0.0
        self._partial_seen_voiced = 0
        self._partial_thread = None
        self._session_id += 1
        self._session_lang_lock = None
        self._session_lang_votes = {}
        self._committed_text = ""
        self._block_start = 0
        self._block_attempt = 0
        self._win_attempt = 0
        self._win_stale = ""
        self._win_stale_start = -1
        self._win_stale_end = 0

        def on_chunk(data: bytes):
            try:
                self._q.put_nowait(data)
            except queue.Full:
                pass

        self._mic = audio.MicCapture(on_chunk)
        try:
            self._mic.start()
        except Exception as exc:
            with self._lock:
                self.state = STATE_IDLE
            self.emit({"type": "state", "state": STATE_IDLE})
            self.emit({"type": "error", "message": str(exc)})
            return

        self._stream = engine.create_stream()
        self._recog = engine.recognizer
        # Phase-1 audio cleaning (denoise/AEC/AGC/high-pass/VAD). Built once per
        # session; stages are stateful across chunks. Disabled via config "denoise".
        self._pipeline = None
        if self.cfg.get("denoise", True) and AudioPipeline is not None:
            try:
                self._pipeline = AudioPipeline(
                    self.cfg.get("audio_preset", _DEFAULT_PRESET))
            except Exception:
                self._pipeline = None
        self._worker = threading.Thread(target=self._engine_loop, args=(engine,), daemon=True)
        self._worker.start()
        self.emit({"type": "state", "state": STATE_RECORDING})

    def _engine_loop(self, engine: SpeechEngine) -> None:
        stream = self._stream
        recog = self._recog
        buf = array.array("h")
        last_level_t = 0.0
        import time

        fed = 0
        voiced_chunks = 0
        total_chunks = 0
        chunk_rms: list[float] = []  # per-chunk RMS of cleaned audio (voice gate)
        # Offline (whisper) engines need the whole clip before they can transcribe, so
        # accumulate cleaned audio here and feed it in a single accept_waveform at
        # finalize. Streaming transducers keep feeding per-chunk exactly as before.
        offline = getattr(engine, "is_offline", False)
        clean_buf = array.array("h") if offline else None
        while True:
            try:
                item = self._q.get(timeout=0.1)
            except queue.Empty:
                continue
            if item is _SENTINEL:
                break
            smp = array.array("h")
            smp.frombytes(item)

            bands = self._spectrum.push(smp)
            if bands is not None:
                self._spec_dbg += 1
                self.emit({"type": "spectrum", "bands": bands})
            buf.extend(smp)

            while len(buf) >= 1600:
                fed += 1600
                chunk = buf[:1600]
                del buf[:1600]

                total_chunks += 1
                # Clean this block before STT; fall back to raw on any error.
                if self._pipeline is not None:
                    try:
                        chunk = self._pipeline.process(chunk)
                    except Exception:
                        pass
                # Voice gate on the CLEANED chunk (see VOICE_RMS note): AGC has
                # lifted speech, VAD has zeroed noise, so the verdict is correct
                # for quiet speakers and does not pass loud noise as speech.
                mean_sq = sum(v * v for v in chunk) / len(chunk)
                chunk_rms.append(mean_sq ** 0.5)
                if mean_sq >= VOICE_RMS ** 2:
                    voiced_chunks += 1
                if offline:
                    clean_buf.extend(chunk)
                    # Offline models can't stream, so decode a bounded slice of
                    # the cleaned audio in a background thread to show live
                    # partials while speaking. Never parallel: one decode at a
                    # time, re-armed after the previous finished + a 0.4 s floor,
                    # only when new voiced audio arrived since the last schedule.
                    # When audio outgrows the window, cut a block at the quietest
                    # point (engine._quiet_split_point) so it can be COMMITTED to
                    # _committed_text once - subsequent updates only decode the
                    # new window, keeping per-update cost constant (see
                    # PARTIAL_WINDOW_S note).
                    now = time.monotonic()
                    if (
                        not self._partial_busy
                        and now >= self._partial_next
                        and len(clean_buf) >= int(PARTIAL_MIN_AUDIO_S * SAMPLE_RATE)
                        and voiced_chunks > self._partial_seen_voiced
                    ):
                        self._partial_busy = True
                        self._partial_seen_voiced = voiced_chunks
                        start = self._block_start
                        n = len(clean_buf)
                        win = int(PARTIAL_WINDOW_S * SAMPLE_RATE)
                        cut = None
                        if n - start > win:
                            hi = start + win
                            lo = max(start, hi - int(PARTIAL_CUT_DEPTH_S * SAMPLE_RATE))
                            cut = _quiet_split_point(clean_buf, lo, hi)
                            if cut <= start:  # degenerate range -> hard cut
                                cut = hi
                        # Pass bounds, not snapshots: the worker decodes via
                        # _try_kind (rotation) and must re-derive the
                        # window start from the block's ACTUAL end, which can
                        # move forward when a retry extends the range.
                        self._partial_thread = threading.Thread(
                            target=self._partial_worker,
                            args=(engine, self._session_id, clean_buf, start, cut),
                            daemon=True,
                        )
                        self._partial_thread.start()
                else:
                    engine.feed(stream, chunk)
                    engine.decode_ready(stream, recog)
                    text = engine.result(stream, recog)
                    text = self._filter_by_lang(text, engine)
                    if text and text != self._last_partial:
                        self._last_partial = text
                        self.emit({"type": "partial", "text": text})
                now = time.monotonic()
                if now - last_level_t >= 0.1:
                    last_level_t = now
                    try:
                        self.emit({"type": "level", "value": engine.level(chunk)})
                    except Exception:
                        pass

        # Leftover raw audio (< 1600 frames) — process it like the rest of the stream.
        if buf:
            if self._pipeline is not None:
                try:
                    leftover = self._pipeline.process(buf)
                except Exception:
                    leftover = buf
            else:
                leftover = buf
            if offline:
                clean_buf.extend(leftover)
            else:
                engine.feed(stream, leftover)
                engine.decode_ready(stream, recog)

        # Drain the denoiser's buffered tail so total output length == input length.
        if self._pipeline is not None:
            try:
                tail = self._pipeline.flush()
            except Exception:
                tail = None
            if tail:
                if offline:
                    clean_buf.extend(tail)
                else:
                    engine.feed(stream, tail)
                    engine.decode_ready(stream, recog)

        # Finalize differently per backend.
        if offline:
            # Let any in-flight live decode finish first so "final" is the last
            # word on screen; its own stream never collides with ours anyway.
            th = self._partial_thread
            if th is not None and th.is_alive():
                th.join(timeout=30)
            # ALWAYS decode the not-yet-committed tail at stop (fresh, gated,
            # rotated). Reusing the on-screen display instead was measured to
            # promote gate-passed-but-truncated window text to the final (run
            # variance: 162/180 vs 180/180 on the same clip), while the tail
            # decode is bounded by the committed prefix - blocks keep up, so
            # it is ~window-sized, never the whole session (baseline 66 s full
            # re-decode cost parakeet 6.5 s / whisper-base 17.3 s).
            try:
                rest, _end, _ok = self._decode_all_kinds(
                    engine, clean_buf, self._block_start, len(clean_buf)
                )
            except Exception as exc:
                rest = f"[speech error: {exc}]"
            # committed and rest are each already filtered -> don't re-filter
            text = self._join_text(
                self._committed_text, self._filter_by_lang(rest or "", engine)
            )
            final = text or self._last_partial
        else:
            try:
                stream.input_finished()
                engine.decode_ready(stream, recog)
            except Exception:
                pass
            final = self._filter_by_lang(engine.result(stream, recog) or "", engine) or self._last_partial

        # Voice decision on cleaned audio using the measured discriminators
        # (see constants): must have real energy AND be bursty like speech.
        # Stationary noise has cv=0.14 at any volume -> rejected even when loud
        # enough to pass the energy floor; quiet speech has cv>=0.77 -> accepted.
        voiced = False
        if chunk_rms:
            mean_rms = sum(chunk_rms) / len(chunk_rms)
            if mean_rms >= VOICE_MIN_RMS:
                var = sum((r - mean_rms) ** 2 for r in chunk_rms) / len(chunk_rms)
                cv = (var ** 0.5) / mean_rms if mean_rms else 0.0
                active = sorted(r for r in chunk_rms if r >= VOICE_RMS)
                burst = (active[-1] / active[len(active) // 2]) if len(active) >= 4 else 0.0
                voiced = cv >= VOICE_MIN_CV or burst >= VOICE_MIN_BURST
        self.emit({"type": "final", "text": final, "voiced": voiced})

    def _filter_by_lang(self, text: str, engine) -> str:
        """Drop transcription text that violates the pinned/auto language.

        Pinned mode (engine.language != ""): reject text whose dominant Unicode
        script isn't the one expected for the pinned language, or that carries
        >15% foreign-script characters (kills whisper/parakeet hallucinations in
        the wrong script).
        Auto mode: vote on the language whisper reports (or the dominant output
        script for parakeet, which exposes no detected language); lock once a
        candidate repeats, then reject decodes that disagree - so a session can't
        flip scripts. Returns "" to signal "drop this decode".
        """
        if not text:
            return text
        pinned = getattr(engine, "language", "") or ""
        if pinned:
            expected = LANG_SCRIPTS.get(pinned)
            if expected:
                counts = _script_counts(text)
                total = sum(counts.values())
                if total:
                    foreign = sum(v for k, v in counts.items() if k not in expected)
                    if foreign / total > 0.15:
                        return ""
            return text
        # Auto mode: vote on detected language (whisper) or output script (parakeet).
        detected = getattr(engine, "last_detected_lang", "") or ""
        key = detected or _dominant_script(text)
        if not key:
            return text
        with self._lock:
            votes = self._session_lang_votes
            votes[key] = votes.get(key, 0) + 1
            if self._session_lang_lock is None:
                if votes[key] >= 2:
                    self._session_lang_lock = key
                elif sum(votes.values()) >= 2:
                    self._session_lang_lock = max(votes, key=votes.get)
            lock = self._session_lang_lock
        if lock is not None and key != lock:
            return ""
        return text

    def _active_s(self, buf, a: int, b: int) -> float:
        """Active-speech seconds in buf[a:b].

        VAD zeroes stationary silence to exact 0 in the pipeline output, so the
        non-zero sample ratio estimates speech time. If nothing was zeroed
        (denoise off) treat the whole range as active."""
        seg = buf[a:b]
        if not seg:
            return 0.0
        nz = len(seg) - seg.count(0)
        if nz / len(seg) > 0.97:
            return len(seg) / SAMPLE_RATE
        return nz / SAMPLE_RATE

    def _gate(self, engine, buf, text, toks, a: int, b: int) -> bool:
        """Completeness gate: tokens per active-speech second is a
        language-neutral proxy (full parakeet decodes ~6 tokens/s, truncated
        ~3/s, whisper ~4/s - measured 2026-12-09; engine.min_token_rate sits
        between). Empty or no-token results fall back to ~1.5 words/s."""
        ss = self._active_s(buf, a, b)
        if toks:
            return len(toks) >= ss * float(getattr(engine, "min_token_rate", 4.0))
        return len((text or "").split()) >= max(1.0, ss * 1.5)

    def _try_kind(self, engine, buf, lo: int, hi: int, kind: str):
        """Run ONE decode strategy for buf[lo:hi] -> (text, end, complete).

        Returns None when an end-extension lacks audio yet (retry the same
        kind next round). A range with < 0.1 s of active audio is
        ("", hi, True): silence is consumed without sticking. Empty decode of
        an active range -> ("", hi, False). A decode below the completeness
        gate -> its text with complete=False (live windows still display it;
        block commits reject it and rotate to the next strategy).
        """
        n = len(buf)
        if kind == "plain":
            if self._active_s(buf, lo, hi) < 0.1:
                return "", hi, True
            text, toks, _ts = engine.decode_buffer_parts(buf[lo:hi])
            return text, hi, bool(text) and self._gate(engine, buf, text, toks, lo, hi)
        if kind.startswith("end"):
            hi2 = min(n, hi + int(kind[3:]) * SAMPLE_RATE)
            if hi2 < hi + SAMPLE_RATE // 2:
                return None  # not enough new audio yet; retry this kind later
            text, toks, _ts = engine.decode_buffer_parts(buf[lo:hi2])
            return text, hi2, bool(text) and self._gate(engine, buf, text, toks, lo, hi2)
        # context-extended decode trimmed back to [lo, hi) via timestamps
        ld_s, tr_s = {
            "ctx22": (2, 2), "ctx13": (1, 3), "ctx31": (3, 1), "ctx80": (8, 0)
        }[kind]
        ld = min(ld_s * SAMPLE_RATE, lo)
        tr = min(tr_s * SAMPLE_RATE, n - hi)
        try:
            _ct, toks, ts = engine.decode_buffer_parts(buf[lo - ld:hi + tr])
        except Exception:
            toks, ts = [], []
        if not (toks and ts and len(toks) == len(ts)):
            return "", hi, False
        lo_s = ld / SAMPLE_RATE
        hi_s = (ld + (hi - lo)) / SAMPLE_RATE
        kept = [
            t.replace("Ġ", " ").replace("▁", " ")
            for t, x in zip(toks, ts)
            if lo_s - 1e-6 <= x < hi_s - 1e-6
        ]
        tw = "".join(kept).strip()
        return tw, hi, bool(tw) and self._gate(engine, buf, tw, kept, lo, hi)

    def _decode_all_kinds(self, engine, buf, lo: int, hi: int):
        """Stop-path: try every strategy in order, first COMPLETE result wins;
        otherwise the attempt with the most tokens. -> (text, end, complete)"""
        best_text, best_end, best_tok = "", hi, -1
        for kind in BLOCK_ATTEMPTS:
            try:
                res = self._try_kind(engine, buf, lo, hi, kind)
            except Exception:
                res = None
            if res is None:
                continue
            text, end, complete = res
            if not text:
                continue
            if complete:
                return text, end, True
            if len(text.split()) + len(text) > best_tok:  # crude size proxy
                best_text, best_end, best_tok = text, end, len(text) + len(text.split())
        if best_text:
            return best_text, best_end, False
        return "", hi, False

    @staticmethod
    def _join_text(a: str, b: str) -> str:
        """Join two adjacent transcript pieces across a quiet-cut seam."""
        if not a:
            return b
        if not b:
            return a
        if a[-1].isspace() or b[0].isspace():
            return a + b
        if b[0] in ".,!?;:)]}%…。，、！？；：":
            return a + b
        # no space between two CJK chars (whisper zh/ja output has no spaces)
        if _script_of(ord(a[-1])) == "cjk" and _script_of(ord(b[0])) == "cjk":
            return a + b
        return a + " " + b

    def _partial_worker(self, engine, session: int,
                        buf, start: int, cut) -> None:
        """Live partial for offline models: commit the overflow block (decoded
        once, at a quiet point) to _committed_text, then decode only the bounded
        window so per-update cost stays constant regardless of session length.
        Display = committed + window, each piece through _filter_by_lang.
        ``cut`` is the planned block end (None = no overflow this round); the
        block's ACTUAL end may move forward when an end-extension attempt
        succeeds, and the window always starts at that actual end."""
        if session != self._session_id:
            return  # a newer dictation started; drop this stale decode
        t0 = time.monotonic()
        committed = self._committed_text  # stable: we hold _partial_busy
        win_text = ""
        display_end = start
        block_disp_text, block_disp_end = "", start
        try:
            if cut is not None and cut > start:
                # ONE strategy per round (BLOCK_ATTEMPTS rotation) so a round
                # costs at most a couple of decodes; failed strategies rotate
                # on later rounds ~1-2 s apart instead of stalling one round.
                kind = BLOCK_ATTEMPTS[
                    min(self._block_attempt, len(BLOCK_ATTEMPTS) - 1)
                ]
                res = self._try_kind(engine, buf, start, cut, kind)
                if session != self._session_id:
                    return  # stale: do NOT commit
                if res is not None:
                    block_text, block_end, complete = res
                    if complete:
                        # Only COMPLETE text is committed (the gate rejects
                        # truncated decodes); incomplete audio stays
                        # uncommitted for a later round or the stop-path
                        # remainder, so no words are lost.
                        bt = self._filter_by_lang(block_text or "", engine)
                        if bt:  # filter "" -> dropped, audio still consumed
                            committed = self._join_text(committed, bt)
                        self._committed_text = committed
                        self._block_start = block_end
                        start = block_end
                        self._block_attempt = 0
                        self._win_attempt = 0  # fresh window bounds ahead
                    else:
                        self._block_attempt += 1
                        if block_text:
                            # incomplete, but non-empty: contiguous with
                            # committed ([old start, block_end)) so it can
                            # still feed the display this round
                            block_disp_text, block_disp_end = block_text, block_end
                # None: end-extension lacks audio yet -> retry same kind later
            # bounded window from the (possibly advanced) block end; windows
            # accept best-effort text - display-only, re-decoded next round.
            # While a block is stuck its bounds are fixed, so rotate escape
            # strategies (WINDOW_ATTEMPTS) instead of retrying a failing
            # plain decode forever and freezing the display.
            win = int(PARTIAL_WINDOW_S * SAMPLE_RATE)
            win_end = min(len(buf), start + win)
            display_end = start
            if win_end > start and self._active_s(buf, start, win_end) >= 0.1:
                if win_end < start + win:
                    kind = "plain"  # still growing: plain sees new audio
                else:
                    kind = WINDOW_ATTEMPTS[
                        min(self._win_attempt, len(WINDOW_ATTEMPTS) - 1)
                    ]
                res = self._try_kind(engine, buf, start, win_end, kind)
                if res is not None:
                    win_text, display_end, _ok = res
                    if not win_text and win_end >= start + win:
                        self._win_attempt += 1  # capped & empty: rotate next round
            # Display fallback chain when this round's window decode is empty:
            # the (contiguous) block attempt's text, then the last non-empty
            # text for these bounds - prevents the display from freezing or
            # shrinking to committed-only while every attempt misses. A stale
            # text with MORE words wins over a shorter candidate: the user
            # complained about transcribed text disappearing, so the display
            # must never regress within one block region.
            if not win_text:
                if block_disp_text:
                    win_text, display_end = block_disp_text, block_disp_end
                elif self._win_stale_start == start:
                    win_text, display_end = self._win_stale, self._win_stale_end
            if (
                self._win_stale_start == start
                and self._win_stale
                and len(self._win_stale.split()) > len((win_text or "").split())
            ):
                win_text, display_end = self._win_stale, self._win_stale_end
            if win_text:
                self._win_stale = win_text
                self._win_stale_start = start
                self._win_stale_end = display_end
        except Exception:
            win_text = ""
        finally:
            if session == self._session_id:  # a newer start() already reset these
                duration = time.monotonic() - t0
                # Re-arm with at least the 0.4 s floor and never faster than the
                # decode itself, so a slow model cannot peg the CPU.
                self._partial_next = time.monotonic() + max(PARTIAL_MIN_GAP_S, duration)
                self._partial_busy = False
        if session != self._session_id:
            return
        wt = self._filter_by_lang(win_text or "", engine)  # "" -> show committed alone
        if not wt:
            # window part dropped/empty: committed text covers [0, start) only,
            # so the covered length must not claim the window's range
            display_end = start
        display = self._join_text(committed, wt)
        if not display or self.state != STATE_RECORDING:
            return
        if display != self._last_partial:
            self._last_partial = display
            self.emit({"type": "partial", "text": display})

    def stop(self) -> None:
        with self._lock:
            if self.state != STATE_RECORDING:
                return
            self.state = STATE_FINISHING
        self.emit({"type": "state", "state": STATE_FINISHING})
        threading.Thread(target=self._finish, daemon=True).start()

    def _finish(self) -> None:
        mic, worker = self._mic, self._worker
        if mic:
            mic.stop()
        if self._q is not None:
            try:
                self._q.put(_SENTINEL, timeout=2)
            except queue.Full:
                pass
        if worker and worker.is_alive():
            worker.join(timeout=5)
        with self._lock:
            if self.state == STATE_FINISHING:
                self.state = STATE_IDLE
        self._touch()
        self._mic = None
        self._worker = None
        self.emit({"type": "state", "state": self.state})

    def publish_final(self, text: str) -> None:

        def work():
            final_text = (text or "").strip()
            if not final_text:
                self.emit({"type": "clipboard", "copied": False, "text": ""})
                return
            ok = clipboard.set_text(final_text) if self.cfg.get("copy_to_clipboard", True) else False
            self.emit({"type": "clipboard", "copied": ok, "text": final_text})

        threading.Thread(target=work, daemon=True).start()

    def shutdown(self) -> None:
        try:
            if self.state == STATE_RECORDING:
                self.stop()
        except Exception:
            pass
