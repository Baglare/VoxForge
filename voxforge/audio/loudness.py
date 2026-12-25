"""ITU-R BS.1770-4 integrated loudness (LUFS) and 4x oversampled true peak (dBTP).

Needs numpy + scipy (already part of the main environment). Nothing here changes audio.
"""

from __future__ import annotations

import math

import numpy as np
from scipy import signal

BLOCK_SECONDS = 0.4
STEP_SECONDS = 0.1
ABSOLUTE_GATE = -70.0
RELATIVE_GATE = -10.0


def _k_weighting(rate: int) -> list[tuple[np.ndarray, np.ndarray]]:
    """High shelf + high pass of BS.1770, re-derived for any sample rate."""
    def shelf() -> tuple[np.ndarray, np.ndarray]:
        f0, gain, q = 1681.974450955533, 3.999843853973347, 0.7071752369554196
        k = math.tan(math.pi * f0 / rate)
        vh = 10 ** (gain / 20)
        vb = vh**0.4996667741545416
        a0 = 1 + k / q + k * k
        return (
            np.array([(vh + vb * k / q + k * k) / a0, 2 * (k * k - vh) / a0, (vh - vb * k / q + k * k) / a0]),
            np.array([1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0]),
        )

    def high_pass() -> tuple[np.ndarray, np.ndarray]:
        f0, q = 38.13547087602444, 0.5003270373238773
        k = math.tan(math.pi * f0 / rate)
        a0 = 1 + k / q + k * k
        return np.array([1.0, -2.0, 1.0]), np.array([1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0])

    return [shelf(), high_pass()]


def integrated_lufs(samples: np.ndarray, rate: int) -> float | None:
    """``samples``: float array, ``(n,)`` or ``(n, channels)``. ``None`` when too short or silent."""
    data = np.asarray(samples, dtype=np.float64)
    if data.ndim == 1:
        data = data[:, None]
    block, step = int(BLOCK_SECONDS * rate), int(STEP_SECONDS * rate)
    if len(data) < block or step <= 0:
        return None
    for b, a in _k_weighting(rate):
        data = signal.lfilter(b, a, data, axis=0)
    energy = np.concatenate([np.zeros((1, data.shape[1])), np.cumsum(data * data, axis=0)])
    starts = np.arange(0, len(data) - block + 1, step)
    power = ((energy[starts + block] - energy[starts]) / block).sum(axis=1)
    loudness = -0.691 + 10 * np.log10(np.maximum(power, 1e-12))
    gated = power[loudness > ABSOLUTE_GATE]
    if not len(gated):
        return None
    threshold = -0.691 + 10 * math.log10(gated.mean()) + RELATIVE_GATE
    final = power[(loudness > ABSOLUTE_GATE) & (loudness > threshold)]
    return round(-0.691 + 10 * math.log10(final.mean()), 2) if len(final) else None


def true_peak_dbtp(samples: np.ndarray) -> float | None:
    data = np.asarray(samples, dtype=np.float64)
    if not data.size:
        return None
    peak = max(float(np.abs(data).max()), float(np.abs(signal.resample_poly(data, 4, 1, axis=0)).max()))
    return round(20 * math.log10(peak), 2) if peak > 0 else None
