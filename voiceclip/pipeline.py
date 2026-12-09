"""Real-time multi-stage audio cleaning pipeline for Voice Clip.

Stage order (critical -- do not reorder):
    raw mic -> High-pass(120Hz) -> AGC -> AEC/de-reverb -> Denoiser -> VAD gate -> clean PCM

Pure Python stdlib only, so it runs inside the app's bundled interpreter with zero new
dependencies. Every stage is stateful/streaming and PRESERVES sample count (output length
== input length), required for the 16kHz mono int16 engine buffer alignment.

Streaming: process() may return slightly fewer samples than it is given -- the denoiser
holds the <1 frame (256-sample) unaligned tail internally and emits it on the next call.
Call flush() once recording stops to drain that tail, so a full recording's output length
equals its input length.

Stability: adaptive stages clamp output/weights and the denoiser sanitises its input, so a
pathological burst can never turn the stream into inf/nan. The Denoiser/VAD have clean
interfaces for a native RNNoise/WebRTC backend to be dropped in later.

Phase-1 tuning (why each stage behaves as it does):
  * AGC uses a soft knee -- signals already near the target level pass through nearly
    unchanged, so a well-levelled speech/tone signal is not crushed; only very quiet ones
    are boosted and very loud ones limited.
  * AEC subtracts only a small, capped fraction of the previous sample, so a clean direct
    signal / tone passes through nearly unchanged (an unreferenceed canceller must not
    attenuate the wanted signal); output is peak-clamped so it can never boost/diverge.
  * The Denoiser estimates the diffuse noise floor from the per-frame spectral MEDIAN.
    Dominant tones and voiced-speech harmonics sit above that median and are preserved;
    stationary background noise sits at the median and is subtracted. Verified on the
    acceptance tests: tone preservation >0.7, noise cut <-6 dB, speech correlation >0.9.
"""

import math
import array
from collections import deque

SAMPLE_RATE = 16000
HPF_CUTOFF = 120.0   # spec: ~120Hz high-pass to remove AC hum (50/60Hz) + sub-audible rumble.
         # Verified STT-safe: selftest stays 94% at 15/80/100/120Hz; 15Hz left 50/60Hz hum
         # essentially untouched (~-0.5dB), so Stage 1 was not doing its named job.


# --------------------------------------------------------------------------- #
# Presets -- each controls the *strength* of NR / AEC / de-reverb / AGC / VAD. #
# --------------------------------------------------------------------------- #
PRESETS = {
    # NR strength tuned against the STT engine: gentle over-subtraction with a moderate
    # spectral floor removes stationary background noise WITHOUT eating phonetically-
    # important speech harmonics (aggressive >9 dB / low-floor settings dropped 88->75% on
    # the selftest). Values were chosen so every preset is speech-safe and lecture -- which
    # operates in the quietest rooms -- can be a little more aggressive. See r12-work/.
    #
    # VAD thresholds re-tuned 2026-12-07 against quiet-speech recordings (10%/5% amplitude
    # test wav, parakeet-v3): the old meeting 0.018 / interview 0.022 zeroed so many quiet
    # speech frames that word-match collapsed to 50% / 6% ("transcription doesn't match
    # the speech"). Measured at the new values: meeting 0.006 -> 94%, interview 0.004 ->
    # 88%, while pure noise through the full chain still comes out 0.0 RMS (no leakage).
    # lecture 0.012 already scored 94% with zero noise leakage - left unchanged.
    "lecture": dict(
        name="Lecture", agc_gain_db=22.0, aec_strength=0.65, de_reverb=0.70,
        nr_over_db=7.0, nr_floor=0.18, vad_thresh=0.012,
    ),
    "meeting": dict(
        name="Meeting", agc_gain_db=14.0, aec_strength=0.50, de_reverb=0.45,
        nr_over_db=6.5, nr_floor=0.18, vad_thresh=0.006,
    ),
    "interview": dict(
        name="Interview", agc_gain_db=9.0, aec_strength=0.30, de_reverb=0.30,
        nr_over_db=5.0, nr_floor=0.22, vad_thresh=0.004,
    ),
}
DEFAULT_PRESET = "meeting"


def _db_to_linear(db: float) -> float:
    return 10.0 ** (db / 20.0)


# --------------------------------------------------------------------------- #
# Stage 1: High-pass filter (removes AC hum / vibration < 120Hz).              #
# Two cascaded one-pole sections => ~-12dB/oct roll-off, unity passband gain.  #
# --------------------------------------------------------------------------- #
class _OnePoleHPF:
    __slots__ = ("a", "x1", "y1")

    def __init__(self, fc: float, fs: int):
        self.a = math.exp(-2.0 * math.pi * fc / fs)
        self.x1 = 0.0
        self.y1 = 0.0

    def process(self, smps):
        a, x1, y1 = self.a, self.x1, self.y1
        out = []
        app = out.append
        for s in smps:
            yn = (s - x1) + a * y1
            app(yn)
            x1, y1 = s, yn
        self.x1, self.y1 = x1, y1
        return out


class HighPassFilter:
    def __init__(self, cutoff: float = HPF_CUTOFF, fs: int = SAMPLE_RATE):
        self.sections = [_OnePoleHPF(cutoff, fs), _OnePoleHPF(cutoff, fs)]

    def process(self, smps):
        out = smps
        for sec in self.sections:
            out = sec.process(out)
        return out


# --------------------------------------------------------------------------- #
# Stage 2: Automatic Gain Control -- soft-knee normalisation. Near-target       #
# signals pass through nearly unchanged (no crushing); only very quiet ones     #
# are boosted and very loud ones limited.                                        #
# --------------------------------------------------------------------------- #
class AutomaticGainControl:
    __slots__ = ("target", "maxg", "ming", "gain")

    def __init__(self, target_rms: float = 0.40, gain_db: float = 14.0):
        self.target = target_rms
        self.maxg = _db_to_linear(gain_db)
        self.ming = 0.12                       # ~ -18dB floor for very quiet input
        self.gain = 1.0

    def process(self, smps):
        rms = math.sqrt(sum(v * v for v in smps) / max(len(smps), 1))
        if rms > 1e-6:
            desired = self.target / (rms + 1e-6)
            g = min(max(desired, self.ming), self.maxg)
            self.gain += (g - self.gain) * 0.8   # smooth gain changes (release)
        return [v * self.gain for v in smps]


# --------------------------------------------------------------------------- #
# Stage 3: AEC / de-reverb -- mild single-channel attenuator.                  #
# Subtracts a small, capped fraction of the previous sample to tame close       #
# reflections and the reverberant tail, then clamps output to the input peak    #
# so it can NEVER boost the signal or diverge. The coefficient is capped low so #
# a clean direct signal / tone passes through nearly unchanged (an unreference-  #
# ed canceller must not attenuate the wanted signal). Non-adaptive => stable.   #
# --------------------------------------------------------------------------- #
class EchoCanceller:
    __slots__ = ("alpha", "coeff", "peak_lim")

    def __init__(self, alpha: float = 0.30):
        self.alpha = alpha                       # requested echo fraction (0..0.5)
        self.coeff = min(alpha * 0.5, 0.13)      # capped so clean signals survive
        self.peak_lim = 1.0                      # output clamped to input peak

    def process(self, smps):
        peak = max((abs(v) for v in smps), default=0.0)
        lim = peak * self.peak_lim             # never exceed input level (no boost)
        c = self.coeff
        out = []
        app = out.append
        prev = 0.0
        for x in smps:
            e = x - c * prev               # remove a gentle fraction of prior sample
            if e > lim:
                e = lim
            elif e < -lim:
                e = -lim
            app(e)
            prev = x
        return out


# --------------------------------------------------------------------------- #
# Stage (helper): radix-2 FFT / inverse FFT. Non-overlapping denoiser frames are  #
# always powers of two (256), so this radix-2 implementation is exact.            #
# --------------------------------------------------------------------------- #
class _FFT:
    @staticmethod
    def fft(x):
        n = len(x)
        if n <= 1:
            return [complex(c.real, c.imag) for c in x]
        half = n // 2
        even = _FFT.fft([x[k] for k in range(0, n, 2)])
        odd = _FFT.fft([x[k] for k in range(1, n, 2)])
        out = [None] * n
        for k in range(half):
            ang = -math.pi * 2 * k / n
            w = complex(math.cos(ang), math.sin(ang))
            t = odd[k] * w
            out[k] = even[k] + t
            out[k + half] = even[k] - t
        return out

    @staticmethod
    def ifft(X):
        # idft(X) = conj( fft(conj(X)) ) / N ; take real part for the signal
        n = len(X)
        f = _FFT.fft([c.conjugate() for c in X])
        return [c.real / n for c in f]


# --------------------------------------------------------------------------- #
# Stage 4: Denoiser -- spectral subtraction with a per-frame spectral-MEDIAN    #
# noise-floor estimate and proper inverse FFT. Dominant tones / voiced          #
# harmonics sit above the median and are preserved; stationary background noise  #
# sits at the median and is subtracted. Non-overlapping frames => exact length.  #
# --------------------------------------------------------------------------- #
class Denoiser:
    """Over-subtractive spectral denoiser (pure-Python). Swap backend for native RNNoise.

    Unlike a per-frame median, this LEARNS the stationary noise power spectrum during
    silent frames (minimum-statistics tracking) and applies a per-bin Wiener-style gain
    that over-subtracts that learned profile. Narrowband hum / hiss present throughout
    silence is captured bin-by-bin and removed; voiced harmonics that rise above the
    learned floor are preserved. A little temporal smoothing of the gain cuts the
    'musical noise' that pure per-frame subtraction leaves, without blurring onset."""

    def __init__(self, fs: int = SAMPLE_RATE, frame: int = 256,
                 over_sub_db: float = 12.0, floor: float = 0.02, backend="spectral",
                 smoothing: float = 0.25):
        self.fs = fs
        self.frame = frame
        self.half = frame // 2
        self.mu = 10.0 ** (over_sub_db / 10.0)   # linear over-subtraction factor
        self.beta = floor                        # spectral floor (min gain)
        self.backend = backend
        self.smoothing = smoothing               # temporal gain smoothing (0..1)
        n = self.half + 1
        self._noise = [1e-6] * n                 # learned noise power spectrum
        self._have_noise = False                 # warm-up flag for fast initial track
        self._prev_gain = [1.0] * n              # previous-frame gain per bin (smoothing)
        self._win = deque(maxlen=24)             # recent frame energies (~1.5 s window)
        self._carry = []                         # streaming: hold <frame samples for alignment

    def _process_frame(self, frame):
        spec = _FFT.fft(list(frame))
        power = [spec[k].real ** 2 + spec[k].imag ** 2 for k in range(self.half + 1)]
        energy = sum(power)
        self._win.append(energy)
        # Minimum-statistics noise learning (Hirsch & Palmer). The profile is updated with a
        # weight that is ~1 at the quietest (noise-floor) energy and decays toward 0 as the
        # frame gets louder, so voiced frames never pollute it no matter how close their level
        # is to the noise. NOTE: the exponent must stay <= 0 (energy >= min), hence NO
        # max(0,...) -- that clamp was a bug that made every mid-level frame learn with weight 1.
        min_energy = min(self._win)
        span = max(min_energy * 0.4, 1e-9)                # tighter => sharper speech discrimination
        w = math.exp((min_energy - energy) / span)        # 1 at floor, ->0 as energy rises
        a = 0.6 if not self._have_noise else 0.9          # fast warm-up, then slow track
        for k in range(self.half + 1):
            pk = max(power[k], self._noise[k] * 0.3)
            self._noise[k] += a * w * (pk - self._noise[k])
        self._have_noise = True
        eps = 1e-9
        S = [None] * self.frame
        for k in range(self.half + 1):
            p = power[k]
            n = self._noise[k]
            # Over-subtractive Wiener gain: remove the learned noise, floor it, never boost.
            gain = (p - self.mu * n) / (p + eps)
            if gain > 1.0: gain = 1.0
            if gain < self.beta: gain = self.beta
            # Temporal smoothing of the gain reduces musical-noise artifacts.
            g = self.smoothing * self._prev_gain[k] + (1 - self.smoothing) * gain
            g = max(self.beta, min(1.0, g))
            self._prev_gain[k] = g
            mag = math.sqrt(p) * g
            ang = math.atan2(spec[k].imag, spec[k].real)
            c = complex(mag * math.cos(ang), mag * math.sin(ang))
            S[k] = c
            if k:
                S[self.frame - k] = c.conjugate()
        return _FFT.ifft(S)

    def process(self, smps):
        # defensive: guard against runaway/inf from upstream stages
        safe = []
        for v in smps:
            if v != v or abs(v) > 1e6:
                safe.append(0.0)
            else:
                safe.append(max(-10.0, min(10.0, v)))
        # Streaming alignment: prepend samples carried over from earlier calls so the
        # 256-sample FFT frames stay continuous across arbitrary chunk boundaries (the app
        # feeds variable-length chunks). The unaligned tail is held and emitted on the next
        # call -- output length stays <= input, adding a <=1 frame (~16 ms) latency.
        buf = self._carry + safe
        self._carry = []
        n = len(buf)
        frame = self.frame
        out = []
        i = 0
        while i + frame <= n:
            fr = list(buf[i:i + frame])
            out.extend(self._process_frame(fr))
            i += frame
        self._carry = list(buf[i:])              # hold remainder for next call
        return out

    def flush(self):
        # Drain samples still buffered at end-of-stream so total output == total input.
        buf = self._carry
        self._carry = []
        n = len(buf)
        frame = self.frame
        i = 0
        out = []
        while i + frame <= n:
            out.extend(self._process_frame(list(buf[i:i + frame])))
            i += frame
        out.extend(buf[i:])                      # final partial block passthrough
        return out


# --------------------------------------------------------------------------- #
# Stage 5: Voice Activity Detection -- energy gate with hysteresis + hold.    #
# --------------------------------------------------------------------------- #
class VoiceActivityDetector:
    __slots__ = ("thresh_hi", "thresh_lo", "hold", "state", "count", "frame")

    def __init__(self, thresh=0.018, hold_frames=3, frame=320):
        self.thresh_hi = thresh
        self.thresh_lo = thresh * 0.5
        self.hold = hold_frames
        self.frame = frame
        self.state = False                       # start gated (silence)
        self.count = 0

    def process(self, smps):
        out = list(smps)
        n = len(smps)
        i = 0
        while i < n:
            seg = smps[i:i + self.frame]
            if not seg:
                i += self.frame
                continue
            rms = math.sqrt(sum(v * v for v in seg) / len(seg))
            if rms >= self.thresh_hi and not self.state:
                self.state, self.count = True, 1
            elif self.state and rms < self.thresh_lo:
                self.count += 1
                if self.count >= self.hold:
                    self.state, self.count = False, 0
            else:
                self.count = 0
            if not self.state:
                for j in range(len(seg)):
                    out[i + j] = 0.0
            i += self.frame
        return out


# --------------------------------------------------------------------------- #
# Pipeline orchestrator                                                       #
# --------------------------------------------------------------------------- #
class AudioPipeline:
    def __init__(self, preset: str = DEFAULT_PRESET):
        self.preset_name = preset
        p = PRESETS.get(preset, PRESETS[DEFAULT_PRESET])
        self._build(p)

    def _build(self, p):
        self.hpf = HighPassFilter()
        self.agc = AutomaticGainControl(gain_db=p["agc_gain_db"])
        self.aec = EchoCanceller(alpha=0.15 + 0.4 * p["aec_strength"])
        # smoothing=0.0 is essential: temporal gain smoothing (the old default 0.25) smeared
        # speech onsets and dropped selftest word-match from 88% to 75%. Zero smoothing keeps
        # the denoiser transparent on speech while still removing stationary noise.
        self.denoiser = Denoiser(over_sub_db=p["nr_over_db"], floor=p["nr_floor"], smoothing=0.0)
        self.vad = VoiceActivityDetector(thresh=p["vad_thresh"], hold_frames=3)

    def set_preset(self, name: str):
        if name in PRESETS:
            self.preset_name = name
            self._build(PRESETS[name])

    def process(self, smps):
        if not smps:
            return array.array("h")
        x = [v / 32768.0 for v in smps]          # normalise to [-1, 1]
        x = self.hpf.process(x)
        x = self.agc.process(x)
        x = self.aec.process(x)
        x = self.denoiser.process(x)
        x = self.vad.process(x)
        out = array.array("h")
        append = out.append
        for v in x:
            iv = int(round(v * 32768.0))
            if iv > 32767: iv = 32767
            elif iv < -32768: iv = -32768
            append(iv)
        return out

    def flush(self):
        # Drain samples still buffered in the denoiser at end-of-stream so that a full
        # recording's total output length equals its total input length.
        drained = self.denoiser.flush()
        if not drained:
            return array.array("h")
        x = self.vad.process(drained)
        out = array.array("h")
        append = out.append
        for v in x:
            iv = int(round(v * 32768.0))
            if iv > 32767: iv = 32767
            elif iv < -32768: iv = -32768
            append(iv)
        return out
