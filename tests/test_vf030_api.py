"""VF-030 (U01-U03): desktop API boundary, model-free workflow end to end and clean shutdown."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from tests.test_vf033_quality import RATE, voice
from voxforge.api.app import create_app
from voxforge.api.core import Core
from voxforge.audio.effects import write_pcm16
from voxforge.playground.service import PlaygroundService
from voxforge.playground.workers import EngineManager

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "t" * 40
TABLE = ROOT / "examples" / "game_voice" / "ornek_replikler.csv"


class DesktopApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(cls._tmp.name)
        cls.core = Core(playground=PlaygroundService(root / "playground", EngineManager(root / "logs")), root=root / "projects")
        cls.core.studio.root.mkdir(parents=True)
        cls.app = create_app(cls.core, TOKEN, static=root / "yok", login_code="bir-kez")
        cls.http = TestClient(cls.app, headers={"X-VoxForge-Token": TOKEN}, raise_server_exceptions=False)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.core.close()
        cls._tmp.cleanup()

    def call(self, method: str, path: str, **kwargs):
        reply = self.http.request(method, path, **kwargs)
        self.assertEqual(reply.status_code, 200, f"{path}: {reply.text[:400]}")
        return reply.json()

    def finish(self, path: str) -> dict:
        for _ in range(400):
            view = self.call("GET", path)
            if view["state"] != "running":
                self.assertEqual(view["state"], "done", view)
                return view
            time.sleep(0.05)
        self.fail("Görev bitmedi")

    def ready(self, slug: str) -> dict:
        for _ in range(600):
            view = self.call("GET", f"/api/projects/{slug}")
            if not view["running"]:
                return view
            time.sleep(0.05)
        self.fail("Üretim bitmedi")

    def test_boundary(self) -> None:
        bare = TestClient(self.app)
        for headers in ({}, {"X-VoxForge-Token": "yanlis"}):
            self.assertEqual(bare.get("/api/state", headers=headers).status_code, 401)
        self.assertEqual(self.http.get("/api/state", headers={"Host": "kotu.example"}).status_code, 403)
        self.assertEqual(bare.post("/api/session", json={"code": "yanlis"}).status_code, 400)
        self.assertEqual(bare.post("/api/session", json={"code": "bir-kez"}).json(), {"token": TOKEN})
        self.assertEqual(bare.post("/api/session", json={"code": "bir-kez"}).status_code, 400)
        reply = self.http.get("/api/state", headers={"Origin": "https://kotu.example"})
        self.assertNotIn("access-control-allow-origin", reply.headers)
        self.assertIn("default-src 'none'", reply.headers["content-security-policy"])
        for path in ("/media/..%2F..%2FREADME.md", "/media/C:%5CWindows%5Cwin.ini", "/api/reveal/deneme", "/api/projects/..%2F..", "/api/projects/yok"):
            self.assertIn(self.http.get(path).status_code, (400, 404), path)
        self.assertIsNone(self.app.state.tickets.issue(ROOT / "README.md"))
        for path, body in (("/api/projects/x/run", {"action": "shell"}), ("/api/models/voxcpm2", {"action": "download"}), ("/api/voices/delete", {"key": "../x"})):
            self.assertEqual(self.http.post(path, json=body).status_code, 400, path)
        self.assertEqual(self.http.post("/api/restore", files={"bundle": ("../../x.exe/..", b"x")}).status_code, 400)

    def test_opens_without_models_and_never_fakes_them(self) -> None:
        state = self.call("GET", "/api/state")
        self.assertEqual(self.call("POST", "/api/settings", json={"scale": 150, "theme": "x", "path": "y"}), {"pro": False, "theme": "dark", "scale": 150, "language": "tr", "guide_seen": False})
        self.assertEqual(self.call("GET", "/api/state")["settings"]["scale"], 150)
        self.assertIn(state["worker"]["engine"], (None, "mock"))  # açılış gerçek model yüklemez
        engines = {item["id"]: item for item in state["engines"]}
        self.assertEqual(engines["mock"]["status"], "MOCK")
        self.assertFalse(engines["moss-tts-1.5"]["runnable"])
        models = self.call("GET", "/api/models")
        self.assertTrue(all(not m["installed"] for m in models["models"] if m["status"] in ("WAITING_MODEL", "BLOCKED")))
        waiting = next((m for m in models["models"] if m["status"] == "WAITING_MODEL"), None)
        if waiting:
            reply = self.http.post("/api/projects", data={"name": "x", "text": "Bir.", "engine": waiting["engine_variant"]})
            self.assertEqual(reply.status_code, 400, reply.text)
            reply = self.http.post("/api/quick", json={"engine": waiting["engine_variant"], "text": "Bir."})
            if reply.status_code == 200:  # görev açılır ama mock'a düşmeden hata verir
                while (task := self.call("GET", f"/api/tasks/{reply.json()['id']}"))["state"] == "running":
                    time.sleep(0.05)
                self.assertEqual(task["state"], "failed", task)

    def test_book_flow_with_test_voice(self) -> None:
        task = self.call("POST", "/api/quick", json={"engine": "mock", "text": "Merhaba.", "language": "tr"})
        record = self.finish(f"/api/tasks/{task['id']}")["result"]
        self.assertTrue(record["mock"] and record["audio"])
        self.assertTrue(self.call("GET", f"/api/peaks/{record['audio']}")["low"])
        made = self.call("POST", "/api/projects", data={"name": "Deneme", "engine": "mock", "language": "tr"}, files={"document": ("kitap.txt", "Bölüm 1\n\nBir cümle. İki cümle.".encode())})
        slug = made["slug"]
        self.assertEqual(self.call("POST", f"/api/projects/{slug}/run", json={"action": "start"})["count"], 3)
        view = self.ready(slug)
        self.assertEqual(view["counts"], {"done": 3})
        listed = {item["slug"]: item for item in self.call("GET", "/api/projects")}
        self.assertEqual((listed[slug]["name"], listed[slug]["kind"], listed[slug]["total"]), ("Deneme", "book", 3))
        self.assertNotIn(str(self.core.studio.root), json.dumps(view))  # sayfaya disk yolu gitmez
        first = view["segments"][0]
        audio = self.http.get(f"/media/{first['audio']}", headers={"Range": "bytes=0-99"})
        self.assertEqual((audio.status_code, len(audio.content)), (206, 100))
        takes = self.call("GET", f"/api/projects/{slug}/segments/{first['id']}/takes")
        self.assertEqual(len(takes["takes"]), 1)
        self.call("POST", f"/api/projects/{slug}/segments", json={"segments": [first["id"]], "changes": {"language": "en", "mix": {"gain_db": -2, "pause_s": 0.3}}})
        self.call("POST", f"/api/projects/{slug}/run", json={"action": "start", "segments": [first["id"]]})
        self.assertEqual(self.ready(slug)["segments"][0]["language"], "en")
        self.call("POST", f"/api/editor/{slug}", json={"action": "edit", "changes": {"track:narrator": {"gain_db": -3}}, "label": "Anlatıcı"})
        self.assertEqual(self.call("GET", f"/api/editor/{slug}")["history"]["undo"], "Anlatıcı")
        preview = self.call("POST", f"/api/editor/{slug}", json={"action": "preview", "start_ms": 0, "end_ms": 500})
        self.assertGreater(len(self.http.get(f"/media/{preview['audio']}").content), 1000)
        job = self.call("POST", f"/api/editor/{slug}", json={"action": "export", "format": "wav"})
        done = self.finish(f"/api/exports/{job['id']}")
        self.assertTrue(self.call("GET", f"/api/reveal/{done['result'][0]['ticket']}")["path"].endswith(done["result"][0]["name"]))
        self.call("POST", f"/api/director/{slug}", json={"action": "analyse"})
        self.assertEqual(len(self.call("GET", f"/api/director/{slug}")["lines"]), 3)

    def test_game_and_dub_flow_with_test_voice(self) -> None:
        slug = self.call("POST", "/api/game", json={"name": "Oyun", "engine": "mock"})["slug"]
        files = {"table": (TABLE.name, TABLE.read_bytes())}
        plan = self.call("POST", f"/api/game/{slug}/import", files=files)
        self.call("POST", f"/api/game/{slug}/import", files=files, data={"token": plan["token"]})
        self.call("POST", f"/api/game/{slug}/action", json={"action": "generate"})
        self.ready(slug)
        view = self.call("GET", f"/api/game/{slug}?language=en")
        self.assertTrue(view["mock"] and view["lines"] and all(line["state"] == "done" for line in view["lines"]))
        task = self.call("POST", f"/api/game/{slug}/action", json={"action": "export"})
        result = self.finish(f"/api/tasks/{task['id']}")["result"]
        self.assertTrue(result["mock"] and result["ticket"])

        srt = b"1\n00:00:00,000 --> 00:00:02,000\nHello.\n"
        dub = self.call("POST", "/api/dub", data={"name": "Sahne", "engine": "mock"}, files={"source": ("a.srt", srt)})["slug"]
        slot = self.call("GET", f"/api/dub/{dub}")["slots"][0]
        self.call("POST", f"/api/dub/{dub}", json={"action": "translate", "texts": {str(slot["segment_id"]): "Merhaba."}})
        self.call("POST", f"/api/dub/{dub}", json={"action": "generate"})
        self.ready(dub)
        self.assertTrue(self.call("GET", f"/api/dub/{dub}")["slots"][0]["audio"])

    def test_process_stops_with_its_window(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            env = {**os.environ, "VOXFORGE_API_TOKEN": TOKEN}
            process = subprocess.Popen(
                [sys.executable, "-m", "voxforge.api", "--parent", "--data", folder], cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            try:
                port = json.loads(process.stdout.readline())["port"]
                request = urllib.request.Request(f"http://127.0.0.1:{port}/api/projects", headers={"X-VoxForge-Token": TOKEN})
                for attempt in range(50):
                    try:
                        self.assertEqual(json.load(urllib.request.urlopen(request, timeout=5)), [])
                        break
                    except urllib.error.URLError:
                        time.sleep(0.1)
                # ffmpeg pencerenin borusunu devralırsa kilitlenir; ses ekleme bu yüzden süreç üzerinden sınanır
                wav = Path(folder) / "referans.wav"
                write_pcm16(wav, voice(18), RATE)
                form = httpx.post(f"http://127.0.0.1:{port}/api/voices", headers={"X-VoxForge-Token": TOKEN}, data={"name": "Deneme", "permission": "true"}, files={"audio": ("a.wav", wav.read_bytes())}, timeout=25)
                self.assertEqual(form.json(), {"key": "deneme"})
                self.assertTrue((Path(folder) / "profiles" / "deneme" / "profile.json").is_file())
                process.stdin.close()
                self.assertEqual(process.wait(30), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                process.stdout.close()


if __name__ == "__main__":
    unittest.main()
