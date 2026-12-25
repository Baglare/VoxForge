"""Game lines inside a Studio project (VF-027): import plan, identity, state and approval.

A line is an ordinary segment plus a stable identity ``line_id + language + variant``. Reading
a file never changes the project: ``plan_import`` reports what would happen, and ``apply_import``
runs only with the token of that exact file and project state. Lines missing from a new file
are reported and kept; takes are never deleted.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any, Iterable

from voxforge.audio.effects import DEVICE_PRESETS, chain_hash, validate_chain
from voxforge.runs import utc_now_iso
from voxforge.studio.project import StudioProject, engine_supports_style
from voxforge.text import LANGUAGES, entries_for, normalize_text

COLUMNS = (
    "line_id", "character_id", "language", "source_text", "spoken_text", "emotion", "delivery_hint", "variant",
    "target_duration_ms", "device_preset", "voice_version", "engine_variant",
)
REQUIRED = ("line_id", "character_id", "source_text")
NOTE_FIELDS = ("emotion", "delivery_hint", "target_duration_ms", "device_preset")  # sesi değiştirmez
MAX_IMPORT_BYTES = 8 * 1024 * 1024
MAX_ROWS = 20_000
MAX_LINE_CHARS = 2000
_ID = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?")
_VARIANT = re.compile(r"(?:[A-Za-z0-9][A-Za-z0-9-]{0,31})?")
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?", re.IGNORECASE)


class LineError(ValueError):
    """User-facing import problem."""


def valid_id(value: str) -> bool:
    """Safe as a file name on Windows and unambiguous with the ``__`` separator."""
    return bool(_ID.fullmatch(value)) and ".." not in value and "__" not in value and not _DEVICE.fullmatch(value)


def line_key(line_id: str, language: str, variant: str) -> tuple[str, str, str]:
    return line_id.casefold(), language, variant.casefold()  # Windows dosya adları harf büyüklüğünü ayırmaz


def file_stem(line: dict[str, Any]) -> str:
    return "__".join(part for part in (line["line_id"], line["language"], line["variant"]) if part)


# ---- reading ---------------------------------------------------------------------------------
def read_rows(data: bytes, suffix: str) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """``(rows, columns, warnings)``; every row keeps its position in the file as ``_row``."""
    if len(data) > MAX_IMPORT_BYTES:
        raise LineError("Replik dosyası en fazla 8 MB olabilir.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise LineError("Dosya UTF-8 olmalı. Excel'de \"CSV UTF-8\" biçimiyle kaydedin.") from exc
    if suffix.lower() == ".json":
        try:
            content = json.loads(text)
        except (ValueError, RecursionError) as exc:
            raise LineError(f"JSON okunamadı: {exc}") from exc
        items = content.get("lines") if isinstance(content, dict) else content
        if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
            raise LineError("JSON bir replik listesi veya {\"lines\": [...]} olmalı.")
        rows = [{**item, "_row": number} for number, item in enumerate(items, start=1)]
        columns = list(dict.fromkeys(key for item in items for key in item))
    elif suffix.lower() == ".csv":
        header = text.split("\n", 1)[0]
        delimiter = max(",;\t", key=header.count)
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        rows = []
        try:
            columns = [name.strip() for name in next(reader, [])]
            if len(set(columns)) != len(columns):
                raise LineError("CSV başlığında aynı sütun iki kez var.")
            for values in reader:
                if not any(value.strip() for value in values):
                    continue
                row: dict[str, Any] = {"_row": reader.line_num}
                if len(values) != len(columns):
                    row["_error"] = f"{len(columns)} sütun bekleniyor, {len(values)} var."
                row.update(zip(columns, map(read_cell, values)))
                rows.append(row)
        except csv.Error as exc:
            raise LineError(f"CSV satır {reader.line_num}: {exc}") from exc
    else:
        raise LineError("Yalnız CSV veya JSON içe aktarılır.")
    if not rows:
        raise LineError("Dosyada replik yok.")
    if len(rows) > MAX_ROWS:
        raise LineError(f"Bir dosyada en fazla {MAX_ROWS} replik olabilir.")
    missing = [name for name in REQUIRED if name not in columns]
    if missing:
        raise LineError(f"Zorunlu sütun eksik: {', '.join(missing)}")
    unknown = [name for name in columns if name not in COLUMNS]
    return rows, columns, [f"Tanınmayan sütunlar alınmadı: {', '.join(unknown)}"] if unknown else []


def _check_row(row: dict[str, Any], columns: list[str], project_language: str, engine_id: str, presets: set[str]) -> tuple[dict[str, Any], list[str]]:
    errors = [row["_error"]] if row.get("_error") else []
    values: dict[str, Any] = {"_row": row["_row"]}
    for name in COLUMNS:
        value = row.get(name)
        if value is not None and not isinstance(value, (str, int, float)) or isinstance(value, bool):
            errors.append(f"{name} metin veya sayı olmalı.")
            value = None
        values[name] = "" if value is None else str(value).strip()
    if not valid_id(values["line_id"]):
        errors.append("line_id yalnız harf, rakam, nokta, tire ve tek alt çizgi içerebilir (en çok 64 karakter).")
    if not valid_id(values["character_id"]):
        errors.append("character_id geçersiz.")
    if not _VARIANT.fullmatch(values["variant"]) or _DEVICE.fullmatch(values["variant"] or "x"):
        errors.append("variant yalnız harf, rakam ve tire içerebilir (en çok 32 karakter).")
    values["language"] = values["language"].lower() or project_language
    if values["language"] not in LANGUAGES:
        errors.append(f"Desteklenmeyen dil: {values['language']}")
    for name, label in (("source_text", "Metin"), ("spoken_text", "Okunuş")):
        values[name] = " ".join(values[name].split())
        if len(values[name]) > MAX_LINE_CHARS:
            errors.append(f"{label} en fazla {MAX_LINE_CHARS} karakter olabilir.")
    if not values["source_text"]:
        errors.append("source_text boş.")
    for name in ("emotion", "delivery_hint"):
        values[name] = " ".join(values[name].split())
        if len(values[name]) > 160:
            errors.append(f"{name} en fazla 160 karakter olabilir.")
    target = values["target_duration_ms"]
    values["target_duration_ms"] = None
    if target:
        try:
            number = float(target)
            if number != int(number) or not 100 <= number <= 600_000:
                raise ValueError
            values["target_duration_ms"] = int(number)
        except (ValueError, OverflowError):
            errors.append("target_duration_ms 100 ile 600000 arasında tam sayı olmalı.")
    values["device_preset"] = values["device_preset"] or "clean"
    if values["device_preset"] not in presets:
        errors.append(f"Bilinmeyen efekt: {values['device_preset']}")
    if values["engine_variant"] and values["engine_variant"] != engine_id:
        errors.append(f"Bu proje {engine_id} kullanıyor. {values['engine_variant']} için ayrı proje açın.")
    return values, errors


# ---- project state ---------------------------------------------------------------------------
def effect_presets(project: StudioProject) -> dict[str, dict[str, Any]]:
    presets = {key: {"key": key, "label": item["label"], "chain": item["chain"], "builtin": True} for key, item in DEVICE_PRESETS.items()}
    with project.store.connect() as db:
        for row in db.execute("SELECT * FROM effect_preset ORDER BY key"):
            presets[row["key"]] = {"key": row["key"], "label": row["label"], "chain": json.loads(row["chain_json"]), "builtin": False}
    return presets


def save_effect_preset(project: StudioProject, key: str, label: str, chain: Any) -> None:
    label = " ".join((label or "").split())
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,31}", key or "") or key in DEVICE_PRESETS:
        raise LineError("Efekt kimliği küçük harf, rakam, tire veya alt çizgi içermeli ve hazır bir efektin adı olmamalı.")
    if not label or len(label) > 60:
        raise LineError("Efekt adı 1 ile 60 karakter arasında olmalı.")
    try:
        chain_hash(chain)
        checked = json.dumps(validate_chain(chain))
    except ValueError as exc:
        raise LineError(str(exc)) from exc
    with project.store.transaction() as db:
        db.execute(
            "INSERT INTO effect_preset (key, label, chain_json) VALUES (?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET label = excluded.label, chain_json = excluded.chain_json", (key, label, checked),
        )


def lines(project: StudioProject) -> list[dict[str, Any]]:
    """Every line with its segment state, chosen audio, quality verdict and approval."""
    segments = {item["id"]: item for item in project.segments()}
    settings = project.settings
    voices = project.voices()
    with project.store.connect() as db:
        db.execute("BEGIN")
        rows = db.execute(
            "SELECT line.*, line_character.voice_key FROM line JOIN line_character ON line_character.id = line.character_id"
        ).fetchall()
        produced = {row[0] for row in db.execute("SELECT DISTINCT segment_id FROM artifact")}
        audio = {}
        for item in segments.values():
            if item["state"] == "done":
                table, row_id = ("take", item["selected_take"]) if item["selected_take"] else ("artifact", item["artifact_id"])
                audio[item["id"]] = db.execute(f"SELECT quality_json, synthesis_json FROM {table} WHERE id = ?", (row_id,)).fetchone()
    result = []
    for row in rows:
        item = segments[row["segment_id"]]
        found = audio.get(item["id"])
        quality = json.loads(found["quality_json"] or "null") if found else None
        synthesis = json.loads(found["synthesis_json"] or "{}") if found else {}
        voice = voices.get(row["voice_key"])
        approved = bool(row["approved_sha256"]) and row["approved_sha256"] == item["audio_sha256"]
        verdict = (quality or {}).get("verdict")
        result.append({
            "segment_id": item["id"], "ord": item["ord"], "line_id": row["line_id"], "language": row["language"], "variant": row["variant"],
            "character_id": row["character_id"], "source_text": item["source_text"], "spoken_text": item["spoken_text"],
            "transformations": item["transformations"],
            "manual_reading": any(change.get("rule") == "manual" for change in item["transformations"]),
            "emotion": row["emotion"], "delivery_hint": row["delivery_hint"], "style": item["style"],
            "style_supported": engine_supports_style(settings.engine_id),
            "target_duration_ms": row["target_duration_ms"], "device_preset": row["device_preset"],
            "voice_key": row["voice_key"], "voice_name": voice["name"] if voice else None,
            "voice_version": (voice or {}).get("design_version"),
            "engine_variant": settings.engine_id, "state": item["state"], "error": item["error"], "cache_key": item["cache_key"],
            "changed": item["state"] != "done" and item["id"] in produced,
            "audio_path": item["audio_path"], "audio_sha256": item["audio_sha256"],
            "duration_ms": round(item["duration_s"] * 1000) if item["duration_s"] is not None else None,
            "selected_take": item["selected_take"], "verdict": verdict, "quality": quality, "synthesis": synthesis,
            "approved": approved, "approval_outdated": bool(row["approved_sha256"]) and not approved,
            "needs_review": item["state"] == "done" and not approved and verdict != "ok",
        })
    return sorted(result, key=lambda line: line["ord"])


def filter_lines(items: Iterable[dict[str, Any]], *, language: str = "", character: str = "", state: str = "", search: str = "") -> list[dict[str, Any]]:
    """``state``: a job state, or changed / review / approved / no_voice."""
    needle = search.casefold().strip()
    flags = {"changed": "changed", "review": "needs_review", "approved": "approved"}

    def keep(line: dict[str, Any]) -> bool:
        return (
            (not language or line["language"] == language) and (not character or line["character_id"] == character)
            and (not state or (line["voice_key"] is None if state == "no_voice" else line[flags[state]] if state in flags else line["state"] == state))
            and (not needle or any(needle in line[name].casefold() for name in ("line_id", "source_text", "spoken_text", "character_id")))
        )

    return [line for line in items if keep(line)]


# ---- import ----------------------------------------------------------------------------------
def _token(data: bytes, existing: list[dict[str, Any]]) -> str:
    state = [[line[name] for name in ("line_id", "language", "variant", "character_id", "source_text", "spoken_text", *NOTE_FIELDS)] for line in existing]
    return hashlib.sha256(data + json.dumps(state, ensure_ascii=False).encode("utf-8")).hexdigest()


def plan_import(project: StudioProject, data: bytes, suffix: str) -> dict[str, Any]:
    """What the file would do, row by row. Nothing is written."""
    rows, columns, warnings = read_rows(data, suffix)
    settings = project.settings
    presets = set(effect_presets(project))
    existing = lines(project)
    current = {line_key(line["line_id"], line["language"], line["variant"]): line for line in existing}
    checked = [_check_row(row, columns, settings.language, settings.engine_id, presets) for row in rows]
    keys = [line_key(values["line_id"], values["language"], values["variant"]) for values, _ in checked]
    voices = {line["character_id"]: line["voice_version"] for line in existing if line["voice_key"]}
    entries, valid = settings.lexicon_entries(), []
    speaking = {line["character_id"]: line["voice_key"] for line in existing}
    report: list[dict[str, Any]] = []
    for (values, errors), key in zip(checked, keys):
        if keys.count(key) > 1:
            others = ", ".join(str(other["_row"]) for (other, _), k in zip(checked, keys) if k == key and other is not values)
            errors.append(f"Aynı kimlik (line_id, dil, variant) başka satırda da var: {others}")
        old = current.get(key)
        action, changes = "error", []
        if not errors:
            if old is None:
                action = "new"
            else:
                for name in ("character_id", "source_text", *NOTE_FIELDS):
                    if name in columns and values[name] != old[name]:
                        changes.append(name)
                if values["spoken_text"]:
                    if values["spoken_text"] != old["spoken_text"]:
                        changes.append("spoken_text")
                elif "spoken_text" in columns and old["manual_reading"] and "source_text" not in changes:
                    pass  # uygulamada elle düzeltilen okunuş, boş hücreyle silinmez
                action = "changed" if changes else "same"
            valid.append((values, old, action, changes))
        notes = []
        wanted = values["voice_version"]
        if wanted and voices.get(values["character_id"], wanted) != wanted:
            notes.append("voice_version, karaktere şu an bağlı sürümden farklı; bağlı ses değişmez.")
        spoken = values["spoken_text"] or (normalize_text(values["source_text"], entries_for(entries, speaking.get(values["character_id"])), values["language"]).spoken if not errors else "")
        report.append({
            "row": values["_row"], "action": action, "line_id": values["line_id"], "language": values["language"], "variant": values["variant"],
            "character_id": values["character_id"], "source_text": values["source_text"], "spoken_text": spoken, "changes": changes,
            "audio_changes": bool(set(changes) - set(NOTE_FIELDS)), "errors": errors, "notes": notes,
        })
    seen = set(keys)
    absent = [file_stem(line) for key, line in current.items() if key not in seen]
    counts = {name: sum(item["action"] == name for item in report) for name in ("new", "changed", "same", "error")}
    return {
        "token": _token(data, existing), "rows": report, "counts": counts, "warnings": warnings, "absent": absent,
        "characters": sorted({values["character_id"] for values, *_ in valid} - {line["character_id"] for line in existing}), "_valid": valid,
    }


def apply_import(project: StudioProject, data: bytes, suffix: str, token: str) -> dict[str, int]:
    """Write the valid rows of a plan the user has seen; invalid rows stay out."""
    plan = plan_import(project, data, suffix)
    if plan["token"] != token:
        raise LineError("Dosya veya proje önizlemeden sonra değişti. Önizlemeyi yenileyin.")
    settings = project.settings
    entries = settings.lexicon_entries()
    now = utc_now_iso()
    with project.store.transaction() as db:
        position = db.execute("SELECT COALESCE(MAX(ord), -1) + 1 FROM segment").fetchone()[0]
        for values, old, action, changes in plan["_valid"]:
            if action == "same":
                continue
            db.execute("INSERT OR IGNORE INTO line_character (id) VALUES (?)", (values["character_id"],))
            voice = db.execute("SELECT voice_key FROM line_character WHERE id = ?", (values["character_id"],)).fetchone()[0]
            if values["spoken_text"]:
                spoken = values["spoken_text"]
                transformations = json.dumps([{"rule": "manual", "original": None, "spoken": spoken}], ensure_ascii=False)
            else:
                result = normalize_text(values["source_text"], entries_for(entries, voice), values["language"])
                spoken = result.spoken
                transformations = json.dumps([vars(item) for item in result.transformations], ensure_ascii=False)
            if old is None:
                segment_id = db.execute(
                    "INSERT INTO segment (ord, paragraph, source_text, spoken_text, transformations_json, voice_id, language, updated_at, chapter_id)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)",
                    (position, position, values["source_text"], spoken, transformations, voice, values["language"], now),
                ).lastrowid
                position += 1
                db.execute(
                    "INSERT INTO line (segment_id, line_id, language, variant, character_id, emotion, delivery_hint, target_duration_ms, device_preset)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (segment_id, values["line_id"], values["language"], values["variant"], values["character_id"], *(values[name] for name in NOTE_FIELDS)),
                )
                continue
            segment_id = old["segment_id"]
            for name in NOTE_FIELDS:
                if name in changes:
                    db.execute(f"UPDATE line SET {name} = ? WHERE segment_id = ?", (values[name], segment_id))
            if "character_id" in changes:
                own = project.follows_lexicon(db, segment_id)
                db.execute("UPDATE line SET character_id = ? WHERE segment_id = ?", (values["character_id"], segment_id))
                db.execute("UPDATE segment SET voice_id = ?, updated_at = ? WHERE id = ?", (voice, now, segment_id))
                if own:
                    project.read_again(db, segment_id)
            if {"source_text", "spoken_text"} & set(changes):
                db.execute(
                    "UPDATE segment SET source_text = ?, spoken_text = ?, transformations_json = ?, pronunciation_source = NULL, updated_at = ? WHERE id = ?",
                    (values["source_text"], spoken, transformations, now, segment_id),
                )
            if set(changes) - set(NOTE_FIELDS):
                db.execute(
                    "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'", (now, segment_id),
                )
    return plan["counts"]


# ---- small edits -----------------------------------------------------------------------------
def update_notes(project: StudioProject, segment_ids: Iterable[int], changes: dict[str, Any]) -> int:
    """Bulk edit of fields that do not touch the clean audio."""
    unknown = set(changes) - set(NOTE_FIELDS)
    if unknown or not changes:
        raise LineError("Bu alanlar toplu değiştirilemez.")
    values = {}
    for name, value in changes.items():
        if name == "target_duration_ms":
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 100 <= value <= 600_000):
                raise LineError("Hedef süre 100 ile 600000 ms arasında olmalı.")
        elif not isinstance(value, str) or len(value) > 160:
            raise LineError(f"{name} en fazla 160 karakterlik metin olmalı.")
        elif name == "device_preset" and value not in effect_presets(project):
            raise LineError(f"Bilinmeyen efekt: {value}")
        else:
            value = " ".join(value.split())
        values[name] = value
    assignments = ", ".join(f"{name} = ?" for name in values)
    with project.store.transaction() as db:
        return sum(
            db.execute(f"UPDATE line SET {assignments} WHERE segment_id = ?", (*values.values(), segment_id)).rowcount for segment_id in segment_ids
        )


def assign_character(project: StudioProject, character_id: str, voice_key: str | None) -> int:
    """All lines of a character speak with one voice; other characters are untouched."""
    with project.store.transaction() as db:
        if voice_key is not None and not db.execute("SELECT 1 FROM voice WHERE key = ?", (voice_key,)).fetchone():
            raise LineError("Ses bulunamadı.")
        if not db.execute("UPDATE line_character SET voice_key = ? WHERE id = ?", (voice_key, character_id)).rowcount:
            raise LineError(f"Karakter bulunamadı: {character_id}")
        ids = [row[0] for row in db.execute("SELECT segment_id FROM line WHERE character_id = ?", (character_id,))]
    return project.assign_voice(ids, voice_key)


def refuse_test_audio(project: StudioProject) -> None:
    if project.settings.engine_id == "mock":
        raise LineError("Deneme sesi onaylanamaz. Onay, gerçek motorla üretilmiş ve dinlenmiş ses içindir.")


def approve(project: StudioProject, segment_ids: Iterable[int], approved: bool = True) -> int:
    """Approval belongs to one exact WAV; another take or a new text makes it outdated."""
    if approved:
        refuse_test_audio(project)
    wanted = set(segment_ids)
    changed = 0
    items = [line for line in lines(project) if line["segment_id"] in wanted]
    if approved and any(line["state"] != "done" for line in items):
        raise LineError("Yalnız sesi hazır replikler onaylanabilir.")
    with project.store.transaction() as db:
        for line in items:
            changed += db.execute(
                "UPDATE line SET approved_sha256 = ?, approved_at = ? WHERE segment_id = ?",
                (line["audio_sha256"] if approved else None, utc_now_iso() if approved else None, line["segment_id"]),
            ).rowcount
    return changed


def sheet_cell(value: Any) -> Any:
    """Text a spreadsheet would run as a formula gets a leading apostrophe; ``read_cell`` takes it off again."""
    return f"'{value}" if isinstance(value, str) and re.match(r"'*[=+\-@\t]", value) else value


def read_cell(value: str) -> str:
    return value[1:] if re.match(r"'+[=+\-@\t]", value) else value


def export_rows(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Same columns as the import, so a file can go out and come back unchanged."""
    return [{
        **{name: line[name] for name in COLUMNS}, "spoken_text": line["spoken_text"] if line["manual_reading"] else "",
        "target_duration_ms": "" if line["target_duration_ms"] is None else line["target_duration_ms"],
        "voice_version": line["voice_version"] or "", "engine_variant": line["engine_variant"],
    } for line in items]


def write_table(path: Path, rows: list[dict[str, Any]], columns: Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".json":
        path.write_text(json.dumps({"schema_version": 1, "lines": rows}, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
        return
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore")
        writer.writeheader()
        writer.writerows({name: sheet_cell(value) for name, value in row.items()} for row in rows)
