"""Adaptive takes (VF-033 B): alternatives only where a check found something.

The user sets how many (1–3) and how long at most. Rounds go line by line through the ordinary
queue; a line stops as soon as one of its takes looks clean. Seeds are derived from the first
take, so the same start gives the same attempts. The active take never changes here: the result
is a suggestion with its reasons, and every attempt is written to ``takes-log.jsonl``.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Callable

from voxforge.quality import scoring
from voxforge.runs import utc_now_iso
from voxforge.studio import heatmap
from voxforge.studio.service import StudioError, StudioService

LOG = "takes-log.jsonl"
CLEAN_POINTS = 1.0
DEFAULT_RTF = 1.5  # VF-031 kabulünde VoxCPM2'nin bu bilgisayardaki ölçümü


def scored_takes(service: StudioService, slug: str, segment_id: int, drift: dict[str, Any] | None = None) -> dict[str, Any]:
    """Takes of a line with visible layers and a careful suggestion."""
    view = service.take_view(slug, segment_id)
    takes = [
        {"id": take["id"], "seed": take["synthesis"].get("seed"), "path": take["path"], "available": bool(take["path"]), "score": scoring.score(take["quality"], drift if take["id"] == view["selected_take"] else None)}
        for take in view["takes"]
    ]
    return {"segment_id": segment_id, "active": view["selected_take"], "cache_key": view["cache_key"], "takes": takes, "suggestion": scoring.recommend(takes, view["selected_take"])}


def plan(service: StudioService, slug: str, *, limit: int = 2, minutes: float = 10, segments: list[int] | None = None) -> dict[str, Any]:
    if isinstance(limit, bool) or limit not in (1, 2, 3) or not 1 <= minutes <= 120:
        raise StudioError("Satır başına 1–3 alternatif ve 1–120 dakika seçin.")
    board = heatmap.board(service, slug)
    wanted = set(segments) if segments else None
    risky = [line for line in board["lines"] if line["state"] in ("problem", "suspect") and (wanted is None or line["id"] in wanted)]
    risky.sort(key=lambda line: (line["state"] != "problem", {"high": 0, "medium": 1, "low": 2}.get(line["confidence"], 3), line["id"]))
    rates = []
    for line in risky:
        for take in service.take_view(slug, line["id"])["takes"]:
            if isinstance(take["synthesis"].get("rtf"), (int, float)):
                rates.append(take["synthesis"]["rtf"])
    rate = sorted(rates)[len(rates) // 2] if rates else DEFAULT_RTF
    chosen, seconds = [], 0.0
    for line in risky:
        cost = (line["duration_s"] or line["weight"]) * rate * limit
        if seconds + cost > minutes * 60:
            break
        chosen.append(line)
        seconds += cost
    token = hashlib.sha256(json.dumps([slug, limit, minutes, [[line["id"], line["cache_key"], line["selected_take"]] for line in chosen]]).encode()).hexdigest()[:24]
    return {
        "lines": [{key: line[key] for key in ("id", "name", "character", "state", "reasons", "confidence", "duration_s", "cache_key")} for line in chosen], "left_out": len(risky) - len(chosen), "limit": limit, "minutes": minutes,
        "estimate_seconds": round(seconds), "measured_speed": bool(rates), "token": token, "mock": board["mock"],
    }


def run(service: StudioService, slug: str, token: str, *, limit: int = 2, minutes: float = 10, segments: list[int] | None = None, progress: Callable[[float], None] | None = None) -> dict[str, Any]:
    """Blocking; called on a background lane. The budget is checked between lines."""
    chosen = plan(service, slug, limit=limit, minutes=minutes, segments=segments)
    if chosen["token"] != token:
        raise StudioError("Satırlar plandan sonra değişti. Planı yenileyin.")
    if not chosen["lines"]:
        raise StudioError("Alternatif gerektiren satır yok.")
    deadline, made, results = time.monotonic() + minutes * 60, 0, []
    stopped = None
    for index, line in enumerate(chosen["lines"]):
        for _ in range(limit):
            if time.monotonic() >= deadline:
                stopped = "Süre sınırına gelindi."
                break
            before = len(service.take_view(slug, line["id"])["takes"])
            try:
                service.start_take(slug, line["id"], line["cache_key"])
            except StudioError as exc:
                stopped = str(exc)
                break
            service.wait(slug)
            view = scored_takes(service, slug, line["id"])
            if len(view["takes"]) <= before:
                stopped = "Üretim durduruldu veya başarısız oldu."
                break
            made += 1
            newest = view["takes"][-1]["score"]
            if newest["checked"] and newest["points"] < CLEAN_POINTS:
                break
        view = scored_takes(service, slug, line["id"])
        entry = {
            "at": utc_now_iso(), "segment_id": line["id"], "cache_key": line["cache_key"], "scoring": scoring.SCORING_VERSION, "limit": limit, "active": view["active"], "suggestion": view["suggestion"],
            "takes": [{"id": take["id"], "seed": take["seed"], "points": take["score"]["points"]} for take in view["takes"]],
        }
        _log(service.project_dir(slug), entry)
        results.append({"id": line["id"], "name": line["name"], "suggestion": view["suggestion"]})
        if progress:
            progress((index + 1) / len(chosen["lines"]))
        if stopped:
            break
    return {"made": made, "lines": results, "stopped": stopped, "left": len(chosen["lines"]) - len(results)}


def _log(folder: Path, entry: dict[str, Any]) -> None:
    with (folder / LOG).open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
