"""Continuity Director (VF-033): does one character stay the same person across a scene?

Each line is compared with other lines of the *same character in the same language*: with the
ones the user accepted when there are enough, otherwise with the group's own median. There is no
universal threshold and no overall score. A marked emotion widens what counts as normal for
level, pitch and pace, but not for identity. Lines that are too short stay "belirsiz".
Nothing is corrected here: a finding suggests a retake or a mix gain, and the user decides.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from statistics import median
from typing import Any, Callable, Iterable

from voxforge.audio.acoustics import ACOUSTICS_VERSION, line_metrics
from voxforge.studio.project import StudioProject

MIN_ACCEPTED, MIN_GROUP = 4, 6
LIGHT, CLEAR = 3.0, 4.5  # sağlam sapma birimi; dağılımın kendisine göre, mutlak eşik değil
ACTING_FACTOR = 2.0
JUMP_LUFS, JUMP_SEMITONES = 7.0, 5.0
NEUTRAL = {"", "neutral", "nötr", "notr", "sakin", "calm"}
# ölçüm: (ad, birim, gerçekçi en küçük sapma, logaritmik mi, oyunculukla değişir mi, öneri)
MEASURES: dict[str, tuple[str, str, float, bool, bool, str]] = {
    "similarity": ("Ses kimliği", "", 0.03, False, False, "retake"),
    "centroid": ("Tını", "Hz", 0.10, True, False, "retake"),
    "f0": ("Perde", "Hz", 0.08, True, True, "retake"),
    "f0_range": ("Perde hareketi", "yarım ses", 1.5, False, True, "listen"),
    "rate": ("Konuşma hızı", "hece/sn", 0.5, False, True, "retake"),
    "pause_share": ("Duraklama payı", "", 0.06, False, True, "listen"),
    "lufs": ("Ses düzeyi", "LUFS", 1.5, False, True, "gain"),
}
ADVICE = {"retake": "Dinleyin; gerçekten kayıksa bu satır için alternatif üretin.", "listen": "Dinleyip karar verin.", "gain": "Ses yeniden üretilmez; editörde kazanç önerilir."}


def cached(project: StudioProject, hashes: Iterable[str]) -> dict[str, dict[str, Any]]:
    wanted = set(hashes)
    with project.store.connect() as db:
        rows = db.execute("SELECT sha256, metrics_json FROM acoustic WHERE version = ?", (ACOUSTICS_VERSION,)).fetchall()
    return {row["sha256"]: json.loads(row["metrics_json"]) for row in rows if row["sha256"] in wanted}


def measure(project: StudioProject, items: list[dict[str, Any]], progress: Callable[[float], None] | None = None) -> int:
    """Measure finished lines once per WAV (CPU). Returns how many were new."""
    known = cached(project, (item["audio_sha256"] for item in items if item["audio_sha256"]))
    waiting = [item for item in items if item["state"] == "done" and item["audio_sha256"] not in known]
    for index, item in enumerate(waiting):
        try:
            metrics = line_metrics(Path(item["audio_path"]), item["spoken_text"], item["language"])
        except (OSError, ValueError) as exc:
            metrics = {"version": ACOUSTICS_VERSION, "reliable": False, "error": str(exc)[:200]}
        with project.store.transaction() as db:
            db.execute("INSERT OR REPLACE INTO acoustic (sha256, version, metrics_json) VALUES (?, ?, ?)", (item["audio_sha256"], ACOUSTICS_VERSION, json.dumps(metrics)))
        if progress:
            progress((index + 1) / len(waiting))
    return len(waiting)


def _scale(value: float, logarithmic: bool) -> float:
    return math.log(value) if logarithmic else value


def _baseline(values: list[float], floor: float, logarithmic: bool) -> tuple[float, float]:
    scaled = [_scale(value, logarithmic) for value in values]
    centre = median(scaled)
    return centre, max(floor, 1.4826 * median(abs(value - centre) for value in scaled))


def analyse(items: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """``items``: id, character, language, emotion, accepted, metrics (or None), similarity, in scene order."""
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for item in items:
        groups.setdefault((item["character"], item["language"]), []).append(item)
    result: dict[int, dict[str, Any]] = {}
    for group in groups.values():
        usable = [item for item in group if item["metrics"] and item["metrics"].get("reliable")]
        accepted = [item for item in usable if item["accepted"]]
        trusted, source = (accepted, "accepted") if len(accepted) >= MIN_ACCEPTED else (usable, "group") if len(usable) >= MIN_GROUP else ([], "")
        lines: dict[str, tuple[float, float]] = {}
        for name, (_, _, floor, logarithmic, _, _) in MEASURES.items():
            values = [value for item in trusted if isinstance(value := _value(item, name), (int, float)) and (value > 0 or not logarithmic)]
            if len(values) >= (MIN_ACCEPTED if source == "accepted" else MIN_GROUP):
                lines[name] = _baseline(values, floor, logarithmic)
        previous = None
        for item in group:
            result[item["id"]] = _judge(item, lines, source, len(trusted), previous)
            if item["metrics"] and item["metrics"].get("reliable"):
                previous = item
    return result


def _value(item: dict[str, Any], name: str) -> Any:
    return item.get("similarity") if name == "similarity" else (item["metrics"] or {}).get(name)


def _judge(item: dict[str, Any], lines: dict[str, tuple[float, float]], source: str, count: int, previous: dict[str, Any] | None) -> dict[str, Any]:
    if item["metrics"] is None:
        return {"status": "not_measured", "note": "Tutarlılık ölçülmedi.", "findings": []}
    if not item["metrics"].get("reliable"):
        return {"status": "uncertain", "note": "Konuşma 1 saniyeden kısa veya çok sessiz; karşılaştırma güvenilmez.", "findings": []}
    if not lines:
        return {"status": "uncertain", "note": f"Bu karakterin aynı dilde {MIN_ACCEPTED} onaylı veya {MIN_GROUP} ölçülmüş satırı yok.", "findings": []}
    acting = (item.get("emotion") or "").strip().casefold() not in NEUTRAL
    findings = []
    for name, (centre, spread) in lines.items():
        label, unit, _, logarithmic, varies, advice = MEASURES[name]
        value = _value(item, name)
        if not isinstance(value, (int, float)) or (logarithmic and value <= 0):
            continue
        distance = (_scale(value, logarithmic) - centre) / spread
        if name == "similarity" and distance > 0:
            continue  # referansa daha çok benzemek sorun değil
        limit = LIGHT * (ACTING_FACTOR if acting and varies else 1)
        if abs(distance) < limit:
            continue
        expected = math.exp(centre) if logarithmic else centre
        confidence = "medium" if abs(distance) >= limit * CLEAR / LIGHT and source == "accepted" else "low"
        findings.append({
            "measure": name, "label": label, "value": round(value, 3), "expected": round(expected, 3), "unit": unit, "distance": round(distance, 1), "confidence": confidence, "advice": advice, "advice_text": ADVICE[advice],
            "message": f"{label} bu karakterin {'onayladığınız' if source == 'accepted' else 'diğer'} satırlarından {'yüksek' if distance > 0 else 'düşük'}: {value:g} (beklenen {expected:.3g}{' ' + unit if unit else ''}).",
        })
    findings += _jump(item, previous, acting)
    gain = next((round(max(-12.0, min(12.0, finding["expected"] - finding["value"])), 1) for finding in findings if finding["measure"] == "lufs"), None)
    return {
        "status": "check" if findings else "consistent", "findings": sorted(findings, key=lambda finding: -abs(finding["distance"])), "gain_suggestion_db": gain, "acting": acting,
        "baseline": {"source": source, "lines": count, "label": f"{count} onaylı satır" if source == "accepted" else f"{count} satırın ortancası (onaylı örnek az)"},
    }


def _jump(item: dict[str, Any], previous: dict[str, Any] | None, acting: bool) -> list[dict[str, Any]]:
    """Sudden step from the character's previous line in the scene."""
    if previous is None or acting or (previous.get("emotion") or "").strip().casefold() not in NEUTRAL:
        return []
    now, before, found = item["metrics"], previous["metrics"], []
    for name, limit, unit in (("lufs", JUMP_LUFS, "dB"), ("f0", JUMP_SEMITONES, "yarım ses")):
        if not now.get(name) or not before.get(name):
            continue
        step = 12 * math.log2(now[name] / before[name]) if name == "f0" else now[name] - before[name]
        if abs(step) >= limit:
            found.append({
                "measure": f"{name}_jump", "label": "Ani geçiş", "value": round(step, 1), "expected": 0, "unit": unit, "distance": round(step / limit * LIGHT, 1), "confidence": "low", "advice": "listen", "advice_text": ADVICE["listen"],
                "message": f"Bir önceki satırına göre {'perde' if name == 'f0' else 'ses düzeyi'} {step:+.1f} {unit} değişiyor.",
            })
    return found
