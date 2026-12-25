"""Device sound for game lines (VF-027): deterministic DSP on a COPY of the clean take.

A chain is a list of steps such as ``{"op": "bandpass", "low": 300, "high": 3400}``. The
same source, chain and version always give the same samples (noise and reverb are seeded from
them), so changing a preset rebuilds only the derived file. Nothing here gates or cuts speech:
the output is never shorter than the source, and ``speech_kept`` reports how much of the
speech is still audible afterwards.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import wave
from pathlib import Path
from typing import Any, Callable

import numpy as np
from scipy import signal

from voxforge.audio.loudness import integrated_lufs, true_peak_dbtp

EFFECTS_VERSION = "fx-1"
RATE = 48000
CEILING_DB = -1.0
MAX_STEPS = 12
HOP = RATE // 1000  # 1 ms

Samples = np.ndarray
_Op = Callable[..., Samples]


def _db(value: float) -> float:
    return 10.0 ** (value / 20.0)


def _filter(x: Samples, kind: str, frequency: Any, order: int) -> Samples:
    return signal.sosfilt(signal.butter(order, frequency, kind, fs=RATE, output="sos"), x)


def _highpass(x, rng, hz, order):
    return _filter(x, "highpass", hz, int(order))


def _lowpass(x, rng, hz, order):
    return _filter(x, "lowpass", hz, int(order))


def _bandpass(x, rng, low, high, order):
    if high <= low * 1.2:
        raise ValueError("Bant geçiren filtrede üst sınır alt sınırdan belirgin yüksek olmalı.")
    return _filter(x, "bandpass", (low, high), int(order))


def _eq(x, rng, hz, gain_db, q):
    a, w = _db(gain_db / 2), 2 * math.pi * hz / RATE
    alpha, c = math.sin(w) / (2 * q), math.cos(w)
    b = np.array([1 + alpha * a, -2 * c, 1 - alpha * a])
    d = np.array([1 + alpha / a, -2 * c, 1 - alpha / a])
    return signal.lfilter(b / d[0], d / d[0], x)


def _hops(x: Samples, reduce: Callable[..., Any]) -> Samples:
    padded = np.pad(x, (0, -len(x) % HOP))
    return reduce(padded.reshape(-1, HOP), axis=1)


def _spread(gains: Samples, length: int) -> Samples:
    centres = np.arange(len(gains)) * HOP + HOP / 2
    return np.interp(np.arange(length), centres, gains)


def _ballistics(wanted: Samples, attack_ms: float, release_ms: float) -> Samples:
    attack, release = math.exp(-1 / attack_ms), math.exp(-1 / release_ms)
    state, smooth = 0.0, np.empty_like(wanted)
    for index, value in enumerate(wanted):  # 1 ms adım; dakikalık seste ~60 bin tur
        factor = attack if value > state else release
        state = factor * state + (1 - factor) * value
        smooth[index] = state
    return smooth


def compress_reduction(x: Samples, threshold_db: float, ratio: float, attack_ms: float, release_ms: float, **_: float) -> Samples:
    """Gain reduction in dB for every millisecond."""
    level = 10 * np.log10(_hops(x * x, np.mean) + 1e-12)
    return _ballistics(np.maximum(0.0, level - threshold_db) * (1 - 1 / ratio), attack_ms, release_ms)


def _compress(x, rng, threshold_db, ratio, attack_ms, release_ms, makeup_db):
    return x * 10 ** ((makeup_db - _spread(compress_reduction(x, threshold_db, ratio, attack_ms, release_ms), len(x))) / 20)


def deess_reduction(x: Samples, hz: float, threshold_db: float, max_db: float) -> tuple[Samples, Samples]:
    """``(sibilant band, reduction in dB per ms)``: only what stands out against the whole signal is lowered."""
    band = signal.sosfiltfilt(signal.butter(2, hz, "highpass", fs=RATE, output="sos"), x) if len(x) > 64 else np.zeros_like(x)
    over = 10 * np.log10((_hops(band * band, np.mean) + 1e-12) / (_hops(x * x, np.mean) + 1e-9)) - threshold_db
    return band, _ballistics(np.clip(over, 0.0, max_db), 2.0, 40.0)


def _deess(x, rng, hz, threshold_db, max_db):
    band, reduction = deess_reduction(x, hz, threshold_db, max_db)
    return x - band * (1 - 10 ** (-_spread(reduction, len(x)) / 20))


def _denoise(x, rng, amount, max_db):
    """Lowers the steady background by at most ``max_db``; breaths and word ends stay audible."""
    size = 2048
    if len(x) < size * 4:
        return x
    _, _, spectrum = signal.stft(x, RATE, nperseg=size, noverlap=size * 3 // 4)
    power = np.abs(spectrum) ** 2
    noise = np.percentile(power, 10, axis=1, keepdims=True) * 2.0
    gain = np.clip(1 - amount * noise / np.maximum(power, 1e-14), _db(-max_db), 1.0)
    kernel = np.ones((3, 5)) / 15  # tek tek öten frekanslar ("müzikal gürültü") yumuşar
    gain = signal.convolve2d(gain, kernel, mode="same", boundary="symm")
    _, out = signal.istft(spectrum * gain, RATE, nperseg=size, noverlap=size * 3 // 4)
    return np.pad(out, (0, max(0, len(x) - len(out))))[: len(x)]


def _level(x, rng, lufs, amount, max_db):
    """One gain for the whole line. ``amount`` below 1 keeps part of the quiet/loud difference between lines."""
    measured = integrated_lufs(x, RATE)
    return x if measured is None else x * _db(max(-max_db, min(max_db, (lufs - measured) * amount)))


def _drive(x, rng, drive_db, mix):
    gain = _db(drive_db)
    shaped = np.tanh(gain * signal.resample_poly(x, 4, 1)) / math.tanh(gain)  # 4x: katlanma tınısı azalır
    return (1 - mix) * x + mix * signal.resample_poly(shaped, 1, 4)[: len(x)]


def _crush(x, rng, bits, hold):
    step, hold = 2.0 ** (1 - int(bits)), int(hold)
    held = np.repeat(x[::hold], hold)[: len(x)]
    return np.round(held / step) * step


def _noise(x, rng, level_db, low, high):
    """Steady line noise, ``level_db`` below the speech level."""
    level = _hops(x * x, np.mean)
    loud = level[level > level.max(initial=0.0) * 1e-3]
    if not loud.size:
        return x
    noise = _filter(rng.standard_normal(len(x)), "bandpass", (low, high), 2)
    return x + noise * math.sqrt(float(loud.mean())) * _db(level_db) / (float(noise.std()) or 1.0)


def _reverb(x, rng, seconds, wet_db, predelay_ms, damping_hz):
    count = int(seconds * RATE)
    tail = rng.standard_normal(count) * np.exp(-6.9 * np.arange(count) / count)
    impulse = np.concatenate([np.zeros(int(predelay_ms * HOP)), _filter(tail, "lowpass", damping_hz, 1)])
    impulse /= math.sqrt(float(np.sum(impulse**2))) or 1.0
    wet = signal.fftconvolve(x, impulse) * _db(wet_db)
    wet[: len(x)] += x
    return wet


def _echo(x, rng, delay_ms, level_db, repeats):
    delay, repeats = int(delay_ms * HOP), int(repeats)
    out = np.concatenate([x, np.zeros(delay * repeats)])
    for index in range(1, repeats + 1):
        out[index * delay : index * delay + len(x)] += x * _db(level_db * index)
    return out


def _gain(x, rng, db):
    return x * _db(db)


# op -> (function, {parameter: (min, max, default)})
OPS: dict[str, tuple[_Op, dict[str, tuple[float, float, float]]]] = {
    "highpass": (_highpass, {"hz": (20, 8000, 120), "order": (1, 6, 2)}),
    "lowpass": (_lowpass, {"hz": (200, 20000, 8000), "order": (1, 6, 2)}),
    "bandpass": (_bandpass, {"low": (20, 8000, 300), "high": (200, 20000, 3400), "order": (1, 4, 2)}),
    "eq": (_eq, {"hz": (40, 18000, 1500), "gain_db": (-18, 18, 3), "q": (0.2, 10, 1)}),
    "compress": (_compress, {"threshold_db": (-60, 0, -24), "ratio": (1, 20, 4), "attack_ms": (1, 100, 5), "release_ms": (10, 1000, 120), "makeup_db": (0, 24, 6)}),
    "drive": (_drive, {"drive_db": (0, 36, 12), "mix": (0, 1, 1)}),
    "crush": (_crush, {"bits": (4, 16, 8), "hold": (1, 12, 4)}),
    "noise": (_noise, {"level_db": (-70, -12, -34), "low": (20, 8000, 300), "high": (200, 20000, 3400)}),
    "reverb": (_reverb, {"seconds": (0.05, 6, 0.6), "wet_db": (-40, 0, -14), "predelay_ms": (0, 200, 12), "damping_hz": (300, 18000, 5000)}),
    "echo": (_echo, {"delay_ms": (20, 1000, 180), "level_db": (-40, -3, -12), "repeats": (1, 6, 2)}),
    "gain": (_gain, {"db": (-36, 24, 0)}),
    "deess": (_deess, {"hz": (3000, 11000, 6000), "threshold_db": (-24, 0, -7), "max_db": (0, 12, 5)}),
    "denoise": (_denoise, {"amount": (0, 2, 1), "max_db": (0, 24, 8)}),
    "level": (_level, {"lufs": (-36, -10, -18), "amount": (0, 1, 1), "max_db": (0, 24, 12)}),
}

DEVICE_PRESETS: dict[str, dict[str, Any]] = {
    "clean": {"label": "Temiz", "chain": []},
    "radio": {"label": "Telsiz", "chain": [
        {"op": "bandpass", "low": 420, "high": 3000, "order": 3}, {"op": "compress", "threshold_db": -30, "ratio": 8, "makeup_db": 10},
        {"op": "drive", "drive_db": 14, "mix": 0.8}, {"op": "noise", "level_db": -26, "low": 500, "high": 3000}, {"op": "lowpass", "hz": 3400, "order": 2}]},
    "old_switchboard": {"label": "Eski santral", "chain": [
        {"op": "bandpass", "low": 350, "high": 2400, "order": 2}, {"op": "eq", "hz": 950, "gain_db": 7, "q": 1.4},
        {"op": "drive", "drive_db": 9, "mix": 0.7}, {"op": "noise", "level_db": -28, "low": 100, "high": 2400}, {"op": "reverb", "seconds": 0.12, "wet_db": -18, "damping_hz": 2500}]},
    "megaphone": {"label": "Megafon", "chain": [
        {"op": "bandpass", "low": 550, "high": 4200, "order": 2}, {"op": "eq", "hz": 1900, "gain_db": 9, "q": 1.8},
        {"op": "compress", "threshold_db": -28, "ratio": 6, "makeup_db": 9}, {"op": "drive", "drive_db": 18, "mix": 0.9}, {"op": "echo", "delay_ms": 95, "level_db": -20, "repeats": 1}]},
    "phone": {"label": "Telefon", "chain": [
        {"op": "bandpass", "low": 300, "high": 3400, "order": 4}, {"op": "compress", "threshold_db": -26, "ratio": 4, "makeup_db": 6}, {"op": "crush", "bits": 11, "hold": 6}, {"op": "lowpass", "hz": 3600, "order": 4}]},
    "pa": {"label": "Anons", "chain": [
        {"op": "highpass", "hz": 260, "order": 2}, {"op": "lowpass", "hz": 6500, "order": 2}, {"op": "compress", "threshold_db": -26, "ratio": 5, "makeup_db": 7},
        {"op": "echo", "delay_ms": 170, "level_db": -14, "repeats": 2}, {"op": "reverb", "seconds": 1.8, "wet_db": -13, "predelay_ms": 35, "damping_hz": 3500}]},
    "terminal": {"label": "Terminal", "chain": [
        {"op": "bandpass", "low": 180, "high": 5500, "order": 2}, {"op": "crush", "bits": 7, "hold": 5}, {"op": "eq", "hz": 2400, "gain_db": 5, "q": 2},
        {"op": "echo", "delay_ms": 28, "level_db": -9, "repeats": 2}]},
    "room": {"label": "Oda yankısı", "chain": [{"op": "highpass", "hz": 90, "order": 1}, {"op": "reverb", "seconds": 0.7, "wet_db": -13, "predelay_ms": 10, "damping_hz": 6000}]},
    "distant": {"label": "Uzaktan", "chain": [
        {"op": "highpass", "hz": 220, "order": 1}, {"op": "lowpass", "hz": 3800, "order": 1}, {"op": "gain", "db": -8}, {"op": "reverb", "seconds": 1.4, "wet_db": -5, "predelay_ms": 28, "damping_hz": 3200}]},
}


def validate_chain(chain: Any) -> list[dict[str, Any]]:
    """Known steps with numbers inside their range; anything else is refused."""
    if not isinstance(chain, list) or len(chain) > MAX_STEPS:
        raise ValueError(f"Efekt zinciri en fazla {MAX_STEPS} adımlık bir liste olmalı.")
    checked = []
    for number, step in enumerate(chain, start=1):
        if not isinstance(step, dict) or step.get("op") not in OPS:
            raise ValueError(f"Efekt adımı {number}: bilinmeyen işlem.")
        limits = OPS[step["op"]][1]
        unknown = set(step) - {"op", *limits}
        if unknown:
            raise ValueError(f"Efekt adımı {number}: bilinmeyen ayar {', '.join(sorted(unknown))}.")
        values: dict[str, Any] = {"op": step["op"]}
        for name, (low, high, default) in limits.items():
            value = step.get(name, default)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
                raise ValueError(f"Efekt adımı {number}: {name} {low:g} ile {high:g} arasında olmalı.")
            values[name] = value
        checked.append(values)
    return checked


def chain_hash(chain: list[dict[str, Any]]) -> str:
    canonical = json.dumps([EFFECTS_VERSION, CEILING_DB, validate_chain(chain)], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def limit(x: Samples, ceiling_db: float = CEILING_DB) -> Samples:
    """Look-ahead limiter on the 4x oversampled peak; quiet audio passes unchanged."""
    ceiling = _db(ceiling_db)
    peaks = np.abs(signal.resample_poly(x, 4, 1)).reshape(-1, 4).max(axis=1)[: len(x)] if len(x) else x
    if not len(x) or peaks.max() <= ceiling:
        return x
    wanted = np.minimum(1.0, ceiling / np.maximum(_hops(peaks, np.max), 1e-9))
    window = 7  # ±3 ms: kazanç tepeden önce iner
    held = np.min(np.lib.stride_tricks.sliding_window_view(np.pad(wanted, window // 2 + 1, mode="edge"), window), axis=1)
    smooth = np.convolve(np.pad(held, 1, mode="edge"), np.ones(3) / 3, mode="same")[2:-2]
    out = x * _spread(np.minimum(smooth[: len(wanted)], wanted), len(x))
    peak = np.abs(signal.resample_poly(out, 4, 1)).max()
    return out * min(1.0, ceiling / peak)


def apply_chain(samples: Samples, chain: list[dict[str, Any]], seed: int, trace: list[dict[str, Any]] | None = None) -> Samples:
    """``trace`` receives what every step really did (levels and gain reduction), for the A/B screen."""
    x = np.asarray(samples, dtype=np.float64)
    rng = np.random.default_rng(seed)
    for step in validate_chain(chain):
        function, limits = OPS[step["op"]]
        values = {name: step[name] for name in limits}
        out = function(x, rng, **values)
        if trace is not None:
            entry: dict[str, Any] = {"op": step["op"], "lufs_before": integrated_lufs(x, RATE), "lufs_after": integrated_lufs(out, RATE)}
            curve = compress_reduction(x, **values) if step["op"] == "compress" else deess_reduction(x, **values)[1] if step["op"] == "deess" else None
            if curve is not None and len(curve):
                entry |= {"max_reduction_db": round(float(curve.max()), 2), "active_share": round(float(np.mean(curve > 0.5)), 3)}
            trace.append(entry)
        x = out
    limited = limit(x)
    if trace is not None:
        before = true_peak_dbtp(x)
        trace.append({"op": "limiter", "peak_before": before, "peak_after": true_peak_dbtp(limited), "max_reduction_db": round(max(0.0, (before if before is not None else CEILING_DB) - CEILING_DB), 2)})
    return limited


# ---- files -----------------------------------------------------------------------------------
def read_mono(path: Path) -> tuple[Samples, int, int]:
    """(float samples, rate, source channels) of a 16-bit PCM WAV."""
    with wave.open(str(path), "rb") as handle:
        if handle.getsampwidth() != 2:
            raise ValueError(f"{Path(path).name}: yalnız 16-bit PCM WAV işlenir.")
        channels, rate = handle.getnchannels(), handle.getframerate()
        data = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").reshape(-1, channels)
    return data.mean(axis=1) / 32768.0, rate, channels


def to_rate(samples: Samples, source: int, target: int = RATE) -> Samples:
    if source == target:
        return samples
    divisor = math.gcd(source, target)
    return signal.resample_poly(samples, target // divisor, source // divisor)


def write_pcm16(path: Path, samples: Samples, rate: int = RATE, channels: int = 1) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.asarray(samples)
    if data.ndim == 1 and channels == 2:
        data = np.column_stack([data, data])
    pcm = np.clip(np.round(data * 32768.0), -32768, 32767).astype("<i2")
    temporary = path.with_name(path.name + ".partial")
    with wave.open(str(temporary), "wb") as handle:
        handle.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        handle.writeframes(pcm.tobytes())
    os.replace(temporary, path)


def speech_kept(source: Samples, derived: Samples) -> float:
    """Share of the source's speech frames (20 ms) that still carry energy in the derived audio."""
    size = RATE // 50
    count = min(len(source), len(derived)) // size
    if not count:
        return 1.0
    before = np.sqrt(np.mean(source[: count * size].reshape(count, size) ** 2, axis=1))
    after = np.sqrt(np.mean(derived[: count * size].reshape(count, size) ** 2, axis=1))
    speech = before > before.max() * _db(-30)
    if not speech.any() or not after.max():
        return 0.0 if speech.any() else 1.0
    return float(np.mean(after[speech] > after.max() * _db(-45)))


def render_device(source: Path, target: Path, chain: list[dict[str, Any]], source_sha256: str) -> dict[str, Any]:
    """Write the processed copy as 48 kHz PCM16 and describe it; ``source`` is only read."""
    if Path(source).resolve() == Path(target).resolve():
        raise ValueError("Efektli çıktı temiz sesin üzerine yazılamaz.")
    samples, rate, _ = read_mono(source)
    clean = to_rate(samples, rate)
    digest = chain_hash(chain)
    trace: list[dict[str, Any]] = []
    out = apply_chain(clean, chain, int(hashlib.sha256(f"{source_sha256}{digest}".encode()).hexdigest()[:8], 16), trace)
    write_pcm16(target, out)
    return {
        "steps": trace, "lufs_source": integrated_lufs(clean, RATE), "true_peak_source": true_peak_dbtp(clean),
        "chain_hash": digest, "effects_version": EFFECTS_VERSION, "sample_rate": RATE, "source_sample_rate": rate,
        "duration_s": round(len(out) / RATE, 4), "tail_s": round((len(out) - len(clean)) / RATE, 4),
        "speech_kept": round(speech_kept(clean, out), 4), "lufs": integrated_lufs(out, RATE), "true_peak_dbtp": true_peak_dbtp(out),
    }
