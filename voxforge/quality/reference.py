"""Reference Inspector 2.0 (VF-033 A): what a recording offers a voice model, and what it lacks.

Everything is measured on the recording itself; estimates (bandwidth, room, earlier compression)
are marked as such. Candidate cuts start and end in real silence. When the recording has no safe
place the inspector says so and leaves the cut to the user. Cleaning writes a new file and never
turns the verdict of the raw recording into a better one.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from voxforge.audio import acoustics
from voxforge.audio.effects import RATE, apply_chain, chain_hash, read_mono, to_rate, write_pcm16
from voxforge.studio.project import file_sha256

INSPECTOR_VERSION = "ref-2"
SAFE_GAP = 0.20  # sn; bundan kısa sessizlik kesim yeri sayılmaz
CUT_MIN, CUT_MAX, CUT_GOOD = 4.0, 20.0, 8.0
CLEAN_STEPS = {
    "trim": "Baş ve sondaki sessizliği kısalt", "hum": "Alçak uğultuyu azalt (75 Hz altı)", "denoise": "Sabit gürültüyü azalt", "gain": "Düzeyi −20 LUFS'a getir",
}
LEVELS = {"good": "Uygun", "care": "Dikkat", "bad": "Uygun değil"}


def _finding(code: str, level: str, text: str, advice: str, *, estimate: bool = False) -> dict[str, Any]:
    return {"code": code, "level": level, "text": text, "advice": advice, "estimate": estimate}


def findings(m: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    speech = m["speech_seconds"]
    if speech < 1:
        return [_finding("no_speech", "bad", "Kayıtta konuşma bulunamadı.", "Mikrofonu ve düzeyi denetleyip yeniden kaydedin.")]
    if speech < 3:
        out.append(_finding("short", "bad", f"Yalnız {speech:.1f} sn konuşma var.", "En az 5–15 sn aralıksız, temiz konuşma kaydedin."))
    elif speech < 5:
        out.append(_finding("short", "care", f"{speech:.1f} sn konuşma kısa.", "5–15 sn daha güvenli bir referanstır."))
    if m["clipped_samples"]:
        out.append(_finding("clipping", "bad" if m["clipped_samples"] > 40 else "care", f"{m['clipped_samples']} örnek tavana vurup kırpılmış.", "Filtre bunu geri getirmez; giriş düzeyini düşürüp yeniden kaydedin."))
    if m["snr_db"] is None:
        out.append(_finding("snr_unknown", "care", "Gürültü ölçülemedi: konuşmasız bölüm çok kısa.", "Baş ve sonda birer saniye sessizlik bırakın."))
    elif m["snr_db"] < 15:
        out.append(_finding("noise", "bad", f"Konuşma gürültünün yalnız {m['snr_db']:.0f} dB üstünde.", "Daha sessiz bir yerde, mikrofona yakın kaydedin."))
    elif m["snr_db"] < 28:
        out.append(_finding("noise", "care", f"Arka plan duyuluyor (konuşma {m['snr_db']:.0f} dB üstünde).", "Mümkünse yeniden kaydedin; gürültü azaltma ses rengini değiştirebilir."))
    if m["lufs"] is not None and m["lufs"] < -38:
        out.append(_finding("quiet", "care", f"Kayıt çok kısık ({m['lufs']:.0f} LUFS).", "Mikrofona yaklaşın veya giriş düzeyini artırın."))
    if m["bandwidth_hz"] is not None and m["bandwidth_hz"] < 5500:
        out.append(_finding("narrow", "bad" if m["bandwidth_hz"] < 3800 else "care", f"Tiz bilgi yaklaşık {m['bandwidth_hz']} Hz'de bitiyor.", "Telefon veya düşük kaliteli dosya olabilir; asıl kaydı bulun.", estimate=True))
    elif m["sharp_cutoff"]:
        out.append(_finding("compressed", "care", f"Spektrum {m['bandwidth_hz']} Hz'de keskin kesiliyor: önceden sıkıştırılmış olabilir.", "Varsa sıkıştırılmamış asıl kaydı kullanın.", estimate=True))
    if m["decay_ms"] is not None and m["decay_ms"] >= 260:
        out.append(_finding("room", "care", f"Ses sönümü yavaş (~{m['decay_ms']:.0f} ms): oda yankısı olabilir.", "Yumuşak eşyalı bir odada kaydedin; yankı sesle birlikte kopyalanır.", estimate=True))
    if m["hum_hz"]:
        out.append(_finding("hum", "care", f"{m['hum_hz']} Hz şebeke uğultusu var.", "Kablo ve güç kaynağını denetleyin; 'uğultuyu azalt' denenebilir."))
    if m["dynamic_db"] is not None and m["dynamic_db"] < 8:
        out.append(_finding("flat", "care", "Ses düzeyi çok düz: önceden sıkıştırma veya otomatik kazanç olabilir.", "Mikrofon yazılımındaki otomatik düzeltmeleri kapatın.", estimate=True))
    if m["longest_silence"] and m["longest_silence"] > 2:
        out.append(_finding("gap", "care", f"Arada {m['longest_silence']:.1f} sn boşluk var.", "Aşağıdaki aralıksız kesitlerden birini kullanın."))
    return out


def _segments(samples: np.ndarray, rate: int) -> tuple[list[dict[str, Any]], str | None]:
    """Continuous stretches between real silences, best first."""
    size = rate // 50
    levels = acoustics.frame_levels(samples, size)
    speech = acoustics.runs(acoustics.speech_frames(levels))
    if not speech:
        return [], "Konuşma bulunamadı."
    gap = int(SAFE_GAP / 0.02)
    phrases = [list(speech[0])]
    for start, end in speech[1:]:
        if start - phrases[-1][1] >= gap:
            phrases.append([start, end])
        else:
            phrases[-1][1] = end
    options = []
    for index in range(len(phrases)):
        for last in range(index, len(phrases)):
            start, end = phrases[index][0], phrases[last][1]
            seconds = (end - start) * 0.02
            if seconds > CUT_MAX:
                break
            inner = max((b[0] - a[1] for a, b in zip(phrases[index:last], phrases[index + 1 : last + 1])), default=0) * 0.02
            if seconds >= CUT_MIN and inner <= 1.2:
                before = start - (phrases[index - 1][1] if index else 0)
                after = (phrases[last + 1][0] if last + 1 < len(phrases) else len(levels)) - end
                pad = [min(8, before // 2), min(8, after // 2)]  # komşu cümleye girmeden en çok 160 ms pay
                options.append((max(0, start - pad[0]), min(len(levels), end + pad[1])))
    if not options:
        longest = max((end - start) * 0.02 for start, end in phrases)
        why = "Kesilecek güvenli bir sessizlik yok; sınırı kendiniz dinleyerek seçin." if longest > CUT_MAX else f"En uzun aralıksız konuşma {longest:.1f} sn; güvenli bir kesit için kısa."
        return [], why
    scored = []
    for start, end in options:
        part = samples[start * size : end * size]
        m = acoustics.reference_metrics(part, rate)
        level = "bad" if m["clipped_samples"] else "care" if (m["snr_db"] or 0) < 20 else "good"
        scored.append({
            "start_ms": start * 20, "end_ms": end * 20, "seconds": round((end - start) * 0.02, 1), "snr_db": m["snr_db"], "f0": m["f0"], "f0_range": m["f0_range"], "level": level,
            "_rank": ({"good": 0, "care": 1, "bad": 2}[level], abs(m["duration"] - CUT_GOOD) / CUT_GOOD - (m["snr_db"] or 0) / 60),
        })
    chosen: list[dict[str, Any]] = []
    for item in sorted(scored, key=lambda item: item["_rank"]):
        if all(min(item["end_ms"], other["end_ms"]) - max(item["start_ms"], other["start_ms"]) < 0.3 * min(item["end_ms"] - item["start_ms"], other["end_ms"] - other["start_ms"]) for other in chosen):
            chosen.append(item)
        if len(chosen) == 5:
            break
    spread = [item["f0_range"] for item in chosen if item["f0_range"]]
    middle = sorted(spread)[len(spread) // 2] if spread else None
    for item in chosen:
        item.pop("_rank")
        lively = middle is not None and item["f0_range"] is not None and abs(item["f0_range"] - middle) >= 2
        item["delivery"] = ("Daha canlı" if item["f0_range"] > middle else "Daha düz") if lively else "Ortalama anlatım"
    return chosen, None


def inspect(path: Path) -> dict[str, Any]:
    samples, rate, channels = read_mono(path)
    metrics = acoustics.reference_metrics(samples, rate)
    found = findings(metrics)
    level = "bad" if any(item["level"] == "bad" for item in found) else "care" if found else "good"
    silent = any(item["code"] == "no_speech" for item in found)
    cuts, why = ([], "Konuşma bulunamadığı için kesit önerilmiyor.") if silent else _segments(samples, rate)
    return {
        "version": INSPECTOR_VERSION, "metrics": {**metrics, "channels": channels}, "findings": found, "level": level, "label": LEVELS[level], "cuts": cuts, "cut_note": why,
        "note": "Ölçümler teknik uygunluğu gösterir; sesin karakterinize uyup uymadığını dinleyerek anlarsınız.",
    }


def write_cut(source: Path, target: Path, start_ms: int, end_ms: int) -> None:
    """Exact samples of the recording, no processing."""
    samples, rate, _ = read_mono(source)
    start, end = int(start_ms * rate / 1000), int(end_ms * rate / 1000)
    if not 0 <= start < end <= len(samples) + rate // 50 or end - start < rate:
        raise ValueError("Kesit en az 1 sn olmalı ve kaydın içinde kalmalı.")
    write_pcm16(target, samples[start:end], rate)


def clean(source: Path, target: Path, steps: list[str]) -> dict[str, Any]:
    """Write a processed copy and report both sides. The source is only read."""
    if not steps or len(set(steps)) != len(steps) or set(steps) - set(CLEAN_STEPS):
        raise ValueError("En az bir geçerli temizleme adımı seçin.")
    digest = file_sha256(source)
    raw, rate, _ = read_mono(source)
    samples = to_rate(raw, rate, RATE)
    if "trim" in steps:
        mask = acoustics.speech_frames(acoustics.frame_levels(samples, RATE // 50))
        found = acoustics.runs(mask)
        if found:
            pad = int(0.15 * RATE)
            samples = samples[max(0, found[0][0] * RATE // 50 - pad) : found[-1][1] * RATE // 50 + pad]
    chain = [
        *([{"op": "highpass", "hz": 75, "order": 2}] if "hum" in steps else []), *([{"op": "denoise"}] if "denoise" in steps else []), *([{"op": "level", "lufs": -20, "amount": 1, "max_db": 12}] if "gain" in steps else []),
    ]
    trace: list[dict[str, Any]] = []
    done = apply_chain(samples, chain, 0, trace) if chain else samples
    write_pcm16(target, done, RATE)
    if file_sha256(source) != digest:
        raise ValueError("Kaynak kayıt işlem sırasında değişti.")
    change = acoustics.colour_change_db(samples, done, RATE)
    risk = "Ses rengi ölçülemedi; mutlaka dinleyin." if change is None else (
        f"Ses rengi belirgin değişti (ortalama {change:.1f} dB). Kimlik kayabilir; ham kayıtla karşılaştırın." if change > 1.5 else f"Ses rengi az değişti (ortalama {change:.1f} dB). Yine de dinleyerek karar verin.")
    return {
        "steps": steps, "chain": chain, "chain_hash": chain_hash(chain) if chain else None, "source_sha256": digest, "sha256": file_sha256(target), "trace": trace, "colour_change_db": change, "identity_risk": risk,
        "before": acoustics.reference_metrics(raw, rate), "after": acoustics.reference_metrics(done, RATE),
        "note": "Temizlenmiş sürüm ham kaydın kusurunu gidermiş sayılmaz: kırpılma, yankı ve eksik tizler geri gelmez.",
    }
