"""Viseme and phoneme timing contract (VF-032 E). Preparation, not verified lip-sync.

Methods, from weakest to strongest: ``proportional`` spreads the text over the measured speech,
``asr_words`` uses the recogniser's word times and spreads sounds inside each word, ``aligned``
needs a real phoneme aligner (WAITING_MODEL). Every cue carries its method's confidence, and test
audio is marked. Turkish spelling maps to sounds almost one to one; English is an approximation.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from voxforge.audio import acoustics
from voxforge.audio.effects import read_mono, to_rate
from voxforge.runs import write_json_atomic
from voxforge.studio.lines import sheet_cell

SCHEMA = "voxforge-visemes/1"
VISEMES = ("sil", "PP", "FF", "TH", "DD", "kk", "CH", "SS", "nn", "RR", "aa", "E", "ih", "oh", "ou")
METHODS = {
    "proportional": ("Metin oranı", "low", "Yalnız kabaca ağız hareketi için; ses-dudak eşlemesi sayılmaz."),
    "asr_words": ("Konuşma tanıma kelime zamanları", "medium", "Kelime başı ve sonu ölçüldü, kelime içi tahmindir."),
    "aligned": ("Fonem hizalayıcı", "high", "Kurulu yerel hizalayıcı yok: WAITING_MODEL."),
}
TR = {
    "a": ("a", "aa"), "â": ("a", "aa"), "e": ("e", "E"), "ı": ("ɯ", "ih"), "i": ("i", "ih"), "î": ("i", "ih"), "o": ("o", "oh"), "ö": ("ø", "oh"), "u": ("u", "ou"), "û": ("u", "ou"), "ü": ("y", "ou"),
    "b": ("b", "PP"), "p": ("p", "PP"), "m": ("m", "PP"), "f": ("f", "FF"), "v": ("v", "FF"), "t": ("t", "DD"), "d": ("d", "DD"), "n": ("n", "nn"), "l": ("l", "nn"), "k": ("k", "kk"), "g": ("ɡ", "kk"),
    "ç": ("tʃ", "CH"), "c": ("dʒ", "CH"), "ş": ("ʃ", "CH"), "j": ("ʒ", "CH"), "s": ("s", "SS"), "z": ("z", "SS"), "r": ("ɾ", "RR"), "y": ("j", "ih"), "h": ("h", "kk"), "w": ("v", "FF"), "x": ("ks", "kk"), "q": ("k", "kk"),
}
EN = (
    ("tch", "tʃ", "CH"), ("igh", "aɪ", "aa"), ("sh", "ʃ", "CH"), ("ch", "tʃ", "CH"), ("th", "θ", "TH"), ("ph", "f", "FF"), ("wh", "w", "ou"), ("ck", "k", "kk"), ("ng", "ŋ", "nn"), ("qu", "kw", "kk"), ("ee", "iː", "ih"), ("ea", "iː", "ih"),
    ("oo", "uː", "ou"), ("ou", "aʊ", "aa"), ("ow", "oʊ", "oh"), ("ai", "eɪ", "E"), ("ay", "eɪ", "E"), ("oa", "oʊ", "oh"), ("a", "æ", "aa"), ("e", "ɛ", "E"), ("i", "ɪ", "ih"), ("o", "ɒ", "oh"), ("u", "ʌ", "aa"), ("y", "i", "ih"),
    ("b", "b", "PP"), ("p", "p", "PP"), ("m", "m", "PP"), ("f", "f", "FF"), ("v", "v", "FF"), ("t", "t", "DD"), ("d", "d", "DD"), ("n", "n", "nn"), ("l", "l", "nn"), ("k", "k", "kk"), ("g", "ɡ", "kk"), ("c", "k", "kk"), ("j", "dʒ", "CH"),
    ("s", "s", "SS"), ("z", "z", "SS"), ("r", "ɹ", "RR"), ("h", "h", "kk"), ("w", "w", "ou"), ("x", "ks", "kk"), ("q", "k", "kk"),
)
_VOWEL_VISEMES = {"aa", "E", "ih", "oh", "ou"}


def phonemes(word: str, language: str) -> list[tuple[str, str]]:
    """``(IPA-like sound, viseme)`` of one word; letters without a sound are skipped."""
    text = word.replace("I", "ı").replace("İ", "i").lower() if language == "tr" else word.lower()
    if language == "tr":
        found: list[tuple[str, str]] = []
        for char in text:
            if char == "ğ":  # önceki ünlüyü uzatır
                if found:
                    found.append(found[-1])
            elif char in TR:
                found.append(TR[char])
        return found
    text = re.sub(r"[^a-z]", "", text)
    if len(text) > 3 and text.endswith("e") and text[-2] not in "aeiou":
        text = text[:-1]
    found, index = [], 0
    while index < len(text):
        for pattern, sound, viseme in EN:
            if text.startswith(pattern, index):
                if not found or found[-1] != (sound, viseme):  # çift harf tek ses
                    found.append((sound, viseme))
                index += len(pattern)
                break
        else:
            index += 1
    return found


def _word_cues(word: str, language: str, start: float, end: float) -> list[dict[str, Any]]:
    sounds = phonemes(word, language)
    weights = [1.6 if viseme in _VOWEL_VISEMES else 1.0 for _, viseme in sounds]
    cues, position = [], start
    for (sound, viseme), weight in zip(sounds, weights):
        stop = position + (end - start) * weight / sum(weights)
        cues.append({"start_ms": round(position * 1000), "end_ms": round(stop * 1000), "phoneme": sound, "viseme": viseme, "word": word})
        position = stop
    return cues


def track(wav: Path, spoken: str, language: str, *, words: list[dict[str, Any]] | None = None, mock: bool = False, sha256: str | None = None) -> dict[str, Any]:
    """Timing of one line. ``words`` (word/start/end/prob) come from the recogniser when it ran."""
    samples, rate, _ = read_mono(wav)
    seconds = len(samples) / rate
    if words:
        method = "asr_words"
        timed = [(str(item["word"]).strip(), max(0.0, float(item["start"])), min(seconds, float(item["end"])), float(item.get("prob") or 0)) for item in words]
        timed = [item for item in timed if item[2] > item[1]]
    else:
        method = "proportional"
        speech = acoustics.runs(acoustics.speech_frames(acoustics.frame_levels(to_rate(samples, rate, acoustics.RATE))))
        spans = [(start * 0.02, end * 0.02) for start, end in speech]
        tokens = re.findall(r"[^\W\d_]+(?:['’][^\W\d_]+)?", spoken)
        weights = [max(1, len(phonemes(token, language))) for token in tokens]
        total, cursor, timed = sum(end - start for start, end in spans), 0.0, []

        def place(offset: float) -> float:
            for start, end in spans:
                if offset <= end - start:
                    return start + offset
                offset -= end - start
            return spans[-1][1]

        for token, weight in zip(tokens, weights) if spans else ():
            share = total * weight / sum(weights)
            timed.append((token, place(cursor), place(cursor + share), 0.0))
            cursor += share
    cues: list[dict[str, Any]] = []
    for word, start, end, probability in timed:
        last = cues[-1]["end_ms"] if cues else 0
        begin = max(last, round(start * 1000))
        if begin > last:
            cues.append({"start_ms": last, "end_ms": begin, "phoneme": "", "viseme": "sil", "word": "", "confidence": None})
        confidence = round(0.3 + 0.4 * probability, 2) if method == "asr_words" else 0.2
        cues += [{**cue, "confidence": confidence} for cue in _word_cues(word, language, begin / 1000, max(begin / 1000 + 0.02, end))]
    tail, length = cues[-1]["end_ms"] if cues else 0, round(seconds * 1000)
    if length > tail:
        cues.append({"start_ms": tail, "end_ms": length, "phoneme": "", "viseme": "sil", "word": "", "confidence": None})
    label, level, note = METHODS[method]
    result = {
        "schema": SCHEMA, "language": language, "audio_sha256": sha256, "length_ms": length, "method": method, "method_label": label, "confidence": level, "mock": mock, "verified_lip_sync": False,
        "note": ("Deneme sesi: zamanlama gerçek konuşmaya ait değil. " if mock else "") + note + (" İngilizce sesler yazımdan tahmin edildi." if language == "en" else ""), "cues": cues,
    }
    validate(result)
    return result


def validate(data: dict[str, Any]) -> None:
    """The exchange contract: known visemes, no gap or overlap, ends with the audio."""
    if data.get("schema") != SCHEMA or data.get("method") not in METHODS:
        raise ValueError("Viseme dosyası bu sürüme ait değil.")
    position = 0
    for cue in data["cues"]:
        if cue["viseme"] not in VISEMES or cue["start_ms"] != position or cue["end_ms"] < cue["start_ms"]:
            raise ValueError("Viseme zamanları kesintisiz ve sıralı olmalı.")
        position = cue["end_ms"]
    if data["cues"] and abs(position - data["length_ms"]) > 40:
        raise ValueError("Viseme süresi sesle uyuşmuyor.")


def export(folder: Path, items: list[dict[str, Any]]) -> list[Path]:
    """``visemes.json`` and a flat ``visemes.csv`` for any engine. ``items``: name + track."""
    folder.mkdir(parents=True, exist_ok=True)
    write_json_atomic(folder / "visemes.json", {"schema": SCHEMA, "viseme_set": list(VISEMES), "lines": items})
    with (folder / "visemes.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["line", "start_ms", "end_ms", "viseme", "phoneme", "word", "confidence", "method", "mock"])
        for item in items:
            for cue in item["track"]["cues"]:
                writer.writerow([item["name"], cue["start_ms"], cue["end_ms"], cue["viseme"], cue["phoneme"], sheet_cell(cue["word"]), cue["confidence"], item["track"]["method"], item["track"]["mock"]])
    return [folder / "visemes.json", folder / "visemes.csv"]


def load(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    for item in data["lines"]:
        validate(item["track"])
    return data["lines"]


def aligner_status() -> dict[str, str]:
    return {"status": "WAITING_MODEL", "label": "Fonem hizalayıcı yok", "note": METHODS["aligned"][2]}
