"""Production plan of any project (VF-034): what would be generated, with whose voice, and what blocks it."""

from __future__ import annotations

import json
import shutil
from typing import Any

from voxforge.audio.effects import RATE
from voxforge.studio import heatmap
from voxforge.studio.builds import Builds
from voxforge.studio.game import GameVoice


def plan(game: GameVoice, builds: Builds, slug: str) -> dict[str, Any]:
    """A dry run: reads the project and the model state, starts nothing."""
    service = game.service
    project = service.open(slug)
    engine, voices = project.settings.engine_id, project.voices()
    needs_voice = service._engine_spec(engine)["needs_reference"]
    items = heatmap.rows(project)
    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for item in items:
        group = groups.setdefault((item["character"], item["language"]), {
            "character": item["character"], "language": item["language"], "voice": voices[item["voice_id"]]["name"] if item["voice_id"] in voices else None, "lines": 0, "ready": 0, "stale": 0, "failed": 0, "todo": 0, "blocked": 0,
        })
        group["lines"] += 1
        if item["state"] == "done":
            group["ready"] += 1
            continue
        group["todo"] += 1
        group["stale"] += item["produced"]
        group["failed"] += item["state"] == "failed"
        group["blocked"] += needs_voice and item["voice_id"] is None and project.kind != "book"
    done = [item for item in items if item["state"] == "done" and item["duration_s"]]
    todo = [item for item in items if item["state"] != "done"]
    letters = sum(len(item["spoken_text"]) for item in todo)
    spoken = sum(len(item["spoken_text"]) for item in done)
    pace = sum(item["duration_s"] for item in done) / spoken if spoken else None
    with project.store.connect() as db:
        speeds = sorted(value for (text,) in db.execute("SELECT synthesis_json FROM artifact WHERE synthesis_json IS NOT NULL") if isinstance(value := (json.loads(text) or {}).get("rtf"), (int, float)))
    seconds = round(letters * pace, 1) if pace else None
    model = builds._model_state(engine)
    blocked = sum(group["blocked"] for group in groups.values())
    blockers = [{"text": text, "step": step} for on, text, step in (
        (not items, "Projede satır yok.", "ice-aktar"), (blocked, f"{blocked} satırın karakterine ses seçilmemiş.", "karakter"), (model.get("runnable") is False, f"Model hazır değil: {model.get('label')}.", "modeller"),
    ) if on]
    board = heatmap.board(service, slug)["counts"]
    return {
        "total": len(items), "ready": len(items) - len(todo), "todo": len(todo), "stale": sum(group["stale"] for group in groups.values()), "failed": sum(group["failed"] for group in groups.values()), "letters": letters,
        "groups": list(groups.values()), "engine": engine, "mock": engine == "mock", "model": model, "license": "TEST/MOCK" if engine == "mock" else game.license(engine), "blockers": blockers, "blocked": blocked, "accepted": board["accepted"], "attention": board["problem"] + board["suspect"],
        "builds": len(builds.list(slug)) if project.kind == "game" else 0, "published": builds.published(slug)["number"] if project.kind == "game" else None, "kind": project.kind, "name": project.name, "language": project.settings.language, "running": service.is_running(slug),
        "estimate": {
            "speech_seconds": seconds, "work_seconds": round(seconds * speeds[len(speeds) // 2], 1) if seconds is not None and speeds else None, "measured_lines": len(speeds),
            "bytes": round(seconds * RATE * 2) if seconds is not None else None,
            "note": f"Bu projede ölçülen {len(speeds)} satırdan tahmin." if speeds and pace else "Bu projede ölçülmüş üretim yok; süre tahmini verilmiyor.",
        },
        "disk_free": shutil.disk_usage(service.root).free,
    }
