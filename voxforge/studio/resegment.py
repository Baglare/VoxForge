"""Try the other segmentation on a copy of a book project (VF-033 C).

The original project is never re-cut. The copy keeps every line whose text stays the same,
together with its audio, takes, reading and acceptance; only lines whose borders move start
without audio. Both projects can then be listened to side by side.
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from voxforge.runs import utc_now_iso
from voxforge.studio.project import StudioProject, _transformations_json
from voxforge.studio.service import StudioError, StudioService
from voxforge.text import entries_for, lexicon_spans, normalize_text, segment_text
from voxforge.text.dialogue import starts_dialogue_line
from voxforge.text.semantic import MODES, REASONS, semantic_units


def _pieces(text: str, mode: str, limit: int, language: str, protected: list[tuple[int, int]] | None) -> list[tuple[str, str]]:
    if mode == "semantic":
        return [(text[unit.segment.start : unit.segment.end], unit.reason) for unit in semantic_units(text, limit, language=language, protected=protected)]
    return [(text[item.start : item.end], "sentence") for item in segment_text(text, limit, protected=protected)]


def _changes(project: StudioProject, mode: str) -> list[dict[str, Any]]:
    """Runs of neighbouring lines that would be cut differently, with their new texts."""
    settings, items = project.settings, project.segments()
    with project.store.connect() as db:
        fixed = {row[0] for row in db.execute("SELECT split_from FROM segment WHERE split_from IS NOT NULL")}
        fixed |= {row[0] for row in db.execute("SELECT id FROM segment WHERE split_from IS NOT NULL")}
        names = bool(db.execute("SELECT source_format FROM project WHERE id = 1").fetchone()[0])
    groups: list[list[dict[str, Any]]] = []
    for item in items:
        key = (item["chapter_id"], item["paragraph"], item["id"] in fixed or bool(item["pronunciation_source"]), item["language"])
        if not groups or groups[-1][0]["_key"] != key:
            groups.append([])
        groups[-1].append({**item, "_key": key})
    result = []
    for group in groups:
        if group[0]["_key"][2]:  # elle bölünen veya etiketi çıkarılan satır olduğu gibi kalır
            continue
        text = ""
        for item in group:
            text += ("\n" if starts_dialogue_line(item["source_text"]) else " " if text else "") + item["source_text"]
        text = text.strip()
        language = group[0]["language"]
        found = _pieces(text, mode, settings.max_chars, language, lexicon_spans(text, settings.lexicon_entries()) if names else None)
        old, new = [" ".join(item["source_text"].split()) for item in group], [" ".join(piece.split()) for piece, _ in found]
        for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
            if tag != "equal":
                result.append({"old": group[a:b], "new": found[c:d]})
    return result


def plan(service: StudioService, slug: str, mode: str) -> dict[str, Any]:
    """What the copy would look like. Writes nothing."""
    project = service.open(slug)
    if mode not in MODES:
        raise StudioError("Bilinmeyen bölme yöntemi.")
    if project.kind != "book":
        raise StudioError("Yalnız kitap ve metin projeleri yeniden bölünür; oyun ve dublaj satırlarının kimliği sabittir.")
    changes, items = _changes(project, mode), project.segments()
    touched = [item for change in changes for item in change["old"]]
    manual = sum(any(entry.get("rule") == "manual" for entry in item["transformations"]) for item in touched)
    return {
        "mode": mode, "label": MODES[mode], "now": project.settings.segmentation, "lines": len(items), "lines_after": len(items) - len(touched) + sum(len(change["new"]) for change in changes),
        "kept": len(items) - len(touched), "kept_audio": sum(item["state"] == "done" for item in items) - sum(item["state"] == "done" for item in touched), "new_audio": sum(len(change["new"]) for change in changes),
        "manual_readings_lost": manual,
        "examples": [{"before": [item["source_text"] for item in change["old"]], "after": [{"text": " ".join(text.split()), "reason": REASONS[why]} for text, why in change["new"]]} for change in changes[:40]],
    }


def make_copy(service: StudioService, slug: str, mode: str, name: str) -> str:
    if service.is_running(slug):
        raise StudioError("Kopya almak için üretimi duraklatın.")
    if not plan(service, slug, mode)["new_audio"]:
        raise StudioError("Bu metinde iki yöntem aynı sonucu veriyor; kopya gerekmez.")
    bundle = service.backup(slug)
    try:
        copy = service.restore(bundle, name)
    finally:
        bundle.unlink(missing_ok=True)  # yalnız bu çağrının az önce yazdığı ara yedek
    _apply(service.open(copy), mode)
    return copy


def _apply(project: StudioProject, mode: str) -> None:
    changes, now = _changes(project, mode), utc_now_iso()
    with project.store.transaction() as db:
        settings = project._read_settings(db)
        settings.segmentation = mode
        entries = settings.lexicon_entries()
        order = [row[0] for row in db.execute("SELECT id FROM segment ORDER BY ord")]
        for change in changes:
            first, removed = change["old"][0], [item["id"] for item in change["old"]]
            voices = {item["voice_id"] for item in change["old"]}
            shared = first["voice_id"] if len(voices) == 1 else None
            added = []
            for text, _ in change["new"]:
                # ses karışıksa yeni parça, metnini en çok taşıyan eski satırın sesini alır
                owner = first if len(voices) == 1 else max(change["old"], key=lambda item: difflib.SequenceMatcher(None, item["source_text"], text, autojunk=False).find_longest_match().size)
                voice = shared if len(voices) == 1 else owner["voice_id"]
                result = normalize_text(" ".join(text.split()), entries_for(entries, voice), first["language"])
                added.append(db.execute(
                    "INSERT INTO segment (ord, paragraph, source_text, spoken_text, transformations_json, voice_id, language, style, updated_at, chapter_id) VALUES (0, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (first["paragraph"], text, result.spoken, _transformations_json(result), voice, db.execute("SELECT language FROM segment WHERE id = ?", (first["id"],)).fetchone()[0], owner["style"], now, first["chapter_id"]),
                ).lastrowid)
            at = order.index(removed[0])
            order[at : at + len(removed)] = added
            change["removed"] = removed
        for change in changes:  # yeni satırlar eklendikten sonra: SQLite eski kimliği yeni satıra vermesin
            for key in change["removed"]:
                db.execute("DELETE FROM segment WHERE id = ?", (key,))
                db.execute("DELETE FROM edl WHERE key IN (?, ?)", (f"clip:{key}", f"slot:{key}"))
        db.execute("DELETE FROM edl_log")
        db.execute("DELETE FROM direction_log")
        db.executemany("UPDATE segment SET ord = ? WHERE id = ?", list(enumerate(order)))
        db.execute("UPDATE project SET settings_json = ? WHERE id = 1", (json.dumps(vars(settings), ensure_ascii=False),))
