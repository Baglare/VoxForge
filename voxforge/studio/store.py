"""SQLite storage for a Studio project (VF-005).

One project = one folder: ``project.sqlite`` (metadata only) + ``audio/``.
Schema changes go through ``MIGRATIONS`` keyed by ``PRAGMA user_version``; an
existing database is copied to ``project.sqlite.bak-v<old>`` before migrating.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Iterator

DB_FILENAME = "project.sqlite"
AUDIO_DIRNAME = "audio"

MIGRATIONS: dict[int, str] = {
    1: """
    CREATE TABLE project (
        id INTEGER PRIMARY KEY CHECK (id = 1),
        name TEXT NOT NULL,
        created_at TEXT NOT NULL,
        settings_json TEXT NOT NULL
    );
    CREATE TABLE segment (
        id INTEGER PRIMARY KEY,
        ord INTEGER NOT NULL,
        paragraph INTEGER NOT NULL DEFAULT 0,
        source_text TEXT NOT NULL,
        spoken_text TEXT NOT NULL,
        transformations_json TEXT NOT NULL DEFAULT '[]',
        voice_id TEXT,
        updated_at TEXT NOT NULL
    );
    CREATE INDEX segment_ord ON segment(ord);
    CREATE TABLE artifact (
        id INTEGER PRIMARY KEY,
        segment_id INTEGER NOT NULL REFERENCES segment(id) ON DELETE CASCADE,
        cache_key TEXT NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        duration_s REAL NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (segment_id, cache_key)
    );
    CREATE INDEX artifact_key ON artifact(cache_key);
    CREATE TABLE job (
        id INTEGER PRIMARY KEY,
        segment_id INTEGER NOT NULL REFERENCES segment(id) ON DELETE CASCADE,
        cache_key TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('queued','running','done','failed','cancelled')),
        attempts INTEGER NOT NULL DEFAULT 0,
        error TEXT,
        queued_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT
    );
    CREATE INDEX job_status ON job(status, id);
    """,
    # v2: worker lease. A running job is recovered only when its heartbeat is stale,
    # so reopening a project while a worker is active does not start the job twice.
    2: """
    ALTER TABLE job ADD COLUMN worker_id TEXT;
    ALTER TABLE job ADD COLUMN heartbeat_at REAL;
    """,
    # v3: character voices (VF-007). segment.voice_id holds a voice key; NULL = narrator
    # (the project's default reference and preset).
    3: """
    CREATE TABLE voice (
        key TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        reference_path TEXT,
        preset_json TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    );
    """,
    4: """
    ALTER TABLE job ADD COLUMN seed INTEGER;
    ALTER TABLE artifact ADD COLUMN quality_json TEXT;
    ALTER TABLE artifact ADD COLUMN synthesis_json TEXT;
    CREATE TABLE take (
        id INTEGER PRIMARY KEY,
        artifact_id INTEGER NOT NULL REFERENCES artifact(id) ON DELETE CASCADE,
        seed INTEGER NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        duration_s REAL NOT NULL,
        quality_json TEXT,
        synthesis_json TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE (artifact_id, seed)
    );
    CREATE TABLE take_selection (
        id INTEGER PRIMARY KEY,
        artifact_id INTEGER NOT NULL REFERENCES artifact(id) ON DELETE CASCADE,
        take_id INTEGER REFERENCES take(id) ON DELETE CASCADE
    );
    CREATE INDEX take_selection_stack ON take_selection(artifact_id, id);
    """,
    5: """
    CREATE TABLE chapter (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        source_text TEXT NOT NULL
    );
    INSERT INTO chapter (id, title, source_text) SELECT 1, name, '' FROM project;
    ALTER TABLE project ADD COLUMN source_format TEXT;
    ALTER TABLE segment ADD COLUMN chapter_id INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE segment ADD COLUMN pronunciation_source TEXT;
    CREATE INDEX segment_chapter ON segment(chapter_id, ord);
    """,
    6: """
    ALTER TABLE voice ADD COLUMN design_version TEXT;
    """,
    7: """
    CREATE TABLE segment_mix (
        id INTEGER PRIMARY KEY,
        segment_id INTEGER NOT NULL REFERENCES segment(id) ON DELETE CASCADE,
        gain_db REAL NOT NULL CHECK (gain_db BETWEEN -24 AND 12),
        pause_s REAL CHECK (pause_s BETWEEN 0 AND 5)
    );
    CREATE INDEX segment_mix_stack ON segment_mix(segment_id, id);
    """,
    # v8 (VF-025): per-line language; NULL = project language, so existing cache keys stay valid.
    8: """
    ALTER TABLE segment ADD COLUMN language TEXT;
    """,
    # v9 (VF-027): game lines live on ordinary segments, so queue, takes and backup stay shared.
    # segment.style is a line's own spoken-style instruction (NULL = the voice's preset).
    9: """
    ALTER TABLE project ADD COLUMN kind TEXT NOT NULL DEFAULT 'book';
    ALTER TABLE segment ADD COLUMN style TEXT;
    CREATE TABLE line_character (
        id TEXT PRIMARY KEY,
        voice_key TEXT REFERENCES voice(key)
    );
    CREATE TABLE line (
        segment_id INTEGER PRIMARY KEY REFERENCES segment(id) ON DELETE CASCADE,
        line_id TEXT NOT NULL,
        language TEXT NOT NULL,
        variant TEXT NOT NULL DEFAULT '',
        character_id TEXT NOT NULL REFERENCES line_character(id),
        emotion TEXT NOT NULL DEFAULT '',
        delivery_hint TEXT NOT NULL DEFAULT '',
        target_duration_ms INTEGER,
        device_preset TEXT NOT NULL DEFAULT 'clean',
        approved_sha256 TEXT,
        approved_at TEXT
    );
    CREATE UNIQUE INDEX line_identity ON line(line_id COLLATE NOCASE, language, variant COLLATE NOCASE);
    CREATE TABLE effect_preset (
        key TEXT PRIMARY KEY,
        label TEXT NOT NULL,
        chain_json TEXT NOT NULL
    );
    CREATE TABLE derivative (
        id INTEGER PRIMARY KEY,
        source_sha256 TEXT NOT NULL,
        chain_hash TEXT NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        report_json TEXT NOT NULL,
        UNIQUE (source_sha256, chain_hash)
    );
    """,
    # v10 (VF-028): direction plan per segment. source_sha256 ties an entry to the text it was made for;
    # direction_log holds before/after states for undo and redo.
    10: """
    ALTER TABLE segment ADD COLUMN split_from INTEGER;
    CREATE TABLE direction (
        segment_id INTEGER PRIMARY KEY REFERENCES segment(id) ON DELETE CASCADE,
        entry_json TEXT NOT NULL,
        origin TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('suggested', 'approved', 'rejected')),
        source_sha256 TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE direction_log (
        id INTEGER PRIMARY KEY,
        label TEXT NOT NULL,
        before_json TEXT NOT NULL,
        after_json TEXT NOT NULL,
        undone INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    """,
    # v11 (VF-029): non-destructive edit list, the user's own audio layers and dubbing slots.
    11: """
    CREATE TABLE edl (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
    CREATE TABLE edl_log (
        id INTEGER PRIMARY KEY,
        label TEXT NOT NULL,
        before_json TEXT NOT NULL,
        after_json TEXT NOT NULL,
        undone INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE media (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        path TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        seconds REAL NOT NULL,
        permission TEXT NOT NULL,
        origin_path TEXT,
        created_at TEXT NOT NULL
    );
    CREATE TABLE slot (
        segment_id INTEGER PRIMARY KEY REFERENCES segment(id) ON DELETE CASCADE,
        start_ms INTEGER NOT NULL,
        end_ms INTEGER NOT NULL,
        original_text TEXT NOT NULL,
        original_language TEXT NOT NULL,
        translated INTEGER NOT NULL DEFAULT 0
    );
    """,
    # v12 (VF-032/033): localization table (text master, separate from the audio lines), versioned
    # builds, measured acoustics per WAV and the listener's acceptance of book lines.
    12: """
    ALTER TABLE project ADD COLUMN export_dir TEXT;
    CREATE TABLE loc_entry (
        id INTEGER PRIMARY KEY,
        line_id TEXT NOT NULL,
        variant TEXT NOT NULL DEFAULT '',
        namespace TEXT NOT NULL DEFAULT '',
        string_key TEXT NOT NULL,
        character_id TEXT NOT NULL DEFAULT '',
        source_language TEXT NOT NULL,
        source_text TEXT NOT NULL,
        context TEXT NOT NULL DEFAULT '',
        emotion TEXT NOT NULL DEFAULT '',
        target_duration_ms INTEGER,
        removed_at TEXT,
        updated_at TEXT NOT NULL
    );
    CREATE UNIQUE INDEX loc_identity ON loc_entry(line_id COLLATE NOCASE, variant COLLATE NOCASE);
    CREATE TABLE loc_text (
        entry_id INTEGER NOT NULL REFERENCES loc_entry(id) ON DELETE CASCADE,
        language TEXT NOT NULL,
        text TEXT NOT NULL,
        spoken_text TEXT NOT NULL DEFAULT '',
        source_sha256 TEXT NOT NULL,
        origin TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        PRIMARY KEY (entry_id, language)
    );
    CREATE TABLE build (
        id INTEGER PRIMARY KEY,
        kind TEXT NOT NULL CHECK (kind IN ('final', 'trial')),
        label TEXT NOT NULL DEFAULT '',
        manifest_sha256 TEXT NOT NULL,
        summary_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    CREATE TABLE acoustic (
        sha256 TEXT PRIMARY KEY,
        version TEXT NOT NULL,
        metrics_json TEXT NOT NULL
    );
    CREATE TABLE acceptance (
        segment_id INTEGER PRIMARY KEY REFERENCES segment(id) ON DELETE CASCADE,
        sha256 TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """,
}
SCHEMA_VERSION = max(MIGRATIONS)


def stored_version(folder: Path) -> int:
    """Schema version on disk, read without migrating anything."""
    with closing(sqlite3.connect((Path(folder) / DB_FILENAME).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return int(db.execute("PRAGMA user_version").fetchone()[0])


def backups(folder: Path) -> list[tuple[int, Path]]:
    """``(old version, file)`` of the copies made before a schema change, newest version first."""
    prefix = f"{DB_FILENAME}.bak-v"
    found = [(int(path.name[len(prefix):]), path) for path in Path(folder).glob(prefix + "*") if path.name[len(prefix):].isdigit()]
    return sorted(found, reverse=True)


class ProjectStore:
    """Short-lived connections per operation so a worker thread can share the file (WAL)."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self.db_path = self.folder / DB_FILENAME
        self.audio_dir = self.folder / AUDIO_DIRNAME
        self.folder.mkdir(parents=True, exist_ok=True)
        self.audio_dir.mkdir(exist_ok=True)
        self._migrate()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """``BEGIN IMMEDIATE`` so claims and state changes are atomic across processes/threads."""
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            connection.execute("COMMIT")

    def schema_version(self) -> int:
        with self.connect() as connection:
            return int(connection.execute("PRAGMA user_version").fetchone()[0])

    def backup_to(self, target: Path) -> Path:
        """Consistent copy via the SQLite backup API.

        In WAL mode recent commits may live only in ``project.sqlite-wal``; a plain
        file copy of the main database would silently miss them.
        """
        temporary = target.with_name(target.name + ".partial")
        temporary.unlink(missing_ok=True)
        with self.connect() as source:
            destination = sqlite3.connect(temporary)
            try:
                source.backup(destination)
            finally:
                destination.close()
        os.replace(temporary, target)
        return target

    def roll_back(self, version: int) -> Path:
        """Put the copy made before the upgrade back; the current database is set aside, not deleted."""
        source = self.db_path.with_name(f"{DB_FILENAME}.bak-v{version}")
        if not source.is_file():
            raise FileNotFoundError(f"v{version} yedeği yok.")
        with closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA quick_check").fetchone()[0] != "ok" or db.execute("PRAGMA user_version").fetchone()[0] != version:
                raise ValueError("Yedek veritabanı okunamadı; hiçbir şey değişmedi.")
        aside = self.db_path.with_name(f"{DB_FILENAME}.v{self.schema_version()}-{time.strftime('%Y%m%d-%H%M%S')}")
        self.backup_to(aside)
        with self.connect() as db:  # WAL dosyaları yanlış veritabanına uygulanmasın
            if db.execute("PRAGMA journal_mode = DELETE").fetchone()[0] != "delete":
                raise sqlite3.OperationalError("Proje başka bir pencerede açık.")
        temporary = self.db_path.with_name(DB_FILENAME + ".partial")
        shutil.copyfile(source, temporary)
        os.replace(temporary, self.db_path)
        return aside

    def _migrate(self) -> None:
        existed = self.db_path.is_file()
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
        with self.transaction() as connection:
            current = int(connection.execute("PRAGMA user_version").fetchone()[0])
            if current > SCHEMA_VERSION:
                raise RuntimeError(
                    f"Proje veritabani daha yeni bir surumden ({current}); bu VoxForge surumu {SCHEMA_VERSION} destekliyor."
                )
            if existed and 0 < current < SCHEMA_VERSION:
                self.backup_to(self.db_path.with_name(f"{DB_FILENAME}.bak-v{current}"))
            for version in range(current + 1, SCHEMA_VERSION + 1):
                statement = ""
                for line in MIGRATIONS[version].splitlines(keepends=True):
                    statement += line
                    if sqlite3.complete_statement(statement):
                        connection.execute(statement)
                        statement = ""
                connection.execute(f"PRAGMA user_version = {version}")
