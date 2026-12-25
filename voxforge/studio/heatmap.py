"""Quality Heatmap (VF-033 G): the script itself, coloured by what is known about each line.

One state per line, most urgent first. Test audio, automatic checks and a person's acceptance
are different states and are never added up into a quality number. Only stored results are read
here; opening the map starts no model and no measurement.
"""

from __future__ import annotations

import json
from typing import Any, Iterable

from voxforge.quality import continuity
from voxforge.runs import utc_now_iso
from voxforge.studio import lines as line_store
from voxforge.studio.project import StudioProject
from voxforge.studio.service import StudioError, StudioService

STATES = {
    "failed": "Üretim hatası", "missing": "Ses yok", "working": "Sırada", "stale": "Eski metnin sesi", "problem": "Sorunlu", "suspect": "Şüpheli", "unchecked": "Denetlenmedi", "mock": "Deneme sesi",
    "ok": "Otomatik denetim temiz", "accepted": "Siz onayladınız",
}
NOTE = "İlerleme, sesi hazır satır sayısıdır; kalite puanı değildir. Otomatik denetim temiz olsa da son karar dinleyenindir."
TEXT = 160


def reports(project: StudioProject, segments: Iterable[dict[str, Any]]) -> tuple[dict[int, dict[str, Any]], dict[int, str], set[int]]:
    """``(quality report, accepted WAV hash, produced at least once)`` by segment."""
    found: dict[int, dict[str, Any]] = {}
    with project.store.connect() as db:
        db.execute("BEGIN")
        for item in segments:
            if item["state"] == "done":
                table, row_id = ("take", item["selected_take"]) if item["selected_take"] else ("artifact", item["artifact_id"])
                row = db.execute(f"SELECT quality_json FROM {table} WHERE id = ?", (row_id,)).fetchone()
                found[item["id"]] = json.loads(row["quality_json"] or "null") if row else None
        accepted = {row["segment_id"]: row["sha256"] for row in db.execute("SELECT segment_id, sha256 FROM acceptance")}
        accepted |= {row["segment_id"]: row["approved_sha256"] for row in db.execute("SELECT segment_id, approved_sha256 FROM line WHERE approved_sha256 IS NOT NULL")}
        produced = {row[0] for row in db.execute("SELECT DISTINCT segment_id FROM artifact")}
    return found, accepted, produced


def rows(project: StudioProject) -> list[dict[str, Any]]:
    """Lines in scene order with quality, acceptance and continuity of the active audio."""
    segments = project.segments()
    found, accepted, produced = reports(project, segments)
    voices = project.voices()
    with project.store.connect() as db:
        game = {row["segment_id"]: dict(row) for row in db.execute("SELECT * FROM line")}
        speakers = {row["segment_id"]: json.loads(row["entry_json"]) for row in db.execute("SELECT segment_id, entry_json FROM direction WHERE status = 'approved'")}
    metrics = continuity.cached(project, (item["audio_sha256"] for item in segments if item["audio_sha256"]))
    result = []
    for item in segments:
        line, entry = game.get(item["id"]), speakers.get(item["id"]) or {}
        name = line_store.file_stem(line) if line else f"{item['ord'] + 1}. satır"
        character = line["character_id"] if line else voices[item["voice_id"]]["name"] if item["voice_id"] in voices else "Anlatıcı"
        result.append({
            **item, "name": name, "character": character, "emotion": (line or {}).get("emotion") or entry.get("emotion") or "", "quality": found.get(item["id"]), "produced": item["id"] in produced,
            "accepted": bool(accepted.get(item["id"])) and accepted[item["id"]] == item["audio_sha256"], "accepted_before": item["id"] in accepted, "metrics": metrics.get(item["audio_sha256"]),
            "similarity": ((found.get(item["id"]) or {}).get("metrics") or {}).get("similarity"),
        })
    return result


def _state(item: dict[str, Any], drift: dict[str, Any], mock: bool) -> tuple[str, list[str], str | None]:
    if item["state"] == "failed":
        return "failed", [item["error"] or "Üretim tamamlanmadı."], "high"
    if item["state"] in ("queued", "running"):
        return "working", ["Kuyrukta." if item["state"] == "queued" else "Şu an üretiliyor."], None
    if item["state"] != "done":
        return ("stale", ["Metin, ses veya ayar değişti; eldeki kayıt eski hâline ait."], "high") if item["produced"] else ("missing", ["Bu satır henüz üretilmedi."], None)
    report = item["quality"]
    findings = [finding for finding in (report or {}).get("findings", []) if finding["confidence"] != "low" or finding["severity"] == "major"]
    order = {"high": 0, "medium": 1, "low": 2}
    findings.sort(key=lambda finding: (order.get(finding["confidence"], 3), finding["severity"] != "major"))
    reasons = [finding.get("message") or finding["label"] for finding in findings]
    drifting = [finding["message"] for finding in drift["findings"]] if drift["status"] == "check" else []
    best = findings[0]["confidence"] if findings else None
    if mock:
        return "mock", ["Sentetik ton; gerçek motorla üretilmedi."], None
    if item["accepted"]:
        return "accepted", ["Bu kaydı dinleyip onayladınız.", *reasons, *drifting], None
    verdict = (report or {}).get("verdict")
    if verdict == "problem":
        return "problem", reasons + drifting, best
    if verdict == "suspect" or (drifting and verdict == "ok"):
        return "suspect", reasons + drifting, best or "low"
    if verdict == "ok":
        return "ok", ["Metin ve ses denetimi temiz. İnsan onayı değildir."], None
    return "unchecked", ["Yalnız ses ölçüldü; metin karşılaştırılmadı." if verdict == "audio_only" else "Denetim yapılmadı.", *drifting], None


def board(service: StudioService, slug: str) -> dict[str, Any]:
    project = service.open(slug)
    items, mock = rows(project), project.settings.engine_id == "mock"
    drift = continuity.analyse(items)
    known = [item["duration_s"] / len(item["spoken_text"]) for item in items if item["duration_s"] and item["spoken_text"]]
    pace = sorted(known)[len(known) // 2] if known else 0.065
    lines, groups = [], {}
    for item in items:
        state, reasons, confidence = _state(item, drift[item["id"]], mock)
        lines.append({
            "id": item["id"], "name": item["name"], "character": item["character"], "language": item["language"], "chapter_id": item["chapter_id"], "chapter": item["chapter_title"], "emotion": item["emotion"], "state": state,
            "reasons": reasons, "confidence": confidence, "text": item["source_text"][:TEXT], "weight": round(item["duration_s"] or len(item["spoken_text"]) * pace, 2), "duration_s": item["duration_s"], "takes": None,
            "selected_take": item["selected_take"], "cache_key": item["cache_key"], "audio_path": item["audio_path"], "continuity": drift[item["id"]], "acceptance_outdated": item["accepted_before"] and not item["accepted"],
        })
        key = f"{item['character']}|{item['language']}" if project.kind == "game" else str(item["chapter_id"])
        group = groups.setdefault(key, {"key": key, "label": item["character"] if project.kind == "game" else item["chapter_title"], "language": item["language"] if project.kind == "game" else None, "ids": [], "counts": {}})
        group["ids"].append(item["id"])
        group["counts"][state] = group["counts"].get(state, 0) + 1
    counts = {name: sum(line["state"] == name for line in lines) for name in STATES}
    measured = sum(1 for item in items if item["metrics"])
    finished = [item for item in items if item["state"] == "done"]
    return {
        "name": project.name, "kind": project.kind, "engine": project.settings.engine_id, "mock": mock, "running": service.is_running(slug), "states": STATES, "note": NOTE, "counts": counts, "total": len(lines), "ready": len(finished),
        "groups": list(groups.values()), "lines": lines, "continuity": {"measured": measured, "waiting": len({item["audio_sha256"] for item in finished if not item["metrics"]})},
    }


def measure(service: StudioService, slug: str, progress: Any = None) -> dict[str, Any]:
    project = service.open(slug)
    return {"measured": continuity.measure(project, project.segments(), progress)}


def accept(service: StudioService, slug: str, segment_ids: list[int], accepted: bool = True) -> int:
    """A person's yes for these exact WAVs; new audio makes it outdated. Works for books and games."""
    project = service.open(slug)
    try:
        if project.kind == "game":
            return line_store.approve(project, segment_ids, accepted)
        if accepted:
            line_store.refuse_test_audio(project)
    except line_store.LineError as exc:
        raise StudioError(str(exc)) from exc
    chosen = [item for item in project.segments() if item["id"] in set(segment_ids)]
    if accepted and any(item["state"] != "done" for item in chosen):
        raise StudioError("Yalnız sesi hazır satırlar onaylanabilir.")
    with project.store.transaction() as db:
        for item in chosen:
            if accepted:
                db.execute("INSERT OR REPLACE INTO acceptance (segment_id, sha256, created_at) VALUES (?, ?, ?)", (item["id"], item["audio_sha256"], utc_now_iso()))
            else:
                db.execute("DELETE FROM acceptance WHERE segment_id = ?", (item["id"],))
    return len(chosen)
