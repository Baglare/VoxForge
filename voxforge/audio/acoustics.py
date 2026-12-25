"""Plain acoustic measurements shared by the reference inspector and the continuity check (VF-033).

numpy/scipy only, on a copy in memory. Every function returns ``None`` where the audio is too
short or too quiet to say anything; callers show that as "ölçülemedi", never as a pass.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy import signal

from voxforge.audio.effects import read_mono, to_rate
from voxforge.audio.loudness import integrated_lufs, true_peak_dbtp
from voxforge.text.languages import syllable_count

ACOUSTICS_VERSION = "ac-1"
RATE = 16000
FRAME = RATE // 50  # 20 ms
HOP = RATE // 100  # 10 ms
F0_LOW, F0_HIGH = 65.0, 420.0
SPEECH_BELOW_PEAK_DB = 35.0
MIN_VOICED_SECONDS = 1.0  # kısa ünlemlerde perde ve hız güvenilmez


def frame_levels(x: np.ndarray, size: int = FRAME) -> np.ndarray:
    count = len(x) // size
    if not count:
        return np.array([])
    return 10 * np.log10(np.mean(x[: count * size].reshape(count, size) ** 2, axis=1) + 1e-12)


def speech_frames(levels: np.ndarray) -> np.ndarray:
    """Frames that carry speech: near the loud part and clearly above the recording's own floor."""
    if not len(levels) or levels.max() < -55:
        return np.zeros(len(levels), dtype=bool)
    top, floor = np.percentile(levels, 95), np.percentile(levels, 10)
    limit = max(top - SPEECH_BELOW_PEAK_DB, min(floor + 9, top - 12))
    mask = levels > limit
    # tek çerçevelik boşluklar ve tıklar konuşma sınırı değildir
    return np.convolve(np.pad(mask.astype(float), 1, mode="edge"), np.ones(3), mode="valid") >= 2


def runs(mask: np.ndarray, value: bool = True) -> list[tuple[int, int]]:
    edges = np.flatnonzero(np.diff(np.concatenate([[0], (mask == value).astype(int), [0]])))
    return [(int(a), int(b)) for a, b in zip(edges[::2], edges[1::2])]


def track_f0(x: np.ndarray) -> np.ndarray:
    """Pitch in Hz every 10 ms (NaN = unvoiced), autocorrelation on 40 ms windows at 16 kHz."""
    size = RATE // 25
    count = 1 + (len(x) - size) // HOP if len(x) >= size else 0
    if count <= 0:
        return np.array([])
    frames = np.lib.stride_tricks.sliding_window_view(x, size)[::HOP][:count] * np.hanning(size)
    frames = frames - frames.mean(axis=1, keepdims=True)
    energy = np.sum(frames**2, axis=1)
    spectrum = np.fft.rfft(frames, 2 * size, axis=1)
    corr = np.fft.irfft(np.abs(spectrum) ** 2, axis=1)[:, :size]
    window = np.fft.irfft(np.abs(np.fft.rfft(np.hanning(size), 2 * size)) ** 2)[:size]
    corr = corr / np.maximum(corr[:, :1], 1e-9) / np.maximum(window / window[0], 1e-3)
    low, high = int(RATE / F0_HIGH), int(RATE / F0_LOW)
    part = corr[:, low : high + 1]
    best = part.max(axis=1)
    peak = (part[:, 1:-1] > part[:, :-2]) & (part[:, 1:-1] >= part[:, 2:]) & (part[:, 1:-1] >= 0.88 * best[:, None])
    lag = np.where(peak.any(axis=1), peak.argmax(axis=1) + 1, part.argmax(axis=1)) + low  # ilk güçlü tepe: oktav hatası azalır
    f0 = RATE / lag.astype(float)
    voiced = (best > 0.5) & (energy > energy.max(initial=0.0) * 10 ** (-3.5))
    f0[~voiced] = np.nan
    return f0


def _semitones(ratio: float) -> float:
    return 12 * math.log2(ratio)


def spectrum_of(x: np.ndarray, rate: int, size: int = 4096) -> tuple[np.ndarray, np.ndarray]:
    """Mean power spectrum in dB."""
    frequency, power = signal.welch(x, rate, nperseg=min(size, len(x)))
    return frequency, 10 * np.log10(power + 1e-16)


def line_metrics(path: Path, spoken: str, language: str) -> dict[str, Any]:
    """Level, pitch, pace, pauses and colour of one spoken line."""
    samples, rate, _ = read_mono(path)
    x = to_rate(samples, rate, RATE)
    levels = frame_levels(x)
    mask = speech_frames(levels)
    voiced_seconds = float(mask.sum()) * FRAME / RATE
    result: dict[str, Any] = {
        "version": ACOUSTICS_VERSION, "duration": round(len(samples) / rate, 3), "speech_seconds": round(voiced_seconds, 2), "lufs": integrated_lufs(samples, rate),
        "f0": None, "f0_range": None, "rate": None, "pause_share": None, "centroid": None, "reliable": voiced_seconds >= MIN_VOICED_SECONDS,
    }
    if not mask.any():
        return result
    found = runs(mask)
    inner = np.zeros(len(mask), dtype=bool)
    inner[found[0][0] : found[-1][1]] = True
    result["pause_share"] = round(1 - float(mask.sum()) / float(inner.sum()), 3)
    result["rate"] = round(syllable_count(spoken, language) / voiced_seconds, 2) if voiced_seconds > 0.3 else None
    f0 = track_f0(x)
    pitch = f0[~np.isnan(f0)]
    if len(pitch) >= 30:
        result["f0"] = round(float(np.median(pitch)), 1)
        result["f0_range"] = round(_semitones(float(np.percentile(pitch, 90) / np.percentile(pitch, 10))), 2)
    speech = x[: len(mask) * FRAME].reshape(len(mask), FRAME)[mask].ravel()
    if len(speech) >= 2048:
        frequency, level = spectrum_of(speech, RATE, 1024)
        band = (frequency >= 100) & (frequency <= 7500)
        power = 10 ** (level[band] / 10)
        result["centroid"] = round(float(np.sum(frequency[band] * power) / np.sum(power)), 1)
    return result


# ---- reference recordings ------------------------------------------------------------------------
def _bandwidth(speech: np.ndarray, rate: int) -> tuple[int | None, bool]:
    """``(highest useful frequency, sudden cliff)``; a cliff is typical of lossy formats and upsampling."""
    if len(speech) < 8192:
        return None, False
    frequency, level = spectrum_of(speech, rate)
    smooth = np.convolve(np.pad(level, 6, mode="edge"), np.ones(13) / 13, mode="valid")
    useful = np.flatnonzero(smooth > smooth.max() - 62)
    if not len(useful):
        return None, False
    edge = int(useful[-1])
    step = max(1, int(700 / (frequency[1] - frequency[0])))
    after = smooth[min(len(smooth) - 1, edge + step)]
    cliff = frequency[edge] < rate / 2 * 0.94 and smooth[max(0, edge - step)] - after > 18
    return int(round(float(frequency[edge]), -1)), bool(cliff)


def _decay_ms(levels: np.ndarray, mask: np.ndarray, floor: float) -> float | None:
    """Median time a word end needs to fall 20 dB. Needs three clear ends."""
    times = []
    for start, end in runs(mask):
        if end - start < 8 or end + 25 > len(levels):
            continue
        top = float(np.median(levels[max(start, end - 10) : end]))
        if top - floor < 26:
            continue
        below = np.flatnonzero(levels[end - 5 : end + 25] < top - 20)
        times.append(float(below[0]) * 20 if len(below) else 600.0)
    return round(float(np.median(times)), 0) if len(times) >= 3 else None


def reference_metrics(samples: np.ndarray, rate: int) -> dict[str, Any]:
    """Everything the inspector reports about a recording, measured on this audio only."""
    peak = float(np.abs(samples).max(initial=0.0))
    size = rate // 50
    levels = frame_levels(samples, size)
    mask = speech_frames(levels)
    duration = len(samples) / rate
    clipped = np.abs(samples) >= max(0.985, peak * 0.9995) if peak > 0.9 else np.zeros(len(samples), dtype=bool)
    clipped_runs = [end - start for start, end in runs(clipped) if end - start >= 3]
    metrics: dict[str, Any] = {
        "duration": round(duration, 2), "sample_rate": rate, "speech_seconds": round(float(mask.sum()) * 0.02, 2), "coverage": round(float(mask.mean()), 3) if len(mask) else 0.0,
        "peak_dbfs": round(20 * math.log10(peak), 1) if peak > 0 else None, "true_peak_dbtp": true_peak_dbtp(samples), "lufs": integrated_lufs(samples, rate), "clipped_samples": int(sum(clipped_runs)),
        "dc_offset": round(float(samples.mean()), 4) if len(samples) else 0.0, "noise_dbfs": None, "snr_db": None, "dynamic_db": None, "longest_silence": None, "leading_silence": None, "trailing_silence": None,
        "bandwidth_hz": None, "sharp_cutoff": False, "decay_ms": None, "hum_hz": None, "f0": None, "f0_range": None,
    }
    if not mask.any():
        return metrics
    quiet = levels[~mask]
    floor = float(np.percentile(quiet, 40)) if len(quiet) >= 10 else None
    speech = levels[mask]
    found = runs(mask)
    gaps = [(b[0] - a[1]) * 0.02 for a, b in zip(found, found[1:])]
    metrics |= {
        "leading_silence": round(found[0][0] * 0.02, 2), "trailing_silence": round(max(0.0, duration - found[-1][1] * 0.02), 2), "longest_silence": round(max(gaps, default=0.0), 2),
        "dynamic_db": round(float(np.percentile(speech, 95) - np.percentile(speech, 10)), 1),
    }
    if floor is not None:
        metrics |= {"noise_dbfs": round(floor, 1), "snr_db": round(float(10 * np.log10(np.mean(10 ** (speech / 10)))) - floor, 1), "decay_ms": _decay_ms(levels, mask, floor)}
    voice = samples[: len(mask) * size].reshape(len(mask), size)
    metrics["bandwidth_hz"], metrics["sharp_cutoff"] = _bandwidth(voice[mask].ravel(), rate)
    background = voice[~mask].ravel()
    if len(background) >= rate // 2:
        frequency, level = signal.welch(background, rate, nperseg=min(rate, len(background)))
        for hum in (50, 60):
            at = level[(frequency >= hum - 2) & (frequency <= hum + 2)]
            around = level[((frequency >= hum - 18) & (frequency <= hum - 6)) | ((frequency >= hum + 6) & (frequency <= hum + 18))]
            if len(at) and len(around) and at.max() > 1e-11 and at.max() > 60 * np.median(around):
                metrics["hum_hz"] = hum
    f0 = track_f0(to_rate(samples, rate, RATE))
    pitch = f0[~np.isnan(f0)]
    if len(pitch) >= 50:
        metrics["f0"] = round(float(np.median(pitch)), 1)
        metrics["f0_range"] = round(_semitones(float(np.percentile(pitch, 90) / np.percentile(pitch, 10))), 2)
    return metrics


def colour_change_db(before: np.ndarray, after: np.ndarray, rate: int) -> float | None:
    """Mean difference of the two speech spectra (100 Hz–8 kHz) after matching their level."""
    if min(len(before), len(after)) < 8192:
        return None
    frequency, one = spectrum_of(before, rate)
    _, two = spectrum_of(after, rate)
    band = (frequency >= 100) & (frequency <= min(8000, rate / 2 * 0.95))
    difference = two[band] - one[band]
    return round(float(np.mean(np.abs(difference - np.median(difference)))), 2)
