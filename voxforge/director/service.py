"""Director on top of Studio: suggestions, manual edits, approval, undo and redo (VF-028).

The source text is never edited. Approved, rejected and hand-edited lines are locked, so a new
analysis only touches open suggestions. Approval applies what the engine can really do (voice,
language, pause); emotion, emphasis and tempo stay notes unless the user turns on the
experimental written instruction of VoxCPM2.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from voxforge.director.llm import LocalModel, suggest
from voxforge.director.rules import analyse
from voxforge.director.schema import DELIVERIES, EMOTIONS, NARRATOR, TEMPOS, DirectorError, validate_entry
from voxforge.runs import utc_now_iso
from voxforge.studio.project import StudioProject, engine_supports_style
from voxforge.studio.service import StudioError, StudioService
from voxforge.text import entries_for, normalize_text
from voxforge.voices.characters import STYLES, CharacterError, CharacterLibrary

APPLIED = ("voice_id", "language", "style", "spoken_text", "transformations_json", "pronunciation_source")
_TR_EMOTION = {
    "calm": "sakin", "joy": "sevinçli", "sadness": "üzgün", "anger": "öfkeli", "fear": "korkulu", "tension": "gergin",
    "surprise": "şaşkın", "irony": "alaycı",
}
_TR_DELIVERY = {"whisper": "fısıltıyla", "mutter": "mırıldanarak", "shout": "yüksek sesle"}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def style_instruction(entry: dict[str, Any]) -> str | None:
    """Turkish wording: in the VF-022 pilot it stayed closer to the speaker than English wording."""
    words = []
    if entry["emotion"] in _TR_EMOTION:
        words.append(("çok " if entry["intensity"] == 3 else "hafif " if entry["intensity"] == 1 else "") + _TR_EMOTION[entry["emotion"]])
    if entry["delivery"] in _TR_DELIVERY:
        words.append(_TR_DELIVERY[entry["delivery"]])
    if entry["tempo"] != "normal":
        words.append("yavaş" if entry["tempo"] == "slow" else "hızlı")
    return ", ".join(words) + " konuş" if words else None


def controls(engine_id: str) -> dict[str, str]:
    """What approval really changes for this engine."""
    style = "experimental" if engine_supports_style(engine_id) else "note"
    return {"speaker": "applied", "language": "applied", "pause": "applied", "emotion": style, "delivery": style, "tempo": style, "emphasis": "note"}


class Director:
    def __init__(self, service: StudioService, characters: CharacterLibrary | None = None) -> None:
        self.service = service
        self.characters = characters or CharacterLibrary(service.root)

    # ---- people --------------------------------------------------------------------------------
    def _people(self, project: StudioProject) -> dict[str, list[str]]:
        """Names the rules and the model may use: cards plus this project's voices."""
        people = self.characters.names()
        covered = {alias.casefold() for name, aliases in people.items() for alias in (name, *aliases)}
        linked = {version["id"] for card in self.characters.list() for version in card["versions"]}
        for voice in project.voices().values():
            if voice["design_version"] not in linked and voice["name"].casefold() not in covered:
                people[voice["name"]] = []
        return people

    def link_version(self, slug: str, card_id: str, version_id: str, preset: dict[str, Any] | None = None) -> str:
        """Copy one immutable card version into the project as a voice; reuses an existing copy."""
        project = self.service.open(slug)
        try:
            card, version = self.characters.get(card_id), self.characters.version(card_id, version_id)
        except CharacterError as exc:
            raise StudioError(str(exc)) from exc
        for key, voice in project.voices().items():
            if voice["design_version"] == version_id:
                return key
        base = card["name"] if card["preferred"].get(version["language"]) == version_id else f"{card['name']} · {STYLES[version['style']]}"
        taken = {voice["name"].casefold() for voice in project.voices().values()}
        name, number = base, 2
        while name.casefold() in taken:
            name, number = f"{base} ({version['language'].upper()} {number})", number + 1
        return self.service.add_voice(slug, name, Path(version["wav"]), preset, design_version=version_id)

    def resolve_voice(self, project: StudioProject, speaker: str, language: str, emotion: str | None, variants: bool) -> tuple[str | None, str | None]:
        """``(voice key, note)``. An acting variant is used only on request and in the same language."""
        voices = project.voices()
        wanted = speaker.casefold()
        card = next((c for c in self.characters.list() if wanted in {a.casefold() for a in (c["name"], *c["aliases"])}), None)
        if card:
            linked = {voice["design_version"]: key for key, voice in voices.items() if voice["design_version"]}
            versions = [version for version in card["versions"] if version["id"] in linked]
            if variants and emotion:
                match = next((v for v in versions if v["style"] == emotion and v["language"] == language), None)
                if match:
                    return linked[match["id"]], f"{STYLES[emotion]} kaydı seçildi."
            preferred = [card["preferred"].get(language), *card["preferred"].values()]
            for version_id in preferred:
                if version_id in linked:
                    other = next(v for v in versions if v["id"] == version_id)["language"] != language
                    return linked[version_id], "Bu dilde ana kayıt yok; başka dildeki kayıt kullanıldı." if other else None
        for key, voice in voices.items():
            if voice["name"].casefold() == wanted:
                return key, None
        return None, None

    # ---- reading -------------------------------------------------------------------------------
    def plan(self, slug: str) -> list[dict[str, Any]]:
        project = self.service.open(slug)
        with project.store.connect() as db:
            rows = {row["segment_id"]: row for row in db.execute("SELECT * FROM direction")}
        result = []
        for item in project.segments():
            row = rows.get(item["id"])
            outdated = bool(row) and row["source_sha256"] != _sha(item["source_text"])
            result.append({
                "segment_id": item["id"], "ord": item["ord"], "chapter_id": item["chapter_id"], "paragraph": item["paragraph"],
                "source_text": item["source_text"], "language": item["language"], "voice_id": item["voice_id"], "style": item["style"],
                "split_from": item["split_from"], "state": item["state"],
                "entry": json.loads(row["entry_json"]) if row else None, "origin": row["origin"] if row else None,
                "status": row["status"] if row else None, "locked": bool(row) and self._locked(row), "outdated": outdated,
            })
        return result

    @staticmethod
    def _locked(row: Any) -> bool:
        return row["status"] != "suggested" or row["origin"] == "manual"

    # ---- suggestions ---------------------------------------------------------------------------
    def analyse(self, slug: str) -> dict[str, int]:
        """Rule-based suggestions for every open line."""
        project = self.service.open(slug)
        lines = project.segments()
        people = self._people(project)
        entries = analyse(lines, people, project.settings.language)
        self._fill_game_lines(project, entries)
        return self._store(project, entries, "rules", "Kural önerileri")

    def suggest_with_model(self, slug: str, model: LocalModel, segment_ids: Iterable[int] | None = None) -> dict[str, int]:
        """Suggestions from a local LLM the user chose; on any failure nothing changes."""
        project = self.service.open(slug)
        wanted = None if segment_ids is None else set(segment_ids)
        locked = {item["segment_id"] for item in self.plan(slug) if item["locked"] and not item["outdated"]}
        lines = [item for item in project.segments() if item["id"] not in locked and (wanted is None or item["id"] in wanted)]
        if not lines:
            return {"written": 0, "locked": len(locked), "ambiguous": 0}
        people = self._people(project)
        entries = suggest(model, lines, set(people))
        rules = analyse(project.segments(), people, project.settings.language)
        for key, entry in entries.items():  # yerler (parça, vurgu, etiket) metinden gelir; model yer uyduramaz
            for name in ("emphasis", "label_end"):
                entry[name] = rules[key][name]
            if entry["kind"] == "mixed":
                entry["pieces"] = rules[key].get("pieces", [])
        self._fill_game_lines(project, entries)
        counts = self._store(project, entries, f"model:{model.name}", f"{model.name} önerileri")
        return {**counts, "locked": len(locked) + counts["locked"]}

    @staticmethod
    def _fill_game_lines(project: StudioProject, entries: dict[int, dict[str, Any]]) -> None:
        """A game line already says who speaks; its text cannot override that."""
        if project.kind != "game":
            return
        with project.store.connect() as db:
            for row in db.execute("SELECT segment_id, character_id FROM line"):
                if row["segment_id"] in entries:
                    entries[row["segment_id"]].update(
                        kind="dialogue", speaker=row["character_id"], candidates=[], pieces=[], label_end=0, confidence=1.0,
                        reason="Karakter, replik tablosundan.",
                    )

    def _store(self, project: StudioProject, entries: dict[int, dict[str, Any]], origin: str, label: str) -> dict[str, int]:
        now = utc_now_iso()
        written = skipped = ambiguous = 0
        with project.store.transaction() as db:
            texts = {row["id"]: row["source_text"] for row in db.execute("SELECT id, source_text FROM segment")}
            rows = {row["segment_id"]: row for row in db.execute("SELECT * FROM direction")}
            targets = {}
            for key, entry in entries.items():
                if key not in texts:
                    continue
                row = rows.get(key)
                if row and self._locked(row) and row["source_sha256"] == _sha(texts[key]):
                    skipped += 1
                    continue
                targets[key] = validate_entry(entry, texts[key])
            before = self._capture(db, targets)
            for key, entry in targets.items():
                self._put(db, key, entry, origin, "suggested", texts[key], now)
                written += 1
                ambiguous += entry["speaker"] is None
            self._log(db, label, before, self._capture(db, targets))
        return {"written": written, "locked": skipped, "ambiguous": ambiguous}

    # ---- decisions -----------------------------------------------------------------------------
    def edit(self, slug: str, segment_id: int, changes: dict[str, Any]) -> dict[str, Any]:
        """Manual correction; the line is locked against later suggestions."""
        project = self.service.open(slug)
        with project.store.transaction() as db:
            segment = db.execute("SELECT * FROM segment WHERE id = ?", (segment_id,)).fetchone()
            if segment is None:
                raise DirectorError("Satır bulunamadı.")
            row = db.execute("SELECT * FROM direction WHERE segment_id = ?", (segment_id,)).fetchone()
            current = json.loads(row["entry_json"]) if row and row["source_sha256"] == _sha(segment["source_text"]) else {}
            entry = {**current, **changes}
            if "speaker" in changes or "kind" in changes:
                entry["candidates"] = []
            if changes.get("kind") and changes["kind"] != "mixed":
                entry["pieces"] = []
            entry.update(confidence=1.0, reason="Elle düzenlendi.")
            entry = validate_entry(entry, segment["source_text"])
            before = self._capture(db, [segment_id])
            self._put(db, segment_id, entry, "manual", "suggested", segment["source_text"], utc_now_iso())
            self._log(db, "Elle düzenleme", before, self._capture(db, [segment_id]))
        return entry

    def approve(self, slug: str, segment_ids: Iterable[int], *, use_style: bool = False, use_variants: bool = False) -> dict[str, Any]:
        """Apply plan lines. Uncertain, unmatched, mixed or outdated lines are reported and left open."""
        project = self.service.open(slug)
        settings = project.settings
        if use_style and not engine_supports_style(settings.engine_id):
            raise DirectorError(f"{settings.engine_id} yazılı stil yönergesi almıyor; duygu yalnız not olarak kalır.")
        if use_style and settings.preset.get("ultimate"):
            raise DirectorError("Ultimate Cloning ile stil yönergesi birlikte kullanılamaz.")
        entries, game = settings.lexicon_entries(), project.kind == "game"
        skipped: list[dict[str, Any]] = []
        notes: list[dict[str, Any]] = []
        ready: dict[int, tuple[dict[str, Any], str | None]] = {}
        plan = {item["segment_id"]: item for item in self.plan(slug)}
        for key in dict.fromkeys(segment_ids):
            item = plan.get(key)
            entry = item["entry"] if item else None
            why = None
            voice = item["voice_id"] if item else None
            if entry is None:
                why = "Öneri yok."
            elif item["outdated"]:
                why = "Metin öneriden sonra değişti."
            elif entry["kind"] == "mixed":
                why = "Konuşma ve anlatı aynı satırda; önce bölün."
            elif not game and entry["kind"] == "narration" and entry["speaker"] == NARRATOR:
                voice = None
            elif not game and entry["speaker"] is None:
                why = "Konuşan belirsiz."
            elif not game:
                voice, note = self.resolve_voice(project, entry["speaker"], entry["language"] or settings.language, entry["emotion"], use_variants)
                if voice is None:
                    why = f"“{entry['speaker']}” için projede ses yok."
                elif note:
                    notes.append({"segment_id": key, "note": note})
            if why:
                skipped.append({"segment_id": key, "reason": why})
            else:
                ready[key] = (entry, voice)
        now = utc_now_iso()
        with project.store.transaction() as db:
            before = self._capture(db, ready)
            for key, (entry, voice) in ready.items():
                segment = db.execute("SELECT * FROM segment WHERE id = ?", (key,)).fetchone()
                if segment is None or _sha(segment["source_text"]) != _sha(plan[key]["source_text"]):
                    raise DirectorError("Metin onay sırasında değişti. Yenileyip tekrar deneyin.")
                language = segment["language"]
                if entry["language"] and not game:
                    language = None if entry["language"] == settings.language else entry["language"]
                values = {
                    "voice_id": voice, "language": language, "style": style_instruction(entry) if use_style else segment["style"],
                    "spoken_text": segment["spoken_text"], "transformations_json": segment["transformations_json"],
                    "pronunciation_source": segment["pronunciation_source"],
                }
                manual = any(change.get("rule") == "manual" for change in json.loads(segment["transformations_json"]))
                own_voice = voice != segment["voice_id"] and any(item.voice for item in entries) and project.follows_lexicon(db, key)
                if not manual and (entry["label_end"] or language != segment["language"] or own_voice):
                    text = " ".join((segment["source_text"][entry["label_end"]:] if entry["label_end"] else segment["pronunciation_source"] or segment["source_text"]).split())
                    result = normalize_text(text, entries_for(entries, voice), language or settings.language)
                    values.update(
                        spoken_text=result.spoken, transformations_json=json.dumps([vars(change) for change in result.transformations], ensure_ascii=False),
                        pronunciation_source=text if entry["label_end"] else segment["pronunciation_source"],
                    )
                self._write_segment(db, key, values, now)
                if entry["pause_after_ms"] is not None:
                    self._write_mix(db, key, pause=entry["pause_after_ms"] / 1000)
                db.execute("UPDATE direction SET status = 'approved', updated_at = ? WHERE segment_id = ?", (now, key))
            if ready:
                self._log(db, f"{len(ready)} satır onayı", before, self._capture(db, ready))
        return {"approved": len(ready), "skipped": skipped, "notes": notes}

    def set_status(self, slug: str, segment_ids: Iterable[int], status: str) -> int:
        """``rejected`` keeps a line out of later suggestions; ``suggested`` unlocks it."""
        if status not in ("rejected", "suggested"):
            raise DirectorError("Durum geçersiz.")
        project = self.service.open(slug)
        ids = list(dict.fromkeys(segment_ids))
        with project.store.transaction() as db:
            before = self._capture(db, ids)
            changed = 0
            for key in ids:
                changed += db.execute(
                    "UPDATE direction SET status = ?, origin = CASE WHEN ? = 'suggested' AND origin = 'manual' THEN 'manual-open' ELSE origin END,"
                    " updated_at = ? WHERE segment_id = ?", (status, status, utc_now_iso(), key),
                ).rowcount
            if changed:
                self._log(db, "Öneri reddi" if status == "rejected" else "Kilit açma", before, self._capture(db, ids))
        return changed

    def split(self, slug: str, segment_id: int, cuts: list[int] | None = None) -> list[int]:
        """Cut a mixed line at the suggested places, then suggest again for the new lines."""
        project = self.service.open(slug)
        if cuts is None:
            item = next((item for item in self.plan(slug) if item["segment_id"] == segment_id), None)
            pieces = item["entry"]["pieces"] if item and item["entry"] and not item["outdated"] else []
            if not pieces:
                raise DirectorError("Bu satır için bölme önerisi yok.")
            cuts = [piece[0] for piece in pieces[1:]]
        try:
            ids = project.split_segment(segment_id, cuts)
        except ValueError as exc:
            raise DirectorError(str(exc)) from exc
        self.analyse(slug)
        return ids

    def join(self, slug: str, segment_id: int) -> int:
        try:
            joined = self.service.open(slug).join_split(segment_id)
        except ValueError as exc:
            raise DirectorError(str(exc)) from exc
        self.analyse(slug)
        return joined

    # ---- undo ----------------------------------------------------------------------------------
    def history(self, slug: str) -> dict[str, Any]:
        with self.service.open(slug).store.connect() as db:
            last = db.execute("SELECT label FROM direction_log WHERE undone = 0 ORDER BY id DESC LIMIT 1").fetchone()
            following = db.execute("SELECT label FROM direction_log WHERE undone = 1 ORDER BY id LIMIT 1").fetchone()
        return {"undo": last["label"] if last else None, "redo": following["label"] if following else None}

    def undo(self, slug: str) -> dict[str, Any]:
        return self._step(slug, undo=True)

    def redo(self, slug: str) -> dict[str, Any]:
        return self._step(slug, undo=False)

    def _step(self, slug: str, *, undo: bool) -> dict[str, Any]:
        """Lines changed elsewhere since then are left as they are and reported."""
        project = self.service.open(slug)
        with project.store.transaction() as db:
            row = db.execute(
                "SELECT * FROM direction_log WHERE undone = 0 ORDER BY id DESC LIMIT 1" if undo else "SELECT * FROM direction_log WHERE undone = 1 ORDER BY id LIMIT 1"
            ).fetchone()
            if row is None:
                raise DirectorError("Geri alınacak işlem yok." if undo else "Yinelenecek işlem yok.")
            before, after = json.loads(row["before_json"]), json.loads(row["after_json"])
            expected, wanted = (after, before) if undo else (before, after)
            current = self._capture(db, [int(key) for key in wanted])
            now, restored, kept = utc_now_iso(), 0, []
            for key, state in wanted.items():
                if current.get(key) != expected[key]:
                    kept.append(int(key))
                    continue
                self._write_segment(db, int(key), state["segment"], now)
                if state["mix"] != expected[key]["mix"]:
                    self._write_mix(db, int(key), *state["mix"])
                db.execute("DELETE FROM direction WHERE segment_id = ?", (int(key),))
                if state["direction"]:
                    db.execute("INSERT INTO direction (segment_id, entry_json, origin, status, source_sha256, updated_at) VALUES (?, ?, ?, ?, ?, ?)", (int(key), *state["direction"], now))
                restored += 1
            db.execute("UPDATE direction_log SET undone = ? WHERE id = ?", (int(undo), row["id"]))
        return {"label": row["label"], "restored": restored, "kept": kept}

    @staticmethod
    def _capture(db: Any, keys: Iterable[int]) -> dict[str, Any]:
        states = {}
        for key in keys:
            segment = db.execute(f"SELECT {', '.join(APPLIED)} FROM segment WHERE id = ?", (key,)).fetchone()
            if segment is None:
                continue
            row = db.execute("SELECT entry_json, origin, status, source_sha256 FROM direction WHERE segment_id = ?", (key,)).fetchone()
            mix = db.execute("SELECT gain_db, pause_s FROM segment_mix WHERE segment_id = ? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
            states[str(key)] = {"segment": dict(segment), "direction": list(row) if row else None, "mix": list(mix) if mix else [0.0, None]}
        return states

    @staticmethod
    def _write_segment(db: Any, key: int, values: dict[str, Any], now: str) -> None:
        names = ", ".join(f"{name} = ?" for name in APPLIED)
        same = " AND ".join(f"{name} IS ?" for name in APPLIED)
        data = [values[name] for name in APPLIED]
        if db.execute(f"UPDATE segment SET {names}, updated_at = ? WHERE id = ? AND NOT ({same})", (*data, now, key, *data)).rowcount:
            db.execute("UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'", (now, key))

    @staticmethod
    def _write_mix(db: Any, key: int, gain: float | None = None, pause: float | None = None) -> None:
        last = db.execute("SELECT gain_db, pause_s FROM segment_mix WHERE segment_id = ? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
        current = (last["gain_db"], last["pause_s"]) if last else (0.0, None)
        wanted = (current[0] if gain is None else gain, pause)
        if wanted != current:
            db.execute("INSERT INTO segment_mix (segment_id, gain_db, pause_s) VALUES (?, ?, ?)", (key, *wanted))

    @staticmethod
    def _put(db: Any, key: int, entry: dict[str, Any], origin: str, status: str, text: str, now: str) -> None:
        db.execute(
            "INSERT INTO direction (segment_id, entry_json, origin, status, source_sha256, updated_at) VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(segment_id) DO UPDATE SET entry_json = excluded.entry_json, origin = excluded.origin, status = excluded.status,"
            " source_sha256 = excluded.source_sha256, updated_at = excluded.updated_at",
            (key, json.dumps(entry, ensure_ascii=False, sort_keys=True), origin, status, _sha(text), now),
        )

    @staticmethod
    def _log(db: Any, label: str, before: dict[str, Any], after: dict[str, Any]) -> None:
        if before == after:
            return
        db.execute("DELETE FROM direction_log WHERE undone = 1")
        db.execute(
            "INSERT INTO direction_log (label, before_json, after_json, created_at) VALUES (?, ?, ?, ?)",
            (label, json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False), utc_now_iso()),
        )

    # ---- files ---------------------------------------------------------------------------------
    def export_plan(self, slug: str) -> dict[str, Any]:
        project = self.service.open(slug)
        return {
            "schema_version": 1, "project": project.name, "controls": controls(project.settings.engine_id),
            "labels": {"emotion": EMOTIONS, "delivery": DELIVERIES, "tempo": TEMPOS},
            "lines": [
                {"segment_id": item["segment_id"], "ord": item["ord"], "source_text": item["source_text"], "source_sha256": _sha(item["source_text"]),
                 "origin": item["origin"], "status": item["status"], "outdated": item["outdated"], **(item["entry"] or {})}
                for item in self.plan(slug)
            ],
        }
