"""VF-034: every new screen's backend through the desktop API, with the test engine only."""

from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

import numpy as np
from fastapi.testclient import TestClient

from tests.test_vf033_quality import RATE, voice
from voxforge.api.app import create_app
from voxforge.api.core import Core
from voxforge.audio.effects import write_pcm16
from voxforge.playground.service import PlaygroundService
from voxforge.playground.workers import EngineManager

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class NewScreensApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.core = Core(playground=PlaygroundService(self.root / "playground", EngineManager(self.root / "logs")), root=self.root / "projects")
        self.addCleanup(self.core.close)
        self.client = TestClient(create_app(self.core, "t"), headers={"X-VoxForge-Token": "t"})

    def call(self, method: str, path: str, status: int = 200, **kwargs):
        reply = self.client.request(method, f"/api/{path}", **kwargs)
        self.assertEqual(reply.status_code, status, reply.text[:400])
        return reply.json()

    def post(self, path: str, status: int = 200, **body):
        return self.call("POST", path, status, json=body)

    def task(self, view: dict) -> dict:
        for _ in range(600):
            view = self.call("GET", f"tasks/{view['id']}")
            if view["state"] != "running":
                self.assertEqual(view["state"], "done", view["error"])
                return view["result"]
            time.sleep(0.05)
        self.fail("Görev bitmedi")

    def upload(self, path: str, field: str, file: Path, **data):
        with file.open("rb") as handle:
            return self.call("POST", path, files={field: (file.name, handle)}, data=data)

    def test_game_from_translation_to_published_build(self) -> None:
        slug = self.post("game", name="Liman", engine="mock", language="tr")["slug"]
        table = EXAMPLES / "localization" / "ornek_diyalog.csv"
        plan = self.upload(f"loc/{slug}/import", "table", table, source_language="tr")
        self.upload(f"loc/{slug}/import", "table", table, source_language="tr", token=plan["token"])
        lines = self.post(f"loc/{slug}", action="plan", languages=["tr", "en"])
        self.assertEqual(lines["counts"]["new"], 16)
        self.post(f"loc/{slug}", action="lines", languages=["tr", "en"], token=lines["token"])
        todo = self.call("GET", f"plan/{slug}")
        self.assertEqual((todo["todo"], todo["blockers"], todo["estimate"]["work_seconds"]), (16, [], None))
        self.post(f"game/{slug}/action", action="generate")
        self.assertTrue(any(item["slug"] == slug for item in self.call("GET", "jobs")["queues"]) or not self.core.studio.is_running(slug))
        self.core.studio.wait(slug)
        board = self.call("GET", f"quality/{slug}")
        self.assertEqual((board["counts"]["mock"], board["ready"], board["mock"]), (16, 16, True))
        self.assertTrue(all(line["audio"] for line in board["lines"]))
        self.assertNotIn(str(self.root), str(board))
        self.assertEqual(self.task(self.post(f"quality/{slug}", action="measure"))["measured"], len({line["cache_key"] for line in board["lines"]}))
        first = board["lines"][0]["id"]
        self.assertEqual(self.post(f"quality/{slug}", action="accept", segments=[first])["changed"], 1)
        self.assertEqual(len(self.call("GET", f"quality/{slug}/{first}")["takes"]), 1)
        heard = self.post(f"game/{slug}/master", segment=first, master="game")
        self.assertTrue(heard["clean"] and heard["processed"] and heard["report"]["steps"])
        view = self.post(f"builds/{slug}", action="view", options={"master": "game"})
        self.assertFalse(view["plan"]["final_ready"])
        view = self.post(f"builds/{slug}", action="create", kind="final", options={"master": "game"})
        for _ in range(200):
            state = self.call("GET", f"tasks/{view['id']}")
            if state["state"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(state["state"], "failed")  # deneme sesi son paket olamaz
        made = self.task(self.post(f"builds/{slug}", action="create", kind="trial", options={"master": "game"}))
        self.assertEqual((made["number"], made["lines"], made["mock"]), (1, 16, True))
        out = self.root / "oyun"
        out.mkdir()
        self.post(f"builds/{slug}", action="target", folder=str(out))
        done = self.task(self.post(f"builds/{slug}", action="publish", number=1))
        self.assertEqual(self.client.get(f"/media/{done['ticket']}").json()["number"], 1)
        files = self.task(self.post(f"visemes/{slug}", segments=[first]))
        self.assertEqual((files["lines"], [item["name"] for item in files["files"]]), (1, ["visemes.json", "visemes.csv"]))
        self.post(f"visemes/{slug}", 400, segments=[9999])

    def test_voice_tools_and_access(self) -> None:
        wav = self.root / "kayit.wav"
        quiet = np.random.default_rng(1).normal(0, 1e-4, int(0.6 * RATE))
        write_pcm16(wav, np.concatenate([quiet, voice(7, noise=1e-4), quiet, voice(6, 170, noise=1e-4), quiet]), RATE)
        self.call("POST", "recordings", 400, files={"audio": ("a.wav", wav.read_bytes())}, data={"name": "Ben"})
        card = self.upload("recordings", "audio", wav, name="Ben", permission="own", language="tr", script="tr-notr-1")
        self.assertTrue(card["audio"] and card["inspection"]["cuts"])
        cut = card["inspection"]["cuts"][0]
        card = self.post(f"recordings/{card['id']}", action="cut", start_ms=cut["start_ms"], end_ms=cut["end_ms"])
        card = self.post(f"recordings/{card['id']}", action="clean", steps=["trim", "gain"])
        self.assertNotIn(str(self.root), str(card))
        character = self.post("characters", action="create", name="Ben")["id"]
        version = self.post(f"recordings/{card['id']}", action="character", card=character, version=card["versions"][0]["id"])["id"]
        self.assertEqual(self.call("GET", f"characters/{character}/usage"), [])
        self.assertIn(self.post("inspect", voice=f"version:{character}:{version}")["level"], ("good", "care"))

        voices = [{"name": name, "engine": "mock", "seed": seed} for name, seed in (("Bir", 1), ("İki", 2))]
        start = self.post("rooms", kind="casting", title="Kaptan", texts=[{"text": "Dinle beni.", "language": "tr"}], candidates=voices)
        self.task(start)
        room = self.call("GET", f"rooms/{start['room']}")
        self.assertNotIn("Bir", str(room["texts"]))
        self.post(f"rooms/{start['room']}", 400, action="close")
        self.post(f"rooms/{start['room']}", 400, action="sheet")  # ayarlar puanlama bitene kadar gizli
        for clip in room["texts"][0]["clips"]:
            self.assertEqual(self.client.get(f"/media/{clip['audio']}").status_code, 200)
            self.post(f"rooms/{start['room']}", action="rate", clip=clip["id"], scores={"naturalness": 3})
        self.assertEqual(len(self.post(f"rooms/{start['room']}", action="close")["result"]), 2)
        sheet = self.post(f"rooms/{start['room']}", action="sheet")
        self.assertTrue(sheet["name"].endswith(".json") and sheet["ticket"])
        self.post("rooms", 400, kind="casting", title="x", texts=[{"text": "a", "language": "tr"}], candidates=[{**voices[0], "engine": "moss-tts-nano"}, voices[1]])

        scene = self.upload("scene", "scene", EXAMPLES / "scene" / "gozlemevi_tr.json", engine="mock")
        self.post(f"game/{scene['slug']}/action", action="generate")
        self.core.studio.wait(scene["slug"])
        self.post(f"editor/{scene['slug']}", action="edit", changes={"master:all": {"master": "narrator", "denoise": False}}, label="Mastering")
        start = self.post(f"scene/{scene['slug']}/room", start_ms=0, end_ms=12000)
        self.task(start)
        self.assertEqual(self.call("GET", f"rooms/{start['room']}")["total"], 3)

        text = "Kapı açıldı, çünkü rüzgâr çok sertti ve kimse onu tutamadı. " * 5
        self.assertTrue(self.post("segmentation", text=text, language="tr")["semantic"])
        book = self.call("POST", "projects", data={"name": "Kitap", "text": "NATO toplandı.", "engine": "mock"})["slug"]
        word = {"word": "NATO", "spoken": "nato"}
        self.assertTrue(self.post(f"lexicon/{book}", action="candidates", word="NATO", language="tr")["candidates"])
        plan = self.post(f"lexicon/{book}", action="preview", put=[word])
        self.assertEqual(self.post(f"lexicon/{book}", action="apply", put=[word], token=plan["token"])["changed"], plan["count"])

        access = self.call("GET", "access")
        self.assertEqual((access["mode"], access["mcp"]["status"]), ("off", "WAITING_RUNTIME"))
        self.assertEqual(self.post("access", mode="read", projects=[book])["mode"], "read")
        self.post("access", 400, projects=["../x"])
        self.assertEqual(self.call("GET", "experimental")["s2s"]["status"], "WAITING_MODEL")


if __name__ == "__main__":
    unittest.main()
