"""Studio project: segments, deterministic cache keys and job bookkeeping (VF-005).

A segment is "done" when an artifact exists for its *current* cache key. The
key covers everything that changes the audio (spoken text, engine, model,
reference file content, preset, language, limits, normaliser and adapter
versions), so editing one sentence invalidates only that segment.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import time
import uuid
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from voxforge.playground.service import DEFAULT_SEED
from voxforge.quality.takes import derive_seeds
from voxforge.runs import utc_now_iso
from voxforge.studio.book import Chapter
from voxforge.studio.store import ProjectStore
from voxforge.text import NORMALIZER_VERSIONS, LexiconEntry, entries_for, normalize_text, prepare_segments, validate_language

ADAPTER_VERSION = "1"
# A running job whose heartbeat is older than this is considered abandoned (crash/kill).
LEASE_SECONDS = 60.0
HEARTBEAT_SECONDS = 15.0
PAUSED_TAKE = "Alternatif take durduruldu; Eksikleri üret ile devam edin."


@dataclass
class ProjectSettings:
    engine_id: str
    model_id: str
    reference_path: str | None = None
    preset: dict[str, Any] = field(default_factory=dict)
    language: str = "tr"
    max_chars: int = 220
    lexicon: list[dict[str, Any]] = field(default_factory=list)
    segmentation: str = "classic"  # "semantic" yalnız kullanıcı seçerse

    def lexicon_entries(self) -> list[LexiconEntry]:
        return [LexiconEntry(**item) for item in self.lexicon]


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def engine_supports_presets(engine_id: str) -> bool:
    from voxforge.engines import ENGINE_SPECS, is_voxcpm

    return is_voxcpm(engine_id) or bool(ENGINE_SPECS.get(engine_id, {}).get("supports_presets", False))


def engine_supports_style(engine_id: str) -> bool:
    """Only VoxCPM2 takes a written instruction; other engines keep it as a note."""
    from voxforge.engines import is_voxcpm

    return is_voxcpm(engine_id)


def _recover_stale_jobs(db, job_id: int | None = None) -> int:
    """Requeue running jobs without a live lease (no heartbeat, or older than LEASE_SECONDS)."""
    return db.execute(
        "UPDATE job SET status = 'queued', started_at = NULL, worker_id = NULL, heartbeat_at = NULL"
        " WHERE status = 'running' AND (heartbeat_at IS NULL OR heartbeat_at < ?)"
        " AND (? IS NULL OR id = ?)",
        (time.time() - LEASE_SECONDS, job_id, job_id),
    ).rowcount


def _transformations_json(result) -> str:
    return json.dumps([asdict(item) for item in result.transformations], ensure_ascii=False)


class StudioProject:
    def __init__(self, store: ProjectStore) -> None:
        self.store = store
        self.worker_id = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        self._reference_cache: dict[str, tuple[tuple[int, int], str]] = {}

    # ---- lifecycle -------------------------------------------------
    @classmethod
    def create(
        cls,
        folder: Path,
        name: str,
        text: str,
        settings: ProjectSettings,
        lexicon: Iterable[LexiconEntry] = (),
        *,
        chapters: tuple[Chapter, ...] | None = None,
        source_format: str | None = None,
        kind: str = "book",
    ) -> "StudioProject":
        store = ProjectStore(folder)
        entries = list(lexicon)
        settings.language = validate_language(settings.language)
        settings.lexicon = [asdict(entry) for entry in entries]
        now = utc_now_iso()
        with store.transaction() as db:
            if db.execute("SELECT 1 FROM project").fetchone():
                raise FileExistsError(f"Proje zaten var: {folder}")
            db.execute(
                "INSERT INTO project (id, name, created_at, settings_json, source_format, kind) VALUES (1, ?, ?, ?, ?, ?)",
                (name, now, json.dumps(asdict(settings), ensure_ascii=False), source_format, kind),
            )
            order = 0
            for chapter_id, chapter in enumerate(chapters or (Chapter(name, text),), start=1):
                db.execute(
                    "INSERT INTO chapter (id, title, source_text) VALUES (?, ?, ?)",
                    (chapter_id, chapter.title, chapter.text),
                )
                body = chapter.text
                if chapter.has_heading:
                    body = chapter.title + "\n\n" + body
                for item in prepare_segments(
                    body, settings.max_chars, entries_for(entries, None), protect_names=bool(source_format), language=settings.language, segmentation=settings.segmentation,
                ):
                    segment = item.segment
                    source = body[segment.start:segment.end] if source_format else segment.text
                    db.execute(
                        """INSERT INTO segment (ord, paragraph, source_text, spoken_text, transformations_json,
                                                updated_at, chapter_id) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (order, segment.paragraph, source, item.spoken,
                         _transformations_json(item.normalization), now, chapter_id),
                    )
                    order += 1
        return cls(store)

    @classmethod
    def open(cls, folder: Path) -> "StudioProject":
        """Open and recover abandoned jobs.

        Only ``running`` jobs whose heartbeat is stale go back to ``queued``; a job
        held by a live worker (same or another process) is left alone.
        """
        store = ProjectStore(folder)
        with store.transaction() as db:
            if not db.execute("SELECT 1 FROM project").fetchone():
                raise FileNotFoundError(f"Studio projesi bulunamadi: {folder}")
            _recover_stale_jobs(db)
        return cls(store)

    # ---- settings & keys -------------------------------------------
    @property
    def name(self) -> str:
        with self.store.connect() as db:
            return db.execute("SELECT name FROM project WHERE id = 1").fetchone()["name"]

    @property
    def settings(self) -> ProjectSettings:
        with self.store.connect() as db:
            return self._read_settings(db)

    @staticmethod
    def _read_settings(db) -> ProjectSettings:
        row = db.execute("SELECT settings_json FROM project WHERE id = 1").fetchone()
        return ProjectSettings(**json.loads(row["settings_json"]))

    @property
    def source_format(self) -> str | None:
        with self.store.connect() as db:
            return db.execute("SELECT source_format FROM project WHERE id = 1").fetchone()[0]

    @property
    def kind(self) -> str:
        with self.store.connect() as db:
            return db.execute("SELECT kind FROM project WHERE id = 1").fetchone()[0]

    def chapters(self) -> list[tuple[int, str]]:
        with self.store.connect() as db:
            return [(row["id"], row["title"]) for row in db.execute("SELECT id, title FROM chapter ORDER BY id")]

    def reference_hash(self, reference: str | None = None, *, use_project_default: bool = True) -> str | None:
        """Content hash of a reference WAV, re-read whenever its size or mtime changes."""
        if reference is None and use_project_default:
            reference = self.settings.reference_path
        if reference is None:
            return None
        path = Path(reference)
        try:
            stat = path.stat()
        except OSError:
            self._reference_cache.pop(str(path), None)
            return f"missing:{reference}"
        signature = (stat.st_size, stat.st_mtime_ns)
        cached = self._reference_cache.get(str(path))
        if cached is None or cached[0] != signature:
            cached = (signature, file_sha256(path))
            self._reference_cache[str(path)] = cached
        return cached[1]

    # ---- voices (VF-007) -------------------------------------------
    def voices(self, connection=None) -> dict[str, dict[str, Any]]:
        with (self.store.connect() if connection is None else nullcontext(connection)) as db:
            rows = db.execute("SELECT * FROM voice ORDER BY created_at, key").fetchall()
        return {
            row["key"]: {
                "key": row["key"],
                "name": row["name"],
                "reference_path": row["reference_path"],
                "preset": json.loads(row["preset_json"]),
                "design_version": row["design_version"],
            }
            for row in rows
        }

    def add_voice(
        self, key: str, name: str, reference_path: str | None, preset: dict[str, Any],
        *, design_version: str | None = None,
    ) -> None:
        with self.store.transaction() as db:
            if db.execute("SELECT 1 FROM voice WHERE key = ? OR lower(name) = lower(?)", (key, name)).fetchone():
                raise ValueError(f"Bu adla bir ses zaten var: {name}")
            db.execute(
                """INSERT INTO voice (key, name, reference_path, preset_json, created_at, design_version)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (key, name, reference_path, json.dumps(preset, ensure_ascii=False), utc_now_iso(), design_version),
            )

    def update_voice_preset(self, key: str, preset: dict[str, Any]) -> None:
        """Changing a voice's preset invalidates only segments using that voice (via the cache key)."""
        with self.store.transaction() as db:
            if not db.execute(
                "UPDATE voice SET preset_json = ? WHERE key = ?", (json.dumps(preset, ensure_ascii=False), key)
            ).rowcount:
                raise KeyError(f"Ses yok: {key}")

    def assign_voice(self, segment_ids: Iterable[int], voice_key: str | None) -> int:
        """Assign a voice (``None`` = narrator); queued jobs of those segments are cancelled."""
        ids = list(segment_ids)
        with self.store.transaction() as db:
            if voice_key is not None and not db.execute("SELECT 1 FROM voice WHERE key = ?", (voice_key,)).fetchone():
                raise KeyError(f"Ses yok: {voice_key}")
            now = utc_now_iso()
            changed = 0
            scoped = any(entry.voice for entry in self._read_settings(db).lexicon_entries())
            for segment_id in ids:
                own = scoped and self.follows_lexicon(db, segment_id)
                updated = db.execute(
                    "UPDATE segment SET voice_id = ?, updated_at = ? WHERE id = ? AND voice_id IS NOT ?",
                    (voice_key, now, segment_id, voice_key),
                ).rowcount
                changed += updated
                if updated and own:  # karaktere özgü okunuş yeni sesle birlikte değişir
                    self.read_again(db, segment_id)
                db.execute(
                    "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'",
                    (now, segment_id),
                )
        return changed

    def synthesis_voice(self, voice_key: str | None, voices: dict[str, dict[str, Any]] | None = None,
                        settings: ProjectSettings | None = None, style: str | None = None) -> tuple[str | None, dict[str, Any]]:
        """``(reference_path, preset)`` for a segment's voice; narrator uses the project defaults.

        ``style`` is the line's own instruction and replaces the preset's one when the engine takes it.
        """
        settings = settings or self.settings
        voice = (voices if voices is not None else self.voices()).get(voice_key) if voice_key else None
        if voice is None:
            reference, preset = settings.reference_path, settings.preset
        else:
            reference = voice["reference_path"]
            preset = voice["preset"] if engine_supports_presets(settings.engine_id) else {}
        if style is not None and engine_supports_style(settings.engine_id):
            preset = {**preset, "style": style}
        return reference, preset

    def cache_key(
        self,
        spoken_text: str,
        settings: ProjectSettings | None = None,
        voice_key: str | None = None,
        voices: dict[str, dict[str, Any]] | None = None,
        language: str | None = None,
        style: str | None = None,
    ) -> str:
        settings = settings or self.settings
        language = language or settings.language
        reference, preset = self.synthesis_voice(voice_key, voices, settings, style)
        payload = {
            "spoken_text": spoken_text,
            "engine_id": settings.engine_id,
            "model_id": settings.model_id,
            "reference_sha256": self.reference_hash(reference, use_project_default=False),
            "preset": preset,
            "language": language,
            "max_chars": settings.max_chars,
            "normalizer_version": NORMALIZER_VERSIONS[language],
            "adapter_version": ADAPTER_VERSION,
        }
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    # ---- segments --------------------------------------------------
    def segments(self, segment_id: int | None = None, *, chapter_id: int | None = None) -> list[dict[str, Any]]:
        """Segments in order with derived state: done / queued / running / failed / cancelled / pending."""
        query = (
            "SELECT segment.*, chapter.title AS chapter_title, mix.id AS mix_id,"
            " COALESCE(mix.gain_db, 0) AS gain_db, mix.pause_s FROM segment"
            " JOIN chapter ON chapter.id = segment.chapter_id"
            " LEFT JOIN segment_mix mix ON mix.id = ("
            " SELECT id FROM segment_mix WHERE segment_id = segment.id ORDER BY id DESC LIMIT 1)"
        )
        filters, params = [], []
        if segment_id is not None:
            filters.append("segment.id = ?")
            params.append(segment_id)
        if chapter_id is not None:
            filters.append("segment.chapter_id = ?")
            params.append(chapter_id)
        if filters:
            query += " WHERE " + " AND ".join(filters)
        with self.store.connect() as db:
            db.execute("BEGIN")
            settings = self._read_settings(db)
            voices = self.voices(db)
            rows = db.execute(query + " ORDER BY segment.ord", params)
            result = []
            for row in rows:
                key = self.cache_key(row["spoken_text"], settings, row["voice_id"], voices, row["language"], row["style"])
                _, preset = self.synthesis_voice(row["voice_id"], voices, settings, row["style"])
                artifact = db.execute(
                    """SELECT a.id, COALESCE(t.path, a.path) AS path,
                              COALESCE(t.duration_s, a.duration_s) AS duration_s,
                              COALESCE(t.sha256, a.sha256) AS sha256,
                              COALESCE(t.id, 0) AS selected_take
                       FROM artifact a
                       LEFT JOIN take t ON t.id = (
                           SELECT take_id FROM take_selection WHERE artifact_id = a.id ORDER BY id DESC LIMIT 1
                       )
                       WHERE a.segment_id = ? AND a.cache_key = ?""",
                    (row["id"], key),
                ).fetchone()
                job = db.execute(
                    "SELECT status, error FROM job WHERE segment_id = ? AND cache_key = ?"
                    " AND seed IS NULL ORDER BY id DESC LIMIT 1",
                    (row["id"], key),
                ).fetchone()
                if artifact and Path(artifact["path"]).is_file():
                    state, error = "done", None
                elif job:
                    state, error = job["status"], job["error"]
                    if state == "done":
                        state = "pending"  # artifact file disappeared
                else:
                    state, error = "pending", None
                if artifact and artifact["selected_take"] and state != "done":
                    state, error = "failed", "Seçili take'in WAV dosyası eksik. Başka bir take seçin."
                result.append(
                    {
                        "id": row["id"],
                        "ord": row["ord"],
                        "paragraph": row["paragraph"],
                        "gain_db": row["gain_db"],
                        "pause_s": row["pause_s"],
                        "can_undo_mix": row["mix_id"] is not None,
                        "chapter_id": row["chapter_id"],
                        "chapter_title": row["chapter_title"],
                        "source_text": row["source_text"],
                        "spoken_text": row["spoken_text"],
                        "transformations": json.loads(row["transformations_json"]),
                        "language": row["language"] or settings.language,
                        "language_override": row["language"],
                        "style": row["style"],
                        "split_from": row["split_from"],
                        "pronunciation_source": row["pronunciation_source"],
                        "voice_id": row["voice_id"],
                        "voice_name": voices[row["voice_id"]]["name"] if row["voice_id"] in voices else None,
                        "preset": preset,
                        "cache_key": key,
                        "state": state,
                        "error": error,
                        "audio_path": artifact["path"] if state == "done" else None,
                        "duration_s": artifact["duration_s"] if state == "done" else None,
                        "audio_sha256": artifact["sha256"] if state == "done" else None,
                        "artifact_id": artifact["id"] if artifact else None,
                        "selected_take": artifact["selected_take"] if artifact else None,
                    }
                )
        return result

    def change_mix(self, segment_id: int, mix: tuple[float, float | None] | None) -> None:
        """Push an export edit, or undo the latest edit for this segment only."""
        if mix is not None:
            gain, pause = mix
            if not -24 <= gain <= 12 or (pause is not None and not 0 <= pause <= 5):
                raise ValueError("Seviye −24 ile +12 dB, duraklama 0 ile 5 sn arasında olmalı.")
        with self.store.transaction() as db:
            if db.execute("SELECT 1 FROM segment WHERE id = ?", (segment_id,)).fetchone() is None:
                raise ValueError("Segment bulunamadı.")
            previous = db.execute(
                "SELECT id, gain_db, pause_s FROM segment_mix WHERE segment_id = ? ORDER BY id DESC LIMIT 1",
                (segment_id,),
            ).fetchone()
            if mix is None:
                if previous is None:
                    raise ValueError("Geri alınacak ses düzenlemesi yok.")
                db.execute("DELETE FROM segment_mix WHERE id = ?", (previous["id"],))
            else:
                current = (previous["gain_db"], previous["pause_s"]) if previous else (0, None)
                if mix != current:
                    db.execute("INSERT INTO segment_mix(segment_id, gain_db, pause_s) VALUES (?, ?, ?)", (segment_id, *mix))

    def take_details(self, segment: dict[str, Any]) -> dict[str, Any]:
        artifact_id = segment["artifact_id"]
        with self.store.connect() as db:
            db.execute("BEGIN")
            rows = db.execute(
                """SELECT 0 AS id, path, quality_json, sha256, synthesis_json FROM artifact WHERE id = ?
                   UNION ALL
                   SELECT id, path, quality_json, sha256, synthesis_json FROM take WHERE artifact_id = ?
                   ORDER BY id""",
                (artifact_id, artifact_id),
            ).fetchall()
            job = db.execute(
                """SELECT status, error FROM job WHERE segment_id = ? AND cache_key = ? AND seed IS NOT NULL
                   ORDER BY id DESC LIMIT 1""",
                (segment["id"], segment["cache_key"]),
            ).fetchone()
            history_size = db.execute(
                "SELECT COUNT(*) FROM take_selection WHERE artifact_id = ?", (artifact_id,)
            ).fetchone()[0]
        takes = [
            {"id": row["id"], "path": row["path"] if Path(row["path"]).is_file() else None,
             "quality": json.loads(row["quality_json"] or "null"),
             "sha256": row["sha256"], "synthesis": json.loads(row["synthesis_json"] or "{}")}
            for row in rows
        ]
        return {"takes": takes, "job": dict(job) if job else None, "can_undo": bool(history_size)}

    def save_quality(self, segment: dict[str, Any], take: dict[str, Any], report: dict[str, Any]) -> None:
        quality = json.dumps(report, ensure_ascii=False)
        with self.store.transaction() as db:
            if self.current_key_for(segment["id"]) != segment["cache_key"]:
                raise ValueError("Segment değişti. Yeniden seçin.")
            if take["id"]:
                saved = db.execute(
                    "UPDATE take SET quality_json = ? WHERE id = ? AND artifact_id = ? AND sha256 = ?",
                    (quality, take["id"], segment["artifact_id"], take["sha256"]),
                )
            else:
                saved = db.execute(
                    "UPDATE artifact SET quality_json = ? WHERE id = ? AND sha256 = ?",
                    (quality, segment["artifact_id"], take["sha256"]),
                )
            if not saved.rowcount:
                raise ValueError("Take değişti. Yeniden seçin.")

    def change_take(self, segment_id: int, cache_key: str, take_id: int | None) -> None:
        """Select an available take (0 = original), or pop one choice when take_id is None."""
        with self.store.transaction() as db:
            if self.current_key_for(segment_id) != cache_key:
                raise ValueError("Segment değişti. Yeniden seçin.")
            artifact = db.execute(
                "SELECT id, path FROM artifact WHERE segment_id = ? AND cache_key = ?", (segment_id, cache_key)
            ).fetchone()
            if not artifact:
                raise ValueError("Önce segmenti üretin.")
            history = db.execute(
                "SELECT id, take_id FROM take_selection WHERE artifact_id = ? ORDER BY id DESC LIMIT 2",
                (artifact["id"],),
            ).fetchall()
            if take_id is None and not history:
                raise ValueError("Geri alınacak take seçimi yok.")
            selected = (history[0]["take_id"] or 0) if history else 0
            target = take_id
            if target is None:
                target = (history[1]["take_id"] or 0) if len(history) > 1 else 0
            row = db.execute(
                "SELECT path FROM take WHERE id = ? AND artifact_id = ?", (target, artifact["id"])
            ).fetchone() if target else artifact
            if row is None or not Path(row["path"]).is_file():
                raise ValueError("Take'in WAV dosyası bulunamadı.")
            if take_id is None:
                db.execute("DELETE FROM take_selection WHERE id = ?", (history[0]["id"],))
            elif selected != target:
                db.execute(
                    "INSERT INTO take_selection (artifact_id, take_id) VALUES (?, ?)", (artifact["id"], target or None)
                )

    def update_segment_text(self, segment_id: int, source_text: str) -> str:
        """Change one segment's source text; returns its new spoken text. Other segments are untouched."""
        with self.store.transaction() as db:
            if db.execute("SELECT source_format FROM project WHERE id = 1").fetchone()[0]:
                raise ValueError("İçe aktarılan kaynak metin sabittir. Okunacak metni düzenleyin.")
            normalization = self._normalize(db, segment_id, " ".join(source_text.split()))
            updated = db.execute(
                "UPDATE segment SET source_text = ?, spoken_text = ?, transformations_json = ?, updated_at = ?,"
                " pronunciation_source = NULL"
                " WHERE id = ?",
                (
                    normalization.original,
                    normalization.spoken,
                    _transformations_json(normalization),
                    utc_now_iso(),
                    segment_id,
                ),
            ).rowcount
            if not updated:
                raise KeyError(f"Segment yok: {segment_id}")
            db.execute(
                "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'",
                (utc_now_iso(), segment_id),
            )
        return normalization.spoken

    def _normalize(self, db, segment_id: int, text: str):
        settings = self._read_settings(db)
        row = db.execute("SELECT language, voice_id FROM segment WHERE id = ?", (segment_id,)).fetchone()
        return normalize_text(text, entries_for(settings.lexicon_entries(), row and row["voice_id"]), (row and row["language"]) or settings.language)

    def follows_lexicon(self, db, segment_id: int) -> bool:
        """The reading is what the dictionary gives now, so it may be renewed; a manual one may not."""
        row = db.execute("SELECT * FROM segment WHERE id = ?", (segment_id,)).fetchone()
        if row is None or any(item.get("rule") == "manual" for item in json.loads(row["transformations_json"])):
            return False
        return self._normalize(db, segment_id, " ".join((row["pronunciation_source"] or row["source_text"]).split())).spoken == row["spoken_text"]

    def read_again(self, db, segment_id: int) -> None:
        row = db.execute("SELECT source_text, pronunciation_source FROM segment WHERE id = ?", (segment_id,)).fetchone()
        result = self._normalize(db, segment_id, " ".join((row["pronunciation_source"] or row["source_text"]).split()))
        db.execute("UPDATE segment SET spoken_text = ?, transformations_json = ? WHERE id = ?", (result.spoken, _transformations_json(result), segment_id))

    def set_language(self, segment_ids: Iterable[int], language: str | None) -> int:
        """Line language (``None`` = project language). A manual reading is kept as written."""
        language = validate_language(language) if language else None
        changed = 0
        now = utc_now_iso()
        with self.store.transaction() as db:
            settings = self._read_settings(db)
            entries = settings.lexicon_entries()
            for segment_id in segment_ids:
                row = db.execute("SELECT * FROM segment WHERE id = ?", (segment_id,)).fetchone()
                if row is None:
                    raise KeyError(f"Segment yok: {segment_id}")
                if row["language"] == language:
                    continue
                spoken, transformations = row["spoken_text"], row["transformations_json"]
                if not any(item.get("rule") == "manual" for item in json.loads(transformations)):
                    result = normalize_text(
                        " ".join((row["pronunciation_source"] or row["source_text"]).split()), entries_for(entries, row["voice_id"]), language or settings.language,
                    )
                    spoken, transformations = result.spoken, _transformations_json(result)
                db.execute(
                    "UPDATE segment SET language = ?, spoken_text = ?, transformations_json = ?, updated_at = ? WHERE id = ?",
                    (language, spoken, transformations, now, segment_id),
                )
                db.execute(
                    "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'",
                    (now, segment_id),
                )
                changed += 1
        return changed

    def set_style(self, segment_ids: Iterable[int], style: str | None) -> int:
        """Line instruction (``None`` = the voice's preset); only the changed lines need new audio."""
        now, changed = utc_now_iso(), 0
        with self.store.transaction() as db:
            for segment_id in segment_ids:
                updated = db.execute(
                    "UPDATE segment SET style = ?, updated_at = ? WHERE id = ? AND style IS NOT ?", (style, now, segment_id, style),
                ).rowcount
                changed += updated
                if updated:
                    db.execute(
                        "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'",
                        (now, segment_id),
                    )
        return changed

    def set_spoken_text(self, segment_id: int, spoken_text: str) -> None:
        """Manual pronunciation override; the original text stays as written."""
        spoken = " ".join(spoken_text.split())
        if not spoken:
            raise ValueError("Okunacak metin bos olamaz.")
        manual = json.dumps([{"rule": "manual", "original": None, "spoken": spoken}], ensure_ascii=False)
        with self.store.transaction() as db:
            updated = db.execute(
                "UPDATE segment SET spoken_text = ?, transformations_json = ?, updated_at = ? WHERE id = ?",
                (spoken, manual, utc_now_iso(), segment_id),
            ).rowcount
            if not updated:
                raise KeyError(f"Segment yok: {segment_id}")
            db.execute(
                "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'",
                (utc_now_iso(), segment_id),
            )

    def update_lexicon(self, entries: list[LexiconEntry]) -> int:
        """Re-normalise dictionary-driven readings, keeping manual readings and cached takes."""
        changed = 0
        with self.store.transaction() as db:
            settings = self._read_settings(db)
            previous = settings.lexicon_entries()
            settings.lexicon = [asdict(entry) for entry in entries]
            now = utc_now_iso()
            rows = db.execute(
                "SELECT id, source_text, spoken_text, transformations_json, pronunciation_source, language, voice_id FROM segment"
            )
            for segment in rows:
                if any(item.get("rule") == "manual" for item in json.loads(segment["transformations_json"])):
                    continue
                text = " ".join((segment["pronunciation_source"] or segment["source_text"]).split())
                language = segment["language"] or settings.language
                if normalize_text(text, entries_for(previous, segment["voice_id"]), language).spoken != segment["spoken_text"]:
                    continue  # legacy projects can have overridden readings without provenance
                result = normalize_text(text, entries_for(entries, segment["voice_id"]), language)
                if result.spoken != segment["spoken_text"]:
                    changed += 1
                    db.execute(
                        "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'",
                        (now, segment["id"]),
                    )
                db.execute(
                    "UPDATE segment SET spoken_text = ?, transformations_json = ?, updated_at = ? WHERE id = ?",
                    (result.spoken, _transformations_json(result), now, segment["id"]),
                )
            db.execute("UPDATE project SET settings_json = ? WHERE id = 1",
                       (json.dumps(asdict(settings), ensure_ascii=False),))
        return changed

    # ---- jobs ------------------------------------------------------
    def enqueue_missing(self, segment_ids: Iterable[int] | None = None, *, chapter_id: int | None = None) -> int:
        """Queue segments whose current key has no artifact and no queued/running job (failed ones are retried)."""
        wanted = set(segment_ids) if segment_ids is not None else None
        now = utc_now_iso()
        rows = [
            (segment["id"], segment["cache_key"], now)
            for segment in self.segments(chapter_id=chapter_id)
            if (wanted is None or segment["id"] in wanted)
            and segment["state"] not in ("done", "queued", "running")
            and not segment["selected_take"]
        ]
        with self.store.transaction() as db:
            return db.executemany(
                """INSERT INTO job (segment_id, cache_key, queued_at, status)
                   SELECT segment_id, cache_key, queued_at, 'queued'
                   FROM (SELECT ? AS segment_id, ? AS cache_key, ? AS queued_at) candidate
                   WHERE NOT EXISTS (
                       SELECT 1 FROM job j WHERE j.segment_id = candidate.segment_id
                       AND j.cache_key = candidate.cache_key AND j.seed IS NULL
                       AND j.status IN ('queued', 'running')
                   )""", rows,
            ).rowcount

    def enqueue_take(self, segment_id: int, cache_key: str) -> int:
        """Queue a new seed for the segment's current recipe, keeping its active WAV."""
        with self.store.transaction() as db:
            key = self.current_key_for(segment_id)
            if key != cache_key:
                raise ValueError("Segment değişti. Yeniden seçin.")
            artifact = db.execute(
                "SELECT synthesis_json FROM artifact WHERE segment_id = ? AND cache_key = ?",
                (segment_id, key),
            ).fetchone()
            if artifact is None:
                raise ValueError("Önce segmentin ilk sesini üretin.")
            previous = db.execute(
                "SELECT seed, status, error FROM job WHERE segment_id = ? AND cache_key = ? AND seed IS NOT NULL",
                (segment_id, key),
            ).fetchall()
            if any(row["status"] in ("queued", "running") or row["error"] == PAUSED_TAKE for row in previous):
                raise ValueError("Bu segment için bir alternatif zaten kuyrukta.")
            base_seed = json.loads(artifact["synthesis_json"] or "{}").get("seed", DEFAULT_SEED)
            seeds = {base_seed, *(row["seed"] for row in previous)}
            seed, = derive_seeds(base_seed, seeds, 1)
            cursor = db.execute(
                "INSERT INTO job (segment_id, cache_key, status, queued_at, seed) VALUES (?, ?, 'queued', ?, ?)",
                (segment_id, key, utc_now_iso(), seed),
            )
            return int(cursor.lastrowid)

    def unfinished_base_job(self, segment_id: int, cache_key: str) -> int | None:
        with self.store.connect() as db:
            row = db.execute(
                "SELECT id FROM job WHERE segment_id = ? AND cache_key = ?"
                " AND seed IS NULL AND status IN ('queued', 'running') ORDER BY id DESC LIMIT 1",
                (segment_id, cache_key),
            ).fetchone()
            return row["id"] if row else None

    def queued_job_count(
        self, *, include_takes: bool = True, chapter_id: int | None = None, job_id: int | None = None,
    ) -> int:
        """Jobs waiting for a worker, after requeueing abandoned (stale-lease) running jobs."""
        with self.store.transaction() as db:
            _recover_stale_jobs(db, job_id)
            return int(db.execute(
                """SELECT COUNT(*) FROM job JOIN segment ON segment.id = job.segment_id
                   WHERE status = 'queued' AND (? OR seed IS NULL) AND (? IS NULL OR chapter_id = ?)
                     AND (? IS NULL OR job.id = ?)""",
                (include_takes, chapter_id, chapter_id, job_id, job_id),
            ).fetchone()[0])

    def cancel_queued(self, *, chapter_id: int | None = None, job_id: int | None = None) -> int:
        with self.store.transaction() as db:
            return db.execute(
                """UPDATE job SET status = 'cancelled', finished_at = ?,
                                  error = CASE WHEN seed IS NOT NULL THEN ? ELSE NULL END
                   WHERE status = 'queued' AND (? IS NULL OR
                         segment_id IN (SELECT id FROM segment WHERE chapter_id = ?))
                     AND (? IS NULL OR id = ?)""",
                (utc_now_iso(), PAUSED_TAKE, chapter_id, chapter_id, job_id, job_id),
            ).rowcount

    def resume_takes(self, *, chapter_id: int | None = None) -> None:
        with self.store.transaction() as db:
            db.execute(
                """UPDATE job SET status = 'queued', finished_at = NULL, error = NULL
                   WHERE status = 'cancelled' AND seed IS NOT NULL AND error = ? AND
                         (? IS NULL OR segment_id IN (SELECT id FROM segment WHERE chapter_id = ?))""",
                (PAUSED_TAKE, chapter_id, chapter_id),
            )

    def claim_next_job(
        self, *, include_takes: bool = True, chapter_id: int | None = None, job_id: int | None = None,
    ) -> dict[str, Any] | None:
        """Atomically move the oldest queued job to ``running`` under this worker's lease."""
        with self.store.transaction() as db:
            _recover_stale_jobs(db, job_id)
            row = db.execute(
                "SELECT job.id, job.segment_id, job.cache_key, job.attempts, job.seed, segment.spoken_text, segment.voice_id,"
                " segment.language, segment.style"
                " FROM job JOIN segment ON segment.id = job.segment_id"
                " WHERE job.status = 'queued' AND (? OR job.seed IS NULL) AND (? IS NULL OR segment.chapter_id = ?)"
                " AND (? IS NULL OR job.id = ?)"
                " ORDER BY segment.ord, job.id LIMIT 1",
                (include_takes, chapter_id, chapter_id, job_id, job_id),
            ).fetchone()
            if row is None:
                return None
            db.execute(
                "UPDATE job SET status = 'running', attempts = attempts + 1, started_at = ?,"
                " worker_id = ?, heartbeat_at = ? WHERE id = ?",
                (utc_now_iso(), self.worker_id, time.time(), row["id"]),
            )
            language = row["language"] or self._read_settings(db).language
            return {**dict(row), "language": language, "worker_id": self.worker_id}

    def heartbeat(self, job: dict[str, Any]) -> bool:
        """Extend the lease; False means the job was taken away (recovered by someone else)."""
        with self.store.transaction() as db:
            return bool(
                db.execute(
                    "UPDATE job SET heartbeat_at = ? WHERE id = ? AND status = 'running' AND worker_id = ?",
                    (time.time(), job["id"], job["worker_id"]),
                ).rowcount
            )

    def find_artifact_by_key(self, cache_key: str) -> dict[str, Any] | None:
        with self.store.connect() as db:
            for row in db.execute(
                "SELECT path, sha256, duration_s, quality_json, synthesis_json FROM artifact"
                " WHERE cache_key = ? ORDER BY id DESC", (cache_key,)
            ):
                if Path(row["path"]).is_file():
                    return dict(row)
        return None

    def complete_job(
        self, job: dict[str, Any], path: Path, sha256: str, duration_s: float,
        quality_json: str | None = None, synthesis_json: str | None = None,
    ) -> bool:
        """Record the artifact only if this worker still owns the running job."""
        now = utc_now_iso()
        with self.store.transaction() as db:
            if self.current_key_for(job["segment_id"]) != job["cache_key"]:
                db.execute(
                    "UPDATE job SET status = 'cancelled', finished_at = ?"
                    " WHERE id = ? AND status = 'running' AND worker_id = ?",
                    (now, job["id"], job["worker_id"]),
                )
                return False
            owned = db.execute(
                "UPDATE job SET status = 'done', error = NULL, finished_at = ?"
                " WHERE id = ? AND status = 'running' AND worker_id = ?",
                (now, job["id"], job["worker_id"]),
            ).rowcount
            if not owned:
                return False
            fields = (str(path), sha256, duration_s, quality_json, synthesis_json, now)
            if job.get("seed") is None:
                db.execute(
                    """INSERT INTO artifact (segment_id, cache_key, path, sha256, duration_s,
                                             quality_json, synthesis_json, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                       ON CONFLICT(segment_id, cache_key) DO UPDATE SET
                           path = excluded.path, sha256 = excluded.sha256, duration_s = excluded.duration_s,
                           quality_json = excluded.quality_json, synthesis_json = excluded.synthesis_json,
                           created_at = excluded.created_at""",
                    (job["segment_id"], job["cache_key"], *fields),
                )
            else:
                db.execute(
                    """INSERT INTO take (artifact_id, seed, path, sha256, duration_s,
                                         quality_json, synthesis_json, created_at)
                       VALUES ((SELECT id FROM artifact WHERE segment_id = ? AND cache_key = ?), ?, ?, ?, ?, ?, ?, ?)""",
                    (job["segment_id"], job["cache_key"], job["seed"], *fields),
                )
            return True

    def finish_job(self, job: dict[str, Any], status: str, error: str | None) -> bool:
        with self.store.transaction() as db:
            return bool(
                db.execute(
                    "UPDATE job SET status = ?, error = ?, finished_at = ?"
                    " WHERE id = ? AND status = 'running' AND worker_id = ?",
                    (status, error, utc_now_iso(), job["id"], job["worker_id"]),
                ).rowcount
            )

    def requeue_job(self, job: dict[str, Any]) -> bool:
        """Give a claimed job back untouched, e.g. because another process holds the GPU."""
        with self.store.transaction() as db:
            return bool(
                db.execute(
                    "UPDATE job SET status = 'queued', attempts = attempts - 1, started_at = NULL, worker_id = NULL, heartbeat_at = NULL"
                    " WHERE id = ? AND status = 'running' AND worker_id = ?",
                    (job["id"], job["worker_id"]),
                ).rowcount
            )

    def current_key_for(self, segment_id: int) -> str | None:
        with self.store.connect() as db:
            row = db.execute("SELECT spoken_text, voice_id, language, style FROM segment WHERE id = ?", (segment_id,)).fetchone()
        return self.cache_key(row["spoken_text"], voice_key=row["voice_id"], language=row["language"], style=row["style"]) if row else None

    def set_spoken_from_text(self, segment_id: int, text: str) -> str:
        """Normalise ``text`` into the segment's spoken text, keeping the original source (e.g. drop a speaker label)."""
        source = " ".join(text.split())
        if not source:
            raise ValueError("Okunacak metin bos olamaz.")
        with self.store.transaction() as db:
            normalization = self._normalize(db, segment_id, source)
            if not db.execute(
                """UPDATE segment SET spoken_text = ?, transformations_json = ?, updated_at = ?,
                                      pronunciation_source = ? WHERE id = ?""",
                (normalization.spoken, _transformations_json(normalization), utc_now_iso(),
                 normalization.original, segment_id),
            ).rowcount:
                raise KeyError(f"Segment yok: {segment_id}")
            db.execute(
                "UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'",
                (utc_now_iso(), segment_id),
            )
        return normalization.spoken

    def split_segment(self, segment_id: int, cuts: Iterable[int]) -> list[int]:
        """Cut one line into neighbours (speech and tag can then have different voices).

        The pieces together are the exact source text and keep its paragraph; ``join_split``
        restores the line and its earlier audio. Returns the ids in reading order.
        """
        with self.store.transaction() as db:
            row = db.execute("SELECT * FROM segment WHERE id = ?", (segment_id,)).fetchone()
            if row is None:
                raise ValueError("Segment bulunamadı.")
            if db.execute("SELECT 1 FROM line WHERE segment_id = ?", (segment_id,)).fetchone():
                raise ValueError("Oyun repliği bölünmez; kimliği tek satıra aittir.")
            if row["pronunciation_source"] or any(item.get("rule") == "manual" for item in json.loads(row["transformations_json"])):
                raise ValueError("Elle düzeltilmiş okunuş bölünürse kaybolur. Önce okunuşu metinden yenileyin.")
            text = row["source_text"]
            marks = [0, *sorted(set(cuts)), len(text)]
            pieces = [text[a:b] for a, b in zip(marks, marks[1:])]
            if len(pieces) < 2 or marks[1] <= 0 or marks[-2] >= len(text) or not all(any(c.isalnum() for c in piece) for piece in pieces):
                raise ValueError("Bölme yeri geçersiz; her parçada okunacak metin olmalı.")
            settings, now = self._read_settings(db), utc_now_iso()
            entries, language = entries_for(settings.lexicon_entries(), row["voice_id"]), row["language"] or settings.language
            db.execute("UPDATE segment SET ord = ord + ? WHERE ord > ?", (len(pieces) - 1, row["ord"]))
            ids = [segment_id]
            for index, piece in enumerate(pieces):
                result = normalize_text(" ".join(piece.split()), entries, language)
                if index == 0:
                    db.execute(
                        "UPDATE segment SET source_text = ?, spoken_text = ?, transformations_json = ?, updated_at = ? WHERE id = ?",
                        (piece, result.spoken, _transformations_json(result), now, segment_id),
                    )
                    continue
                ids.append(db.execute(
                    "INSERT INTO segment (ord, paragraph, source_text, spoken_text, transformations_json, voice_id, language, style, updated_at,"
                    " chapter_id, split_from) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (row["ord"] + index, row["paragraph"], piece, result.spoken, _transformations_json(result), row["voice_id"], row["language"],
                     row["style"], now, row["chapter_id"], row["split_from"] or segment_id),
                ).lastrowid)
            db.execute("UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'", (now, segment_id))
        return ids

    def join_split(self, segment_id: int) -> int:
        """Undo every split of a line. Audio made for the pieces stays registered on the joined line."""
        with self.store.transaction() as db:
            row = db.execute("SELECT * FROM segment WHERE id = ?", (segment_id,)).fetchone()
            parent = (row["split_from"] or segment_id) if row else None
            pieces = db.execute("SELECT * FROM segment WHERE id = ? OR split_from = ? ORDER BY ord", (parent, parent)).fetchall()
            if len(pieces) < 2:
                raise ValueError("Bu satır bölünmemiş.")
            others = [piece["id"] for piece in pieces if piece["id"] != parent]
            marks = ", ".join("?" * len(others))
            if db.execute(f"SELECT 1 FROM job WHERE segment_id IN ({marks}, ?) AND status = 'running'", (*others, parent)).fetchone():
                raise ValueError("Parçalardan biri şu an üretiliyor. Bitince birleştirin.")
            for other in others:
                db.execute("UPDATE OR IGNORE artifact SET segment_id = ? WHERE segment_id = ?", (parent, other))
            if db.execute(f"SELECT 1 FROM artifact WHERE segment_id IN ({marks})", others).fetchone():
                raise ValueError("Parçalar aynı sese sahip; birleştirme kayıt siler, bu yüzden yapılmadı.")
            settings, now = self._read_settings(db), utc_now_iso()
            text = "".join(piece["source_text"] for piece in pieces)
            result = normalize_text(" ".join(text.split()), entries_for(settings.lexicon_entries(), pieces[0]["voice_id"]), pieces[0]["language"] or settings.language)
            db.execute(f"DELETE FROM segment WHERE id IN ({marks})", others)
            db.execute("UPDATE segment SET ord = ord - ? WHERE ord > ?", (len(others), pieces[-1]["ord"]))
            db.execute(
                "UPDATE segment SET ord = ?, source_text = ?, spoken_text = ?, transformations_json = ?, pronunciation_source = NULL, updated_at = ? WHERE id = ?",
                (pieces[0]["ord"], text, result.spoken, _transformations_json(result), now, parent),
            )
            db.execute("UPDATE job SET status = 'cancelled', finished_at = ? WHERE segment_id = ? AND status = 'queued'", (now, parent))
        return parent

    def orphan_audio_files(self) -> list[Path]:
        """Audio files not referenced by any artifact. Reported only; never deleted automatically."""
        with self.store.connect() as db:
            known = {Path(row["path"]).resolve() for row in db.execute("SELECT path FROM artifact UNION SELECT path FROM take")}
        return sorted(
            path for path in self.store.audio_dir.glob("*.wav") if path.resolve() not in known
        )
