"""Small, controlled trials for the listening room (VF-033 B, D). Plans only; nothing is judged here.

A calibration changes one thing at a time from the character's current recipe, so a preference
says something. The scene package is the contract for tomorrow's 60–90 second comparison: same
lines, same voices, three ways of finishing.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from voxforge.text import LANGUAGES
from voxforge.text.languages import syllable_count

# şimdiki ayardan tek farkla denenebilecek küçük adımlar (geniş tarama değil)
STEPS: dict[str, dict[str, Any]] = {
    "current": {"name": "Şimdiki ayar", "change": {}}, "cfg_low": {"name": "Metne biraz daha serbest (CFG 1,7)", "change": {"cfg": 1.7}}, "cfg_high": {"name": "Metne daha bağlı (CFG 2,4)", "change": {"cfg": 2.4}},
    "steps_more": {"name": "Daha çok adım (15)", "change": {"steps": 15}}, "seed": {"name": "Başka tohum", "seed": 7919},
}
TEXTS = {
    "tr": ["Kapıyı yavaşça açtı ve içeride kimse olmadığını gördü.", "Bunu bana neden daha önce söylemedin? Saat 21:40'ta yola çıkmıştık!", "Peki. O zaman yarın sabah, köprünün altında buluşuruz."],
    "en": ["She opened the door slowly and saw that nobody was inside.", "Why didn't you tell me this earlier? We left at 9:40!", "All right. Then we meet tomorrow morning, under the bridge."],
}
SCENE_SCHEMA = "voxforge-scene/1"
SCENE_VARIANTS = ("raw", "current", "proposed")


def calibration(engine: str, voice: str | None, controls: dict[str, Any], seed: int, choices: list[str], languages: list[str]) -> dict[str, Any]:
    """Candidates and texts for a room of 6–12 short clips."""
    if "current" not in choices or not 2 <= len(set(choices)) <= 3 or set(choices) - set(STEPS):
        raise ValueError("Şimdiki ayar ile en çok iki değişiklik karşılaştırılır.")
    if not languages or set(languages) - set(LANGUAGES):
        raise ValueError("En az bir dil seçin.")
    texts = [{"text": text, "language": language} for language in dict.fromkeys(languages) for text in (TEXTS[language] if len(languages) == 1 else TEXTS[language][:2])]
    candidates = [
        {"name": STEPS[key]["name"], "engine": engine, "voice": voice, "controls": {**controls, **STEPS[key].get("change", {})}, "seed": STEPS[key].get("seed", seed), "about": key}
        for key in dict.fromkeys(choices)
    ]
    return {"texts": texts, "candidates": candidates, "clips": len(texts) * len(candidates)}


def read_scene(path: Path) -> dict[str, Any]:
    """Check a scene package; returns it with an estimated length."""
    scene = json.loads(Path(path).read_text(encoding="utf-8"))
    if scene.get("schema") != SCENE_SCHEMA or tuple(scene.get("variants") or ()) != SCENE_VARIANTS:
        raise ValueError("Sahne dosyası bu sürüme ait değil.")
    roles = {role["id"]: role for role in scene["roles"]}
    if len(roles) != len(scene["roles"]) or len(roles) < 2 or scene["language"] not in LANGUAGES:
        raise ValueError("Sahnede dili belli, en az iki ayrı rol olmalı.")
    seconds = 0.0
    seen = set()
    for line in scene["lines"]:
        if line["role"] not in roles or line["line_id"] in seen or not line["text"].strip():
            raise ValueError(f"Sahne satırı geçersiz: {line.get('line_id')}")
        seen.add(line["line_id"])
        seconds += syllable_count(line["text"], scene["language"]) / 5.2 + line.get("pause_after_ms", 350) / 1000
    return {**scene, "estimated_seconds": round(seconds, 1)}
