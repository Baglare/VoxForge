"""VF-027 (G01-G04): game line import, one dirty line, resume, derived sound and export."""

from __future__ import annotations

import csv
import json
import os
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_studio_takes import FakeSynthesisManager, write_wav  # noqa: E402

from voxforge.audio.effects import DEVICE_PRESETS, chain_hash, validate_chain  # noqa: E402
from voxforge.audio.subtitles import read_subtitles  # noqa: E402
from voxforge.studio.game import GameVoice  # noqa: E402
from voxforge.studio.lines import LineError, read_rows  # noqa: E402
from voxforge.studio.project import file_sha256  # noqa: E402
from voxforge.studio.service import StudioError, StudioService  # noqa: E402

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "game_voice" / "ornek_replikler.csv"


class GameVoiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.manager = FakeSynthesisManager()
        self.manager.resume.set()
        self.service = StudioService(self.root / "projects", manager=self.manager)
        self.game = GameVoice(self.service)
        self.slug = self.game.create("Liman", engine_id="voxcpm2")
        self.data = SAMPLE.read_bytes()

    def load(self) -> None:
        plan = self.game.preview_import(self.slug, self.data, SAMPLE.name)
        self.assertEqual(self.game.lines(self.slug), [])  # önizleme yazmaz
        self.assertEqual(self.game.apply_import(self.slug, self.data, SAMPLE.name, plan["token"])["new"], 16)
        for index, character in enumerate(("anlatici", "santral", "kurye")):
            reference = self.root / f"{character}.wav"
            write_wav(reference, 900 + index)
            self.game.assign_character(self.slug, character, self.service.add_voice(self.slug, character, reference))

    def generate(self, ids: list[int] | None = None) -> int:
        queued = self.game.generate(self.slug, ids)
        self.service.wait(self.slug, 20)
        return queued

    def line(self, line_id: str, language: str = "tr", variant: str = "") -> dict:
        return next(x for x in self.game.lines(self.slug) if (x["line_id"], x["language"], x["variant"]) == (line_id, language, variant))

    def test_g01_import_reports_bad_rows_and_keeps_takes(self) -> None:
        bad = self.data + (
            "LIMAN_001,anlatici,tr,Çakışan kimlik.,,,,,,clean\n"
            "../kacis,anlatici,tr,Yol kaçışı.,,,,,,clean\n"
            "liman_090,kurye,de,Falsche Sprache.,,,,,,clean\n"
            "liman_091,kurye,tr,Bilinmeyen efekt.,,,,,5,uzay\n"
            "liman_092,kurye,tr,Eksik sütun\n"
        ).encode()
        plan = self.game.preview_import(self.slug, bad, "x.csv")
        self.assertEqual(plan["counts"], {"new": 15, "changed": 0, "same": 0, "error": 6})  # çakışan iki satır da durur
        self.assertIn("Aynı kimlik", " ".join(plan["rows"][0]["errors"]))
        self.assertEqual(len(plan["rows"][-2]["errors"]), 2)
        for name in ("con", "a__b", "a..b", "x.", ""):
            row = {"line_id": name, "character_id": "k", "source_text": "Metin."}
            checked = self.game.preview_import(self.slug, json.dumps([row]).encode(), "x.json")
            self.assertEqual(checked["counts"]["error"], 1, name)
        with self.assertRaises(LineError):
            read_rows("line_id;ş".encode("cp1254"), ".csv")

        self.load()
        with self.assertRaises(StudioError):  # eski önizleme onayı artık geçmez
            self.game.apply_import(self.slug, bad, "x.csv", plan["token"])
        self.assertEqual(self.generate(), 16)
        self.assertEqual(self.game.preview_import(self.slug, self.data, "x.csv")["counts"]["same"], 16)

        before = {x["segment_id"]: x["audio_sha256"] for x in self.game.lines(self.slug)}
        edited = self.data.decode().replace("Kutuyu açma. Tekrar ediyorum, açma.", "Kutuya dokunma.").replace("3600,radio", "3700,radio")
        plan = self.game.preview_import(self.slug, edited.encode(), "x.csv")
        self.assertEqual([r["audio_changes"] for r in plan["rows"] if r["action"] == "changed"], [False, False, True])
        self.game.apply_import(self.slug, edited.encode(), "x.csv", plan["token"])
        dirty = self.game.lines(self.slug, state="changed")
        self.assertEqual([x["line_id"] for x in dirty], ["liman_007"])  # yalnız bir satır yeniden üretilir
        self.assertEqual(self.generate(), 1)
        after = {x["segment_id"]: x["audio_sha256"] for x in self.game.lines(self.slug)}
        self.assertEqual({k for k in after if after[k] != before[k]}, {dirty[0]["segment_id"]})
        self.assertEqual(len(self.game.lines(self.slug, language="en", character="santral", search="pier")), 2)

        table = self.game.export_table(self.slug)  # dışarı çıkan tablo değişiklik üretmeden geri girer
        self.assertEqual(self.game.preview_import(self.slug, table.read_bytes(), table.name)["counts"]["same"], 16)

    def test_g02_pause_restart_and_approval(self) -> None:
        self.load()
        self.manager.resume.clear()
        self.assertEqual(self.game.generate(self.slug), 16)
        self.assertTrue(self.manager.started.wait(5))
        self.service.pause(self.slug)
        self.manager.resume.set()
        self.service.wait(self.slug, 10)
        self.assertEqual(self.game.overview(self.slug)["counts"], {"done": 1, "queued": 15})
        service = StudioService(self.root / "projects", manager=self.manager)  # uygulama yeniden açıldı
        self.assertEqual(service.resume(self.slug), 15)
        service.wait(self.slug, 20)
        self.assertEqual(len(self.manager.calls), 16)  # hazır satır ikinci kez üretilmedi
        self.assertEqual(self.generate(), 0)

        line = self.line("liman_005")
        self.game.approve(self.slug, [line["segment_id"]])
        self.service.set_spoken(self.slug, line["segment_id"], "Paket kuru.")
        changed = self.line("liman_005")
        self.assertTrue(changed["approval_outdated"] and changed["changed"] and not changed["approved"])
        self.assertTrue(Path(line["audio_path"]).is_file())  # onaylı ses diskte kalır
        self.service.set_spoken(self.slug, line["segment_id"], line["spoken_text"])
        self.assertTrue(self.line("liman_005")["approved"])  # aynı metin aynı sese ve onaya döner

    def test_g03_only_the_derivative_follows_the_preset(self) -> None:
        self.load()
        self.generate()
        line = self.line("liman_002")
        first = self.game.derivative(self.slug, line)
        self.assertTrue(self.game.derivative(self.slug, line)["reused"])
        self.assertGreaterEqual(first["speech_kept"], 0.95)
        self.game.update_notes(self.slug, [line["segment_id"]], {"device_preset": "megaphone"})
        self.assertEqual(self.generate(), 0)
        second = self.game.derivative(self.slug, self.line("liman_002"))
        self.assertNotEqual((first["path"], first["sha256"]), (second["path"], second["sha256"]))
        self.assertEqual(file_sha256(Path(line["audio_path"])), line["audio_sha256"])
        Path(first["path"]).unlink()
        self.game.update_notes(self.slug, [line["segment_id"]], {"device_preset": "radio"})
        self.assertEqual(self.game.derivative(self.slug, self.line("liman_002"))["sha256"], first["sha256"])  # aynı girdi, aynı ses

        self.game.save_effect(self.slug, "eski_radyo", "Eski radyo", [{"op": "bandpass", "low": 500, "high": 2500}])
        self.assertEqual(self.game.update_notes(self.slug, [line["segment_id"]], {"device_preset": "eski_radyo"}), 1)
        for chain in ([{"op": "shell"}], [{"op": "gain", "db": 99}], [{"op": "gain", "file": "x"}], "radio"):
            with self.assertRaises(ValueError):
                validate_chain(chain)
        self.assertEqual(len({chain_hash(p["chain"]) for p in DEVICE_PRESETS.values()}), len(DEVICE_PRESETS))

    def test_g04_export_manifest_files_and_times(self) -> None:
        self.load()
        with self.assertRaises(StudioError):
            self.game.export(self.slug)
        self.generate()
        self.game.approve(self.slug, [self.line("liman_001")["segment_id"]])
        masters = {x["audio_path"]: x["audio_sha256"] for x in self.game.lines(self.slug)}
        for channels in (1, 2):
            result = self.game.export(self.slug, channels=channels)
            folder = Path(result["folder"])
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            rows = manifest["lines"]
            self.assertEqual((len(rows), len({row["clean_path"] for row in rows})), (16, 16))
            for row in rows:
                for kind in ("clean", "processed"):
                    if row[f"{kind}_path"]:
                        path = folder / row[f"{kind}_path"]
                        self.assertEqual(file_sha256(path), row[f"{kind}_sha256"])
                        with wave.open(str(path), "rb") as wav:
                            self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth()), (48000, channels, 2))
                self.assertEqual(bool(row["processed_path"]), row["device_preset"] != "clean")
                self.assertEqual((row["source_sample_rate"], row["duration_ms"]), (24000, 500))
            self.assertIn("clean/liman_005__tr__islak.wav", {row["clean_path"] for row in rows})
            self.assertEqual(len(manifest["needs_review"]), 15)  # denetlenmemiş satır son kabulde işaretli
            with (folder / "manifest.csv").open(encoding="utf-8-sig", newline="") as handle:
                self.assertEqual(len(list(csv.DictReader(handle))), 16)
            for language in ("tr", "en"):
                srt = read_subtitles((folder / f"reel_{language}.srt").read_bytes())
                self.assertEqual(srt, read_subtitles((folder / f"reel_{language}.vtt").read_bytes()))
                with wave.open(str(folder / f"reel_{language}.wav"), "rb") as wav:
                    self.assertAlmostEqual(srt[0][-1]["end_ms"], wav.getnframes() / 48, delta=1)
        self.assertEqual({path: file_sha256(Path(path)) for path in masters}, masters)  # temiz kayıtlar değişmedi

        bundle = self.service.backup(self.slug)
        restored = self.service.restore(bundle, "Liman kopya")
        self.assertEqual(self.game.overview(restored)["counts"], {"done": 16})
        self.assertEqual(self.game.export(restored)["lines"], 16)

    @patch.dict(os.environ, {"VOXFORGE_TTS_ENGINE": "mock"})
    def test_mock_projects_are_labelled(self) -> None:
        from scripts.mock_tts_engine import MockTTSEngine
        from voxforge.engines import wrap_backend

        engine = wrap_backend("mock", MockTTSEngine(), "mock")
        self.game = GameVoice(StudioService(self.root / "mock", lambda: engine))
        self.service = self.game.service
        self.slug = self.game.create("Deneme", engine_id="mock")
        self.load()
        self.generate()
        manifest = json.loads((Path(self.game.export(self.slug, reel=False)["folder"]) / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(manifest["mock"] and "MOCK" in manifest["label"] and all(row["mock"] for row in manifest["lines"]))


if __name__ == "__main__":
    unittest.main()
