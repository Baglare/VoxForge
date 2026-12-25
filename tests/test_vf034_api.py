"""VF-034: every new screen's backend through the desktop API, with the test engine only."""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

import numpy as np
from fastapi.testclient import TestClient

from tests.test_vf033_quality import RATE, voice
from voxforge.api.app import create_app
from voxforge.api.core import Core
from voxforge.audio.effects import write_pcm16
from voxforge.playground.service import PlaygroundService
from voxforge.playground.workers import EngineBusy, EngineManager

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

    # ---- defects found by the independent review of this branch -------------------------------------
    def game(self, table: str, name: str = "tablo.csv", **options) -> str:
        """A test-engine game project with an imported translation table."""
        slug = self.post("game", name="Oyun", engine="mock", language=options.get("source_language", "en"))["slug"]
        self.load(slug, table, name, **options)
        return slug

    def load(self, slug: str, table: str, name: str = "tablo.csv", **options) -> dict:
        path, given = self.root / name, {"source_language": "en", **options}
        path.write_text(table, encoding="utf-8", newline="")
        plan = self.upload(f"loc/{slug}/import", "table", path, **given)
        self.upload(f"loc/{slug}/import", "table", path, **given, token=plan["token"])
        return plan

    def voice_lines(self, slug: str, *languages: str) -> list[dict]:
        plan = self.post(f"loc/{slug}", action="plan", languages=list(languages))
        self.post(f"loc/{slug}", action="lines", languages=list(languages), token=plan["token"])
        return self.core.game.lines(slug)

    def test_edited_text_drops_the_reading_of_the_old_text(self) -> None:
        slug = self.game("key,line_id,character_id,text_en,spoken_en\nk1,k1,pilot,Hello,Heh-lo\n")
        entry = self.core.localization.board(slug)["entries"][0]
        self.post(f"loc/{slug}", action="edit", entry=entry["id"], language="en", text="Goodbye", spoken="Heh-lo", origin="manual")
        self.assertEqual(self.voice_lines(slug, "en")[0]["spoken_text"], "Goodbye")
        self.post(f"loc/{slug}", action="edit", entry=entry["id"], language="en", text="Bye", spoken="Bay", origin="manual")
        self.assertEqual(self.voice_lines(slug, "en")[0]["spoken_text"], "Bay")  # yeni yazılan okunuş kalır

    def test_line_breaks_survive_the_table_but_not_the_speech(self) -> None:
        slug = self.game('"Key","SourceString","Comment"\n"k1","First row\\nSecond row","character=pilot"\n', language="en")
        self.assertEqual(self.voice_lines(slug, "en")[0]["source_text"], "First row Second row")
        view = self.core.localization.board(slug)
        self.assertEqual((view["entries"][0]["source_text"], view["counts"]["en"]), ("First row\nSecond row", {"waiting": 1}))
        for kind in ("unreal", "unity", "voxforge"):
            text = self.core.localization.export(slug, kind, language="en").read_text(encoding="utf-8-sig")
            self.assertIn("First row\\nSecond row" if kind == "unreal" else "First row\nSecond row", text)

    def test_regional_column_does_not_replace_the_exact_one(self) -> None:
        slug = self.game("Key,Id,Shared Comments,English(en),English (United Kingdom)(en-GB)\nk1,1,character=pilot,Hello,\n")
        plan = self.load(slug, "Key,Id,Shared Comments,English (United Kingdom)(en-GB),English(en)\nk1,1,character=pilot,Hiya,Hello there\n")
        self.assertIn("en-GB", " ".join(plan["warnings"]))
        self.assertEqual(self.core.localization.board(slug)["entries"][0]["source_text"], "Hello there")

    def test_spreadsheet_formulas_leave_as_text_and_come_back_unchanged(self) -> None:
        formula = '=HYPERLINK(""http://x"",""tik"")'
        slug = self.game(f'key,line_id,character_id,text_en\nk1,k1,pilot,"{formula}"\nk2,k2,pilot,-Wait!\n')
        lines = self.voice_lines(slug, "en")
        plain = formula.replace('""', '"')
        self.assertEqual([line["source_text"] for line in lines], [plain, "-Wait!"])
        table = self.core.localization.export(slug, "voxforge")
        self.assertIn("'=HYPERLINK", table.read_text(encoding="utf-8-sig"))
        again = self.core.localization.preview(slug, table.read_bytes(), table.name, source_language="en")
        self.assertEqual(again["counts"]["same"], 2)
        sheet = self.core.game.export_table(slug, ".csv")
        self.assertIn("'=HYPERLINK", sheet.read_text(encoding="utf-8-sig"))
        self.assertEqual(self.core.game.preview_import(slug, sheet.read_bytes(), sheet.name)["counts"]["same"], 2)
        self.core.game.generate(slug)
        self.core.studio.wait(slug, 60)
        self.core.builds.create(slug, kind="trial")
        manifest = self.core.builds.manifest(slug, 1)
        self.assertEqual(manifest["lines"][0]["source_text"], plain)
        self.assertIn(b"'=HYPERLINK", self.core.builds._files(slug, manifest)["lines.csv"][1])

    def test_busy_gpu_keeps_the_queue(self) -> None:
        slug = self.game("key,line_id,character_id,text_en\n" + "".join(f"k{i},k{i},pilot,Line number {i}.\n" for i in range(3)))
        self.voice_lines(slug, "en")
        with mock.patch.object(self.core.manager, "_start", side_effect=EngineBusy("Ekran kartını başka bir VoxForge işi kullanıyor.")):
            self.core.game.generate(slug)
            self.core.studio.wait(slug, 60)
        info = self.core.studio.progress(slug)
        self.assertEqual((info["counts"], info["worker_error"]), ({"queued": 3}, "Ekran kartını başka bir VoxForge işi kullanıyor."))
        self.core.studio.resume(slug)
        self.core.studio.wait(slug, 60)
        self.assertEqual(self.core.studio.progress(slug)["counts"], {"done": 3})

    def test_test_audio_is_never_a_human_yes(self) -> None:
        slug = self.game("key,line_id,character_id,text_en\nk1,k1,pilot,Hello.\n")
        self.voice_lines(slug, "en")
        self.core.game.generate(slug)
        self.core.studio.wait(slug, 60)
        line = self.core.game.lines(slug)[0]["segment_id"]
        self.assertIn("Deneme sesi", self.post(f"quality/{slug}", 400, action="accept", segments=[line])["error"])
        self.post(f"game/{slug}/action", 400, action="approve", segments=[line])
        self.assertEqual(self.call("GET", f"quality/{slug}")["counts"]["accepted"], 0)

    def test_changed_build_record_does_not_lock_the_project(self) -> None:
        slug = self.game("key,line_id,character_id,text_en\nk1,k1,pilot,Hello.\n")
        self.voice_lines(slug, "en")
        self.core.game.generate(slug)
        self.core.studio.wait(slug, 60)
        self.core.builds.create(slug, kind="trial")
        record = self.core.builds.folder(slug) / "0001.json"
        record.write_text(record.read_text(encoding="utf-8") + " ", encoding="utf-8")
        plan = self.post(f"builds/{slug}", action="view")["plan"]
        self.assertEqual((plan["base"], plan["counts"]["new"]), (None, 1))
        self.assertIn("değişmiş", plan["base_problem"])
        self.assertEqual(self.core.builds.create(slug, kind="trial")["number"], 2)

    def test_stopped_scene_comparison_continues_and_a_busy_lane_leaves_nothing(self) -> None:
        slug = self.upload("scene", "scene", EXAMPLES / "scene" / "gozlemevi_tr.json", engine="mock")["slug"]
        self.core.game.generate(slug)
        self.core.studio.wait(slug, 60)
        real, calls = self.core.editor.preview, []

        def once(*args, **kwargs):
            calls.append(kwargs["variant"])
            if len(calls) == 2:
                raise ValueError("durduruldu")
            return real(*args, **kwargs)

        with mock.patch.object(self.core.editor, "preview", side_effect=once):
            start = self.post(f"scene/{slug}/room", start_ms=0, end_ms=20_000)
            while self.call("GET", f"tasks/{start['id']}")["state"] == "running":
                time.sleep(0.05)
        self.task(self.post(f"rooms/{start['room']}", action="make"))
        self.assertEqual(self.call("GET", f"rooms/{start['room']}")["state"], "listening")
        rooms, gate = len(self.core.rooms.list()), threading.Event()
        with mock.patch.object(self.core.editor, "preview", side_effect=lambda *a, **k: gate.wait(20) and real(*a, **k)):
            busy = self.post(f"scene/{slug}/room", start_ms=0, end_ms=20_000)
            self.post(f"scene/{slug}/room", 400, start_ms=0, end_ms=20_000)
            gate.set()
            self.task(busy)
        self.assertEqual(len(self.core.rooms.list()), rooms + 1)

    def test_quick_scores_all_stay(self) -> None:
        maker = lambda text, language, item, folder: {"wav": write_pcm16(folder / "x.wav", np.zeros(800), RATE) or folder / "x.wav", "record": {}}  # noqa: E731
        room = self.core.rooms.create("casting", "Hız", [{"text": "Bir.", "language": "tr"}], [{"name": "A"}, {"name": "B"}])
        self.core.rooms.make(room, maker)
        clips = [clip["id"] for clip in self.core.rooms.view(room)["texts"][0]["clips"]]
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(lambda job: self.core.rooms.rate(room, job[0], {job[1]: 4}), [(clip, name) for clip in clips for name in ("naturalness", "similarity", "pronunciation", "acting")]))
        self.assertEqual([len(clip["scores"]) for clip in self.core.rooms.view(room)["texts"][0]["clips"]], [4, 4])

    def test_unsaved_recording_may_be_played_in_the_page(self) -> None:
        self.assertIn("media-src 'self' blob:;", self.client.get("/api/state").headers["content-security-policy"])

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
