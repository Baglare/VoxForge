"""VF-033 C and E: meaning-based segmentation, character dictionary and pronunciation lab."""

from __future__ import annotations

import tempfile
import unittest
import wave
from pathlib import Path

from voxforge.playground.workers import EngineManager
from voxforge.studio import resegment
from voxforge.studio.lexicon import PronunciationLab
from voxforge.studio.service import StudioError, StudioService, format_lexicon, parse_lexicon
from voxforge.text.pronunciation import candidates, syllables_tr
from voxforge.text.semantic import semantic_units
from voxforge.text.segment import segment_text

LONG = "Gemi limana yaklaşırken kaptan bütün ışıkları söndürdü, çünkü kıyıda bekleyen adamların onu görmesini istemiyordu; mürettebat ise nefesini tutmuş, dalgaların sesinden başka hiçbir şey duymadan güvertede bekliyordu ama kimse geri dönmeyi önermedi."


def texts(text: str, limit: int = 220, language: str = "tr", **options) -> list[str]:
    return [unit.segment.text for unit in semantic_units(text, limit, language=language, **options)]


class SemanticTests(unittest.TestCase):
    def test_boundaries(self) -> None:
        self.assertEqual(texts("Evet. Gidelim hemen. Kapının önünde uzun süre sessizce bekledik."), ["Evet. Gidelim hemen. Kapının önünde uzun süre sessizce bekledik."])
        self.assertEqual(len(texts("Dr. Ayşe Kaya 3. kata çıktı. A. Yılmaz ise aşağıda, büyük kapının yanında bekledi.")), 2)
        self.assertEqual(len(texts("Mr. Reed met the U.S. envoy at 5 p.m. They talked about the old harbour for hours.", language="en")), 2)
        self.assertEqual(texts("“Gel buraya!” dedi yaşlı adam sakin ve kararlı bir sesle."), ["“Gel buraya!” dedi yaşlı adam sakin ve kararlı bir sesle."])
        self.assertEqual(texts("— Geldin mi?\n— Geldim."), ["— Geldin mi?", "— Geldim."])  # konuşmacılar birleşmez

    def test_long_sentences_are_never_chopped_inside_a_word_or_name(self) -> None:
        for limit in (60, 90, 120):
            units = semantic_units(LONG, limit)
            self.assertEqual(" ".join(unit.segment.text for unit in units), LONG)
            self.assertTrue(all(len(unit.segment.text) <= limit for unit in units), [unit.segment.text for unit in units])
            for unit in units:
                self.assertEqual(LONG[unit.segment.start : unit.segment.end], unit.segment.text)
        self.assertTrue(texts(LONG, 120)[0].endswith("istemiyordu;"), texts(LONG, 120))  # noktalı virgül, virgül ve bağlaçtan güçlüdür
        word = "a" * 70
        unit, = [unit for unit in semantic_units(f"Kısa {word} son.", 30) if word in unit.segment.text]
        self.assertEqual(unit.reason, "over_limit")
        name = "Kuzey Rüzgârı Feneri"
        text = f"Uzun yolun sonunda nihayet {name} göründü ve herkes sustu"
        start = text.index(name)
        self.assertTrue(any(name in piece for piece in texts(text, 40, protected=[(start, start + len(name))])))


class ProjectTextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.addClassCleanup(cls._tmp.cleanup)
        cls.root = Path(cls._tmp.name)
        manager = EngineManager(cls.root / "logs")
        cls.addClassCleanup(manager.close)
        cls.service = StudioService(cls.root / "projects", manager=manager)

    def test_copy_keeps_unchanged_audio(self) -> None:
        text = "Bu paragraf iki yöntemde de aynı kalan tek ve yeterince uzun bir cümledir.\n\nEvet. Tamam. Şimdi hep birlikte yola çıkıyoruz arkadaşlar."
        slug = self.service.create("Kitap", text, None, engine_id="mock")
        self.service.start(slug)
        self.service.wait(slug, 60)
        before = self.service.segments(slug)
        view = resegment.plan(self.service, slug, "semantic")
        self.assertEqual((view["lines"], view["lines_after"], view["kept_audio"], view["new_audio"]), (4, 2, 1, 1))
        copy = resegment.make_copy(self.service, slug, "semantic", "Kitap anlam")
        after = self.service.segments(copy)
        self.assertEqual([item["state"] for item in after], ["done", "pending"])
        self.assertEqual(after[0]["audio_sha256"], before[0]["audio_sha256"])
        self.assertEqual(self.service.segments(slug), before)
        self.assertEqual((self.service.open(copy).settings.segmentation, self.service.open(slug).settings.segmentation), ("semantic", "classic"))
        self.assertEqual(len(segment_text(text)), 4)
        with self.assertRaisesRegex(StudioError, "aynı sonucu"):
            resegment.make_copy(self.service, copy, "semantic", "Üçüncü")

    def test_scopes_and_only_affected_lines(self) -> None:
        slug = self.service.create("Okunuş", "Hermes kapıyı açtı ve sessizce içeri girdi.\n\nHermes sustu ve uzun süre bekledi.\n\nBaşka bir satır daha burada duruyor.", None, engine_id="mock")
        reference = self.root / "ses.wav"
        with wave.open(str(reference), "wb") as handle:
            handle.setparams((1, 2, 16000, 0, "NONE", ""))
            handle.writeframes(b"\x10\x00" * 32000)
        voice = self.service.add_voice(slug, "Pilot", reference, {})
        self.service.start(slug)
        self.service.wait(slug, 60)
        first, second, third = (item["id"] for item in self.service.segments(slug))
        lab = PronunciationLab(self.service)
        entry = lab.entry("Hermes", "Hermez")
        plan = lab.preview(slug, [entry])
        self.assertEqual((plan["count"], plan["audio"]), (2, 2))
        with self.assertRaisesRegex(StudioError, "önizlemeden sonra"):
            lab.apply(slug, [entry], [], "yanlış")
        self.assertEqual(lab.apply(slug, [entry], [], plan["token"]), 2)
        self.assertEqual([item["state"] for item in self.service.segments(slug)], ["pending", "pending", "done"])
        own = lab.entry("Hermes", "Hermiz", voice=voice)
        lab.apply(slug, [own], [], lab.preview(slug, [own])["token"])
        self.service.assign_voice(slug, [second], voice)  # karaktere özgü okunuş sesle birlikte gelir
        spoken = {item["id"]: item["spoken_text"] for item in self.service.segments(slug)}
        self.assertTrue(spoken[first].startswith("Hermez") and spoken[second].startswith("Hermiz"), spoken)
        self.assertEqual(lab.view(slug)["conflicts"][0]["winner"], "Hermiz")
        entries = self.service.open(slug).settings.lexicon_entries()
        self.assertEqual(parse_lexicon(format_lexicon(entries)), entries)
        self.assertTrue(all(item["source_text"].startswith("Hermes") for item in self.service.segments(slug)[:2]))
        lab.share([entry])
        self.assertEqual(lab.view(slug)["shared"][0]["state"], "same")

    def test_candidates_are_spellings(self) -> None:
        self.assertEqual([item["spoken"] for item in candidates("NPC", "tr")], ["NPC", "ne pe ce", "en pi si"])
        self.assertEqual(candidates("Shadow", "tr")[1]["spoken"], "Şadov")
        self.assertEqual(syllables_tr("kalabalık"), ["ka", "la", "ba", "lık"])
        self.assertIn("yirmi bir", " ".join(item["spoken"] for item in candidates("21:40", "tr")))
        self.assertTrue(all(2 <= len(candidates(word, language)) <= 3 for word, language in (("Çağrı", "en"), ("Serena", "tr"), ("A4", "tr"))))


if __name__ == "__main__":
    unittest.main()
