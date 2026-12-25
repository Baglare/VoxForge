"""VF-031: an old project is never migrated silently and can go back to its old form."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from fastapi.testclient import TestClient

from voxforge.api.app import create_app
from voxforge.api.core import Core
from voxforge.playground.service import PlaygroundService
from voxforge.playground.workers import EngineManager
from voxforge.studio.store import MIGRATIONS, SCHEMA_VERSION, stored_version

TOKEN = "t" * 40


def old_project(folder: Path, version: int = 7) -> None:
    """A database exactly as that VoxForge version would have left it."""
    folder.mkdir(parents=True)
    settings = {"engine_id": "mock", "model_id": "mock", "reference_path": None, "preset": {}, "language": "tr", "max_chars": 220, "lexicon": []}
    with closing(sqlite3.connect(folder / "project.sqlite")) as db, db:
        db.execute("PRAGMA journal_mode = WAL")
        for number in range(1, version + 1):
            db.executescript(MIGRATIONS[number])
        db.execute("INSERT INTO project (id, name, created_at, settings_json) VALUES (1, 'Eski kitap', '2026-01-01', ?)", (json.dumps(settings),))
        db.execute("INSERT INTO chapter (id, title, source_text) VALUES (1, 'Eski kitap', '')")
        db.execute("INSERT INTO segment (id, ord, source_text, spoken_text, updated_at) VALUES (1, 0, 'Bir.', 'Bir.', '2026-01-01')")
        db.execute(f"PRAGMA user_version = {version}")


class UpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.folder = root / "projects" / "eski"
        old_project(self.folder)
        core = Core(playground=PlaygroundService(root / "playground", EngineManager(root / "logs")), root=root / "projects")
        self.addCleanup(core.close)
        self.http = TestClient(create_app(core, TOKEN), headers={"X-VoxForge-Token": TOKEN}, raise_server_exceptions=False)

    def test_asks_first_then_upgrades_and_returns(self) -> None:
        listed, = self.http.get("/api/projects").json()
        self.assertEqual((listed["kind"], listed["name"], listed["upgrade"]["backup"]), ("upgrade", "Eski kitap", "project.sqlite.bak-v7"))
        self.assertEqual(self.http.get("/api/projects/eski").status_code, 400)
        self.assertEqual(stored_version(self.folder), 7)  # bakmak yükseltmez
        self.assertEqual([path.name for path in self.folder.glob("*.bak-*")], [])

        done = self.http.post("/api/projects/eski/upgrade", json={"action": "upgrade"}).json()
        self.assertEqual((done["version"], [item["version"] for item in done["backups"]]), (SCHEMA_VERSION, [7]))
        self.assertEqual(self.http.get("/api/projects/eski").json()["total"], 1)

        self.assertEqual(self.http.post("/api/projects/eski/upgrade", json={"action": "rollback", "version": 3}).status_code, 400)
        back = self.http.post("/api/projects/eski/upgrade", json={"action": "rollback", "version": 7}).json()
        self.assertEqual((back["version"], stored_version(self.folder)), (7, 7))
        self.assertTrue((self.folder / back["set_aside"]).is_file())
        with closing(sqlite3.connect(self.folder / "project.sqlite")) as db:
            columns = [row[1] for row in db.execute("PRAGMA table_info(segment)")]
            self.assertNotIn("language", columns)  # eski sürümün tanıdığı biçim
            self.assertEqual(db.execute("SELECT spoken_text FROM segment").fetchone()[0], "Bir.")
        self.assertEqual(self.http.get("/api/projects").json()[0]["kind"], "upgrade")


if __name__ == "__main__":
    unittest.main()
