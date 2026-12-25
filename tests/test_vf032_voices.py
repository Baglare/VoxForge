"""VF-032 D-E, VF-033 A-B: recordings, inspector, listening room, adaptive takes, visemes and S2S contract."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from tests.test_vf033_quality import RATE, voice
from voxforge.api.core import Core
from voxforge.audio.effects import write_pcm16
from voxforge.playground.prosody import VoxControls
from voxforge.playground.service import PlaygroundService
from voxforge.playground.workers import EngineManager
from voxforge.quality import reference
from voxforge.speech_to_speech import S2SError, SpeechToSpeech, status
from voxforge.studio import adaptive, visemes
from voxforge.studio.project import file_sha256
from voxforge.voices import blind, calibration
from voxforge.voices.recording import RecordingError, RecordingStudio

SCENE = Path(__file__).resolve().parents[1] / "examples" / "scene" / "gozlemevi_tr.json"


def quiet(seconds: float) -> np.ndarray:
    return np.random.default_rng(2).normal(0, 1e-4, int(seconds * RATE))


class VoiceToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        cls.core = Core(playground=PlaygroundService(cls.root / "playground", EngineManager(cls.root / "logs")), root=cls.root / "projects")
        cls.addClassCleanup(cls.core.close)
        cls.good = cls.root / "temiz.wav"
        write_pcm16(cls.good, np.concatenate([quiet(0.8), voice(8, noise=1e-4), quiet(0.7), voice(7, 180, noise=1e-4), quiet(0.8)]), RATE)

    def test_inspector_names_problems_and_cuts_in_silence(self) -> None:
        view = reference.inspect(self.good)
        self.assertNotIn("bad", {item["level"] for item in view["findings"]}, view["findings"])
        self.assertTrue(view["cuts"])
        samples = reference.read_mono(self.good)[0]
        for cut in view["cuts"]:  # kesitin iki ucu da sessizlikte
            for edge in (cut["start_ms"], cut["end_ms"]):
                at = int(edge * RATE / 1000)
                self.assertLess(np.abs(samples[max(0, at - 240) : at + 240]).max(), 0.01)
        bad = self.root / "kotu.wav"
        write_pcm16(bad, np.clip(voice(4, level=2.5, noise=0.05), -1, 1), RATE)
        self.assertLessEqual({"clipping", "noise"}, {item["code"] for item in reference.inspect(bad)["findings"]})
        self.assertEqual(reference.inspect(bad)["level"], "bad")
        one = self.root / "tek.wav"
        write_pcm16(one, voice(25, noise=1e-4), RATE)  # hiç gerçek ara yok
        view = reference.inspect(one)
        self.assertEqual((view["cuts"], "kendiniz" in view["cut_note"]), ([], True))

    def test_recording_is_immutable_and_versions_are_separate(self) -> None:
        studio = RecordingStudio(self.core.studio.root)
        with self.assertRaisesRegex(RecordingError, "iznini"):
            studio.add(self.good, name="Deneme", source_kind="file", permission="", language="tr")
        made = studio.add(self.good, name="Deneme", source_kind="file", permission="own", language="tr", script="tr-notr-1")
        digest = file_sha256(self.good)
        clean = studio.clean(made["id"], ["trim", "gain"])
        cut = studio.cut(made["id"], *(made["inspection"]["cuts"][0][key] for key in ("start_ms", "end_ms")))
        card = studio.get(made["id"])
        self.assertEqual((card["sha256"], file_sha256(Path(card["wav"])), [item["kind"] for item in card["versions"]]), (digest, digest, ["clean", "cut"]))
        self.assertLess(clean["details"]["after"]["duration"], clean["details"]["before"]["duration"])
        self.assertIn("identity_risk", clean["details"])
        self.assertEqual(studio.plan()["tr"][0]["recordings"], 1)
        character = self.core.characters.create("Kayıt kişisi")
        version = self.core.characters.add_version(character["id"], studio.audio(made["id"], cut["id"])[0], language="tr", permission="own")
        self.assertEqual(version["sha256"], cut["sha256"])
        Path(card["wav"]).write_bytes(b"x")
        with self.assertRaisesRegex(RecordingError, "Ham kayıt değişmiş"):
            studio.audio(made["id"])

    def test_listening_room_hides_names_until_everything_is_rated(self) -> None:
        rooms = blind.ListeningRooms(self.core.studio.root)
        plan = calibration.calibration("mock", None, {}, 1234, ["current", "seed"], ["tr"])
        self.assertEqual(plan["clips"], 6)
        room = rooms.create("calibration", "Pilot ayarı", plan["texts"], plan["candidates"])
        history = len(self.core.playground.history())
        maker = blind.playground_maker(self.core.playground, lambda key: Path(key), lambda candidate: None)
        self.assertEqual((rooms.make(room, maker), rooms.make(room, maker)), (6, 0))
        self.assertEqual(len(self.core.playground.history()), history)  # hızlı ses geçmişi adı ele vermez
        view = rooms.view(room)
        self.assertNotIn("Başka tohum", str(view))
        self.assertNotIn("7919", str(view))
        clips = [clip["id"] for text in view["texts"] for clip in text["clips"]]
        with self.assertRaisesRegex(blind.RoomError, "bütün sesleri"):
            rooms.close(room)
        with self.assertRaisesRegex(blind.RoomError, "gizlidir"):
            rooms.sheet(room)
        for clip in clips:
            rooms.rate(room, clip, {"naturalness": 4, "similarity": 3})
        closed = rooms.close(room)
        self.assertEqual({row["name"] for row in closed["result"]}, {"Şimdiki ayar", "Başka tohum"})
        decision = rooms.decide(room, 1, "deneme")
        self.assertEqual((decision["human_accepted"], decision["enough_for_default"]), (False, False))  # deneme sesi kabul sayılmaz
        self.assertTrue(all(clip["record"]["seed"] in (1234, 7919) and clip["sha256"] for clip in json.loads(rooms.sheet(room).read_text(encoding="utf-8"))["clips"]))
        self.assertEqual(VoxControls.from_dict({"cfg": 1.7, "steps": 15}).validated().cfg, 1.7)

    def test_scene_contract(self) -> None:
        scene = calibration.read_scene(SCENE)
        self.assertTrue(60 <= scene["estimated_seconds"] <= 90, scene["estimated_seconds"])
        self.assertEqual(len({line["role"] for line in scene["lines"]}), 4)

    def test_adaptive_takes_stop_early_and_never_select(self) -> None:
        report = lambda *codes: {"asr_checked": True, "metrics": {"duration": 4.0}, "findings": [{"code": code, "severity": "major", "confidence": "high", "source": "asr", "message": code} for code in codes]}  # noqa: E731
        lines = [{"id": n, "name": f"s{n}", "character": "a", "state": state, "reasons": [], "confidence": "high", "duration_s": 4.0, "weight": 4.0, "cache_key": f"k{n}", "selected_take": 0} for n, state in ((1, "ok"), (2, "suspect"), (3, "problem"))]
        takes = {n: [{"id": 0, "path": "a", "quality": report("missing_words"), "synthesis": {"seed": 1, "rtf": 1.0}}] for n in (1, 2, 3)}
        results = {3: iter([report()]), 2: iter([report("missing_words"), report("wrong_word")])}

        class Service:
            started: list[int] = []

            def take_view(self, slug, segment_id):
                return {"takes": takes[segment_id], "selected_take": 0, "cache_key": f"k{segment_id}"}

            def start_take(self, slug, segment_id, key):
                self.started.append(segment_id)
                takes[segment_id].append({"id": len(takes[segment_id]), "path": "b", "quality": next(results[segment_id]), "synthesis": {"seed": 9, "rtf": 1.0}})

            def wait(self, slug):
                return None

            def project_dir(self, slug):
                return VoiceToolTests.root

        service = Service()
        with mock.patch.object(adaptive.heatmap, "board", return_value={"lines": lines, "mock": False}):
            plan = adaptive.plan(service, "p", limit=2)
            self.assertEqual([line["id"] for line in plan["lines"]], [3, 2])
            self.assertEqual(len(adaptive.plan(service, "p", limit=3, minutes=1)["lines"]), 2)
            done = adaptive.run(service, "p", plan["token"], limit=2)
        self.assertEqual((service.started, done["made"]), ([3, 2, 2], 3))
        self.assertEqual([line["suggestion"]["take"] for line in done["lines"]], [1, None])
        self.assertEqual(len((self.root / adaptive.LOG).read_text(encoding="utf-8").splitlines()), 2)

    def test_viseme_track_is_continuous_and_labelled(self) -> None:
        self.assertEqual([viseme for _, viseme in visemes.phonemes("şapka", "tr")], ["CH", "aa", "PP", "kk", "aa"])
        self.assertEqual([viseme for _, viseme in visemes.phonemes("shine", "en")], ["CH", "ih", "nn"])
        rough = visemes.track(self.good, "Bir iki üç dört beş altı yedi", "tr", mock=True)
        self.assertEqual((rough["method"], rough["mock"], rough["verified_lip_sync"]), ("proportional", True, False))
        words = [{"word": "Merhaba", "start": 1.0, "end": 1.6, "prob": 0.9}, {"word": "dünya", "start": 1.55, "end": 2.1, "prob": 0.8}]
        timed = visemes.track(self.good, "Merhaba dünya", "tr", words=words)
        self.assertEqual(next(cue for cue in timed["cues"] if cue["viseme"] != "sil")["start_ms"], 1000)
        paths = visemes.export(self.root / "agiz", [{"name": "a", "track": rough}, {"name": "b", "track": timed}])
        self.assertEqual(len(visemes.load(paths[0])), 2)
        broken = {**timed, "cues": timed["cues"][1:]}
        with self.assertRaisesRegex(ValueError, "kesintisiz"):
            visemes.validate(broken)

    def test_speech_to_speech_waits_for_a_real_engine(self) -> None:
        self.assertEqual(status(self.core.registry.list())["status"], "WAITING_MODEL")
        character = self.core.characters.create("Hedef")
        version = self.core.characters.add_version(character["id"], self.good, language="tr", permission="own")
        s2s = SpeechToSpeech(self.core.studio.root, self.core.characters)
        with self.assertRaisesRegex(S2SError, "kime ait"):
            s2s.prepare(self.good, language="tr", permission="own", source=" ", card=character["id"], version=version["id"])
        request = s2s.prepare(self.good, language="tr", permission="own", source="Kendi performansım", card=character["id"], version=version["id"])
        with self.assertRaisesRegex(S2SError, "dönüşüm yapılmaz"):
            s2s.run(request["id"], None)
        self.assertEqual(s2s.get(request["id"])["status"], "waiting_model")

        class Contract:
            engine_id, capabilities = "sozlesme-denemesi", {"speech_to_speech": True, "mock": True}

            def convert(self, performance, target_reference, out, *, language):
                out.write_bytes(performance.read_bytes())
                return {"language": language}

        done = s2s.run(request["id"], Contract())
        self.assertEqual((done["output"]["mock"], done["target"]["sha256"]), (True, version["sha256"]))


if __name__ == "__main__":
    unittest.main()
