"""The direction plan of one line. Strict: unknown fields, ids, speakers and spans are refused."""

from __future__ import annotations

from typing import Any, Iterable

from voxforge.text import LANGUAGES

NARRATOR = "anlatıcı"
KINDS = {"narration": "Anlatı", "dialogue": "Konuşma", "thought": "İç ses", "mixed": "Karışık"}
EMOTIONS = {
    "neutral": "Nötr", "calm": "Sakin", "joy": "Sevinç", "sadness": "Üzüntü", "anger": "Öfke", "fear": "Korku",
    "tension": "Gerilim", "surprise": "Şaşkınlık", "irony": "Alay",
}
DELIVERIES = {"normal": "Normal", "whisper": "Fısıltı", "mutter": "Mırıltı", "shout": "Bağırma"}
TEMPOS = {"slow": "Yavaş", "normal": "Normal", "fast": "Hızlı"}
MAX_PAUSE_MS = 5000

DEFAULTS: dict[str, Any] = {
    "kind": "narration", "speaker": NARRATOR, "candidates": [], "language": None, "emotion": None, "intensity": None,
    "delivery": "normal", "tempo": "normal", "pause_after_ms": None, "emphasis": [], "pieces": [], "label_end": 0,
    "confidence": 0.0, "reason": "",
}


class DirectorError(ValueError):
    """User-facing problem with a plan or a local model."""


def _choice(value: Any, allowed: Iterable[Any], name: str) -> Any:
    if not isinstance(value, (str, type(None))) or value not in allowed:
        raise DirectorError(f"{name} geçersiz: {value!r}")
    return value


def _spans(value: Any, length: int, name: str) -> list[list[int]]:
    if not isinstance(value, list) or len(value) > 200:
        raise DirectorError(f"{name} liste olmalı.")
    end = 0
    for item in value:
        if not isinstance(item, (list, tuple)) or len(item) < 2 or any(isinstance(n, bool) or not isinstance(n, int) for n in item[:2]):
            raise DirectorError(f"{name} [başlangıç, bitiş] çiftleri içermeli.")
        if not end <= item[0] < item[1] <= length:
            raise DirectorError(f"{name} metnin dışında veya çakışıyor.")
        end = item[1]
    return [list(item) for item in value]


def validate_entry(entry: Any, text: str, *, speakers: set[str] | None = None) -> dict[str, Any]:
    """A complete, normalised entry for ``text``. ``speakers`` limits names to known characters."""
    if not isinstance(entry, dict):
        raise DirectorError("Plan satırı nesne olmalı.")
    unknown = set(entry) - set(DEFAULTS)
    if unknown:
        raise DirectorError(f"Planda bilinmeyen alan: {', '.join(sorted(map(str, unknown)))}")
    data = {**DEFAULTS, **entry}
    _choice(data["kind"], KINDS, "Tür")
    _choice(data["language"], (None, *LANGUAGES), "Dil")
    _choice(data["emotion"], (None, *EMOTIONS), "Duygu")
    _choice(data["delivery"], DELIVERIES, "Söyleyiş")
    _choice(data["tempo"], TEMPOS, "Tempo")
    for name, low, high in (("intensity", 1, 3), ("pause_after_ms", 0, MAX_PAUSE_MS)):
        value = data[name]
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high):
            raise DirectorError(f"{name} {low} ile {high} arasında tam sayı olmalı.")
    confidence = data["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise DirectorError("Güven 0 ile 1 arasında olmalı.")
    data["confidence"] = round(float(confidence), 2)
    if not isinstance(data["reason"], str):
        raise DirectorError("Gerekçe metin olmalı.")
    data["reason"] = " ".join(data["reason"].split())[:300]
    candidates = data["candidates"]
    if not isinstance(candidates, list) or len(candidates) > 12:
        raise DirectorError("Adaylar en çok 12 adlık liste olmalı.")
    for name in (data["speaker"], *candidates):
        if name is None:
            continue
        if not isinstance(name, str) or not name.strip() or len(name) > 80:
            raise DirectorError("Konuşmacı adı geçersiz.")
        if speakers is not None and name != NARRATOR and name not in speakers:
            raise DirectorError(f"Bilinmeyen karakter: {name}")
    if data["kind"] == "narration" and data["speaker"] is None:
        data["speaker"] = NARRATOR
    if data["kind"] in ("dialogue", "thought") and data["speaker"] == NARRATOR and data["confidence"] < 1:
        raise DirectorError("Konuşma satırının konuşmacısı anlatıcı olamaz.")
    data["emphasis"] = _spans(data["emphasis"], len(text), "Vurgu")
    pieces = data["pieces"]
    spans = _spans([piece[:2] if isinstance(piece, (list, tuple)) else piece for piece in pieces] if isinstance(pieces, list) else pieces, len(text), "Parça")
    if spans:
        if any(len(piece) != 3 or piece[2] not in ("narration", "dialogue", "thought") for piece in pieces):
            raise DirectorError("Parça türü geçersiz.")
        if spans[0][0] != 0 or spans[-1][1] != len(text) or any(a[1] != b[0] for a, b in zip(spans, spans[1:])):
            raise DirectorError("Parçalar metnin tamamını boşluksuz kaplamalı.")
    data["pieces"] = [list(piece) for piece in pieces]
    label = data["label_end"]
    if isinstance(label, bool) or not isinstance(label, int) or not 0 <= label < max(1, len(text)):
        raise DirectorError("Ad etiketi metnin dışında.")
    return data
