"""Why one take is preferred over another (VF-033 B). Reasons first, never a percentage.

Findings of the Quality Director and the continuity check are grouped into layers. A layer adds
penalty points = its weight x severity x how sure the evidence is; recogniser opinions and very
short clips count less. The points only order the takes of one line. ``recommend`` suggests, the
active take changes only when the user picks it.
"""

from __future__ import annotations

from typing import Any

SCORING_VERSION = "sc-1"
# katman: (ad, ağırlık, bulgu kodları)
LAYERS: dict[str, tuple[str, float, tuple[str, ...]]] = {
    "reading": ("Doğru okunuş", 5, ("wrong_word", "pronunciation", "high_cer", "language_mismatch", "asr_empty")),
    "words": ("Eksik veya fazla kelime", 5, ("missing_words", "extra_words", "repeated_words", "unheard_speech")),
    "breaks": ("Kopma", 5, ("truncated", "mid_word_pause", "abrupt_end", "abrupt_start", "silent_output", "too_short")),
    "pauses": ("Duraklama", 2, ("long_silence", "misplaced_pause", "unexpected_pause", "pause_unverified", "leading_silence", "trailing_silence")),
    "identity": ("Ses kimliği", 4, ("identity_drift",)),
    "rhythm": ("Süre ve ritim", 2, ("rate_fast", "rate_slow", "too_long")),
    "acoustic": ("Akustik kusur", 3, ("clipping", "low_level")),
}
SEVERITY = {"major": 3.0, "minor": 1.0}
CONFIDENCE = {"high": 1.0, "medium": 0.6, "low": 0.2}
SHORT_SECONDS, SHORT_FACTOR = 1.5, 0.5
CONTINUITY_LAYER = {"similarity": "identity", "centroid": "identity", "f0": "identity", "rate": "rhythm", "pause_share": "pauses", "lufs": "acoustic"}
MARGIN = 1.0  # bundan küçük fark öneri değiştirmez


def score(report: dict[str, Any] | None, continuity: dict[str, Any] | None = None) -> dict[str, Any]:
    """Penalty points of one take with every reason and its weight. ``None`` report = not checked."""
    if not report:
        return {"points": None, "layers": [], "checked": False, "note": "Denetlenmedi; karşılaştırılamaz."}
    metrics = report.get("metrics") or {}
    short = (metrics.get("duration") or 0) < SHORT_SECONDS
    layers = []
    for key, (label, weight, codes) in LAYERS.items():
        reasons = []
        for finding in report.get("findings") or []:
            if finding["code"] in codes:
                sure = CONFIDENCE.get(finding["confidence"], 0.2) * (SHORT_FACTOR if short and finding["source"] != "audio" else 1)
                reasons.append({"text": finding.get("message") or finding.get("label"), "confidence": finding["confidence"], "source": finding["source"], "points": round(weight * SEVERITY.get(finding["severity"], 1) * sure, 2)})
        for finding in (continuity or {}).get("findings", []):
            if CONTINUITY_LAYER.get(finding["measure"]) == key:
                reasons.append({"text": finding["message"], "confidence": finding["confidence"], "source": "continuity", "points": round(weight * CONFIDENCE.get(finding["confidence"], 0.2), 2)})
        layers.append({"key": key, "label": label, "weight": weight, "points": round(sum(reason["points"] for reason in reasons), 2), "reasons": reasons})
    if report.get("asr_checked"):
        note = "Metin de denetlendi." + (" Klip kısa; metin ve kimlik bulguları yarı ağırlıkta." if short else "")
    else:
        note = "Yalnız ses ölçüldü; doğru okunuş bilinmiyor."
    return {"points": round(sum(layer["points"] for layer in layers), 2), "layers": layers, "checked": True, "text_checked": bool(report.get("asr_checked")), "note": note, "version": SCORING_VERSION}


def recommend(takes: list[dict[str, Any]], active: int) -> dict[str, Any]:
    """``takes``: id, score. Suggests another take only for a clear gain on equal evidence."""
    current = next((take for take in takes if take["id"] == active), None)
    usable = [take for take in takes if take["score"]["checked"] and take.get("available", True)]
    if current is None or not current["score"]["checked"] or len(usable) < 2:
        return {"take": None, "reason": "Karşılaştırmak için en az iki denetlenmiş kayıt gerekir.", "confidence": "none"}
    usable = [take for take in usable if take["score"]["text_checked"] == current["score"]["text_checked"]]
    best = min(usable, key=lambda take: (take["score"]["points"], take["id"] != active, take["id"]))
    gain = round(current["score"]["points"] - best["score"]["points"], 2)
    if best["id"] == active or gain < MARGIN:
        return {"take": None, "reason": "Kullanılan kayıttan belirgin iyi bir aday yok.", "confidence": "low"}
    lighter = [layer["label"] for layer, other in zip(current["score"]["layers"], best["score"]["layers"]) if layer["points"] - other["points"] >= 0.5]
    return {"take": best["id"], "gain": gain, "confidence": "medium" if current["score"]["text_checked"] and gain >= 3 else "low", "reason": f"Daha az sorun: {', '.join(lighter) or 'genel'}. Dinleyip karar verin."}
