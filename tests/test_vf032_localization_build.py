"""VF-032: localization table and versioned builds on a two-language 16-line fixture (test voice)."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path

from voxforge.playground.workers import EngineManager
from voxforge.studio.builds import JOURNAL, MANIFEST, Builds
from voxforge.studio.game import GameVoice
from voxforge.studio.localization import Localization, read_table, stable_line_id
from voxforge.studio.project import file_sha256
from voxforge.studio.service import StudioError, StudioService

FIXTURES = Path(__file__).resolve().parents[1] / "examples" / "localization"
CSV = (FIXTURES / "ornek_diyalog.csv").read_bytes()


class FakeModel:
    name = "sahte-model"

    def generate(self, system, prompt, schema):
        return json.dumps({"lines": [{"id": line["id"], "text": f"Öneri {line['id']}"} for line in json.loads(prompt)["lines"]]})


class LocalizationBuildTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        cls.manager = EngineManager(cls.root / "logs")
        cls.addClassCleanup(cls.manager.close)
        cls.service = StudioService(cls.root / "projects", manager=cls.manager)
        cls.service.root.mkdir()
        cls.game = GameVoice(cls.service)
        cls.loc, cls.builds = Localization(cls.service), Builds(cls.game)

    def project(self, name: str, data: bytes = CSV, filename: str = "t.csv", **options) -> str:
        slug = self.game.create(name, engine_id="mock", language="en")
        plan = self.loc.preview(slug, data, filename, source_language="en", **options)
        self.assertEqual(self.loc._entries(self.service.open(slug)), [])  # önizleme yazmaz
        self.loc.apply(slug, data, filename, plan["token"], source_language="en", **options)
        return slug

    def to_lines(self, slug: str) -> dict:
        plan = self.loc.lines_plan(slug, ["en", "tr"])
        return self.loc.lines_apply(slug, ["en", "tr"], plan["token"])

    def generate(self, slug: str) -> None:
        self.game.generate(slug)
        self.service.wait(slug, 120)

    def states(self, slug: str) -> dict[tuple[str, str], str]:
        return {(entry["line_id"], code): cell["state"] for entry in self.loc.board(slug)["entries"] for code, cell in entry["cells"].items()}

    def test_engine_formats(self) -> None:
        unity = read_table((FIXTURES / "ornek_unity.csv").read_bytes(), ".csv", source_language="en", namespace="Mission01")
        self.assertEqual((unity["format"], unity["languages"], unity["rows"][0]["character_id"]), ("unity", ["en", "tr"], "pilot"))
        unreal = read_table((FIXTURES / "ornek_unreal_en.csv").read_bytes().decode().encode("utf-16"), ".csv", source_language="en", language="en")
        self.assertEqual((unreal["format"], unreal["rows"][2]["texts"]["en"]["text"]), ("unreal", "Of course. The empty red crate, right?"))
        escaped = read_table(b'Key,SourceString\n"A","He said \\""go\\"".\\nNow."\n', ".csv", source_language="en", language="en")
        self.assertEqual(escaped["rows"][0]["texts"]["en"]["text"], 'He said "go".\nNow.')
        self.assertEqual(stable_line_id("M", "Kapı / Açıl"), stable_line_id("M", "Kapı / Açıl"))
        self.assertNotEqual(stable_line_id("M", "Kapı / Açıl"), stable_line_id("M", "Kapi / Acil"))
        slug = self.project("Biçimler", (FIXTURES / "ornek_unity.csv").read_bytes(), "u.csv", namespace="Mission01")
        for kind, language in (("voxforge", ""), ("unity", ""), ("unreal", "tr")):  # dışa aktarılan tablo geri gelince hiçbir şey değişmez
            path = self.loc.export(slug, kind, language=language)
            plan = self.loc.preview(slug, path.read_bytes(), path.name, source_language="en", language=language, namespace="" if kind == "voxforge" else "Mission01")
            self.assertEqual((plan["format"], plan["counts"]["same"], plan["removed"]), (kind, 8, []), plan)
        with self.assertRaisesRegex(StudioError, "schema"):
            read_table(b'{"lines": []}', ".json", source_language="en")

    def test_states_stay_separate(self) -> None:
        slug = self.project("Durumlar")
        self.assertEqual(set(self.states(slug).values()), {"no_line"})
        self.assertEqual(self.to_lines(slug)["new"], 16)
        table = CSV.decode("utf-8-sig").splitlines()
        table[1] = table[1].replace("Too quiet.", "Far too quiet.")  # yalnız İngilizce değişti: Türkçe eski kaldı
        table[2] = table[2].replace("Kurye yedi, kırmızı sandığı 21:40'ta al.", "Kurye 7, kırmızı sandığı 21:40'ta al.")
        del table[8]
        table += [table[3], "New/Key,Mission01,m01_009,,pilot,,calm,,Hello again.,,,"]
        data = "\n".join(table).encode()
        plan = self.loc.preview(slug, data, "t.csv", source_language="en")
        self.assertEqual(plan["counts"], {"new": 1, "changed": 2, "same": 4, "error": 2})
        self.assertEqual([item["line_id"] for item in plan["removed"]], ["m01_008"])
        with self.assertRaisesRegex(StudioError, "önizlemeden sonra"):
            self.loc.apply(slug, data + b"\n", "t.csv", plan["token"], source_language="en")
        self.loc.apply(slug, data, "t.csv", plan["token"], source_language="en", mark_removed=True)
        states = self.states(slug)
        self.assertEqual(
            [states[key] for key in (("m01_001", "en"), ("m01_001", "tr"), ("m01_002", "tr"), ("m01_008", "tr"), ("m01_009", "tr"), ("m01_003", "tr"))],
            ["text_changed", "outdated", "text_changed", "removed", "missing", "waiting"],
        )
        self.assertEqual(len(self.game.lines(slug)), 16)  # silinen kaynak ses satırını silmez
        entry = next(item for item in self.loc.board(slug)["entries"] if item["line_id"] == "m01_009")
        draft, = self.loc.suggest(slug, FakeModel(), "tr", [entry["id"]])
        self.assertEqual(self.states(slug)[("m01_009", "tr")], "missing")  # öneri kendiliğinden kaydedilmez
        self.loc.edit(slug, entry["id"], "tr", draft["text"], origin="model")
        self.assertEqual(self.states(slug)[("m01_009", "tr")], "no_line")

    def test_only_two_lines_are_rebuilt_and_the_old_build_comes_back(self) -> None:
        slug = self.project("Paket")
        self.to_lines(slug)
        self.generate(slug)
        options = {"master": "game", "mapping": "unity"}
        plan = self.builds.plan(slug, options)
        self.assertEqual((plan["counts"]["new"], plan["needs"]["render"], plan["final_ready"], plan["mock"]), (16, 16, False, True))
        with self.assertRaisesRegex(StudioError, "deneme sesi"):
            self.builds.create(slug, options)
        self.assertEqual(self.builds.create(slug, options, kind="trial")["number"], 1)
        first = self.builds.manifest(slug, 1)

        # iki satır değişir: biri çeviriyle, biri kaynak metinle
        entries = {entry["line_id"]: entry["id"] for entry in self.loc.board(slug)["entries"]}
        self.loc.edit(slug, entries["m01_004"], "tr", "Hemen geri dön, köprü kapanıyor.")
        self.loc.edit(slug, entries["m01_008"], "en", "Delivery confirmed. Sleep well.")
        lines = self.loc.lines_plan(slug, ["en", "tr"])
        self.assertEqual((lines["counts"]["changed"], lines["resynthesis"]), (2, 2))
        self.loc.lines_apply(slug, ["en", "tr"], lines["token"])
        plan = self.builds.plan(slug, options)
        self.assertEqual((plan["counts"]["changed"], plan["counts"]["same"], plan["needs"]["synthesis"]), (2, 14, 2))
        self.assertEqual({tuple(row["reasons"]) for row in plan["rows"] if row["status"] == "changed"}, {("metin", "okunuş")})
        self.assertIsNotNone(plan["estimate"]["speech_seconds"])
        self.assertEqual(self.game.generate(slug), 2)
        self.service.wait(slug, 120)
        self.assertEqual(self.builds.create(slug, options, kind="trial")["number"], 2)
        diff = self.builds.diff(slug, 1, 2)
        self.assertEqual((sorted(diff["changed"]), diff["same_clean_audio"], diff["added"]), (["m01_004__tr", "m01_008__en"], 14, []))

        # yalnız mastering değişirse ham ses yeniden üretilmez
        plan = self.builds.plan(slug, {**options, "master": "dub"})
        self.assertEqual((plan["needs"]["synthesis"], plan["needs"]["render"], plan["counts"]["changed"]), (0, 16, 16))

        chosen = self.root / "oyun-sesleri"
        chosen.mkdir()
        self.builds.set_target(slug, chosen)
        done = self.builds.publish(slug, 1)
        target = Path(done["folder"])
        untouched = target / "clean" / "m01_001__en.wav"
        meta = target / "clean" / "m01_001__en.wav.meta"
        meta.write_text("guid: 1", encoding="utf-8")  # Unity'nin yanına yazdığı dosya
        stamp = untouched.stat().st_mtime_ns
        done = self.builds.publish(slug, 2)
        self.assertEqual(done["written"], 10)  # 2 temiz + 2 işlenmiş WAV, lines.csv, unity.csv, iki dilin SRT ve VTT dosyası
        self.assertEqual((untouched.stat().st_mtime_ns, meta.is_file()), (stamp, True))
        self.assertEqual((self.builds.published(slug)["number"], self.builds.published(slug)["ok"]), (2, True))
        self.builds.publish(slug, 1)
        for row in first["lines"]:
            self.assertEqual(file_sha256(target / row["processed_path"]), row["processed_sha256"])
        with (target / "unity.csv").open(encoding="utf-8", newline="") as handle:
            self.assertEqual(next(csv.DictReader(handle))["Key"], "Dock/Greeting")

        # yabancı veya dışarıda değişmiş dosya: hiçbir şey yazılmaz
        untouched.write_bytes(b"elle")
        with self.assertRaisesRegex(StudioError, "dışarıda değiştirilmiş"):
            self.builds.publish(slug, 2)
        self.assertEqual((untouched.read_bytes(), (target / JOURNAL).exists()), (b"elle", False))
        self.assertFalse(self.builds.published(slug)["ok"])
        self.builds.publish(slug, 2, overwrite_edited=True)

        # yarıda kesilen yazma sonraki yayınla tamamlanır
        (target / JOURNAL).write_text(json.dumps({"number": 1, "owned": {name: [digest] for name, digest in json.loads((target / MANIFEST).read_text(encoding="utf-8"))["files"].items()}}), encoding="utf-8")
        self.assertTrue(self.builds.published(slug)["interrupted"])
        self.assertTrue(self.builds.publish(slug, 1)["folder"] and self.builds.published(slug)["ok"])

        stored = next((self.builds.folder(slug) / "objects").glob("*.wav"))
        stored.write_bytes(b"bozuk")
        self.assertFalse(all(self.builds.verify(slug, number)["ok"] for number in (1, 2)))
        with self.assertRaisesRegex(StudioError, "Sürücü kökü|VoxForge proje"):
            self.builds.set_target(slug, self.service.root)

    def test_gap_never_becomes_final(self) -> None:
        slug = self.project("Eksik")
        self.to_lines(slug)
        first = self.game.lines(slug)[0]["segment_id"]
        self.game.generate(slug, [first])
        self.service.wait(slug, 60)
        self.assertIn("15 repliğin sesi", self.builds.plan(slug)["final_blockers"][0])
        self.builds.create(slug, kind="trial")
        manifest = self.builds.manifest(slug, 1)
        self.assertEqual((manifest["complete"], len(manifest["missing"]), manifest["mock"], manifest["build_kind"]), (False, 15, True, "trial"))


if __name__ == "__main__":
    unittest.main()
