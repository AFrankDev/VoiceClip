
import cmath
import math

SAMPLE_RATE = 16000
FFT_SIZE = 1024
N_BANDS = 36
LOW_HZ = 60.0
HIGH_HZ = 6000.0

def _fft(samples: list[float]) -> list[complex]:
    n = len(samples)
    if n & (n - 1):
        raise ValueError("FFT size must be a power of two")
    data = [complex(s, 0.0) for s in samples]

    j = 0
    for i in range(1, n):
        bit = n >> 1
        while j & bit:
            j ^= bit
            bit >>= 1
        j |= bit
        if i < j:
            data[i], data[j] = data[j], data[i]

    length = 2
    while length <= n:
        ang = -2.0 * math.pi / length
        wl = cmath.rect(1.0, ang)
        for start in range(0, n, length):
            w = 1.0 + 0.0j
            half = length // 2
            for k in range(start, start + half):
                u = data[k]
                v = data[k + half] * w
                data[k] = u + v
                data[k + half] = u - v
                w *= wl
        length <<= 1
    return data

class SpectrumAnalyzer:

    def __init__(self, n_bands: int = N_BANDS):
        self.n_bands = n_bands
        self._buf: list[float] = []
        self._edges = self._band_edges()

        self._envelope = 1e-6

        self._smooth = [0.0] * n_bands

    def _band_edges(self) -> list[int]:
        edges = []
        lo = math.log10(LOW_HZ)
        hi = math.log10(HIGH_HZ)
        for i in range(self.n_bands + 1):
            hz = 10 ** (lo + (hi - lo) * i / self.n_bands)
            bin_idx = int(hz * FFT_SIZE / SAMPLE_RATE)
            edges.append(min(max(bin_idx, 1), FFT_SIZE // 2))

        for i in range(1, len(edges)):
            if edges[i] <= edges[i - 1]:
                edges[i] = edges[i - 1] + 1
        return edges

    def push(self, int16_samples) -> list[float] | None:
        for s in int16_samples:
            self._buf.append(s / 32768.0)
        if len(self._buf) > FFT_SIZE:
            self._buf = self._buf[-FFT_SIZE:]
        if len(self._buf) < FFT_SIZE // 2:
            return None

        mean_sq = sum(v * v for v in self._buf) / len(self._buf)
        rms = math.sqrt(mean_sq)
        if rms < 0.004:
            self._envelope = max(self._envelope * 0.85, 1e-6)
            for i in range(self.n_bands):
                self._smooth[i] *= 0.5
            return [0.0] * self.n_bands

        windowed = list(self._buf) + [0.0] * (FFT_SIZE - len(self._buf))
        spec = _fft(windowed)
        mags = [abs(spec[i]) for i in range(FFT_SIZE // 2)]

        bands = []
        peak = 0.0
        for i in range(self.n_bands):
            seg = mags[self._edges[i] : self._edges[i + 1]]
            m = max(seg) if seg else 0.0
            bands.append(m)
            peak = max(peak, m)

        self._envelope = max(peak, self._envelope * 0.97)
        gain = min(1.0 / max(self._envelope, 1e-6), 20.0)

        energy = math.sqrt(min(1.0, rms / 0.08))

        out = []
        for i, m in enumerate(bands):
            v = m * gain

            v = math.sqrt(min(v, 1.0)) * (0.30 + 0.70 * energy)

            s = self._smooth[i] + 0.65 * (v - self._smooth[i])
            self._smooth[i] = s
            out.append(s)
        return out
