"""VF-025: language-aware checks, pause boundary evidence, scopes, migration and offline guard.

Audio is synthetic tones (TEST markers, not speech); ASR words come from fixtures.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tests"))

from test_quality_director import words, write_wav  # noqa: E402
from test_studio_takes import FakeSynthesisManager  # noqa: E402

from voxforge.playground.workers import WorkerError, worker_env  # noqa: E402
from voxforge.quality.asr import AsrClient  # noqa: E402
from voxforge.quality.checks import evaluate, summarize  # noqa: E402
from voxforge.quality.director import QualityDirector  # noqa: E402
from voxforge.quality.identity import IdentityBaseline  # noqa: E402
from voxforge.quality.repair import render_smoothed, repair_plan  # noqa: E402
from voxforge.studio.service import StudioError, StudioService, parse_lexicon  # noqa: E402
from voxforge.studio.store import DB_FILENAME, MIGRATIONS, SCHEMA_VERSION  # noqa: E402
from voxforge.text import normalize_text  # noqa: E402

TEXT = "Kaptan karşılaştı. Gemi döndü."


def codes(report: dict) -> dict[str, dict]:
    return {finding["code"]: finding for finding in report["findings"]}


def timed(*items: tuple[str, float, float]) -> list[dict]:
    return [{"word": word, "start": start, "end": end, "prob": 0.95} for word, start, end in items]


class PauseTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def test_gap_inside_a_word_is_found_at_cer_zero(self) -> None:
        for gap in (0.42, 0.55):
            with self.subTest(gap=gap):
                wav = write_wav(self.root / f"split{gap}.wav", [(0.1, False), (0.9, True), (gap, False), (0.4, True), (0.4, False), (0.8, True), (0.2, False)])
                end = 1.0 + gap + 0.4
                heard = timed(("Kaptan", 0.1, 0.6), ("karşılaştı.", 0.6, end), ("Gemi", end + 0.4, end + 0.8), ("döndü.", end + 0.8, end + 1.2))
                report = evaluate(TEXT, wav, heard, TEXT)
                self.assertEqual(report["metrics"]["cer"], 0.0)
                finding = codes(report)["mid_word_pause"]
                self.assertEqual((finding["severity"], finding["confidence"], finding["sentence"]), ("major", "high", 0))
                self.assertEqual(finding["evidence"]["word"], "karşılaştı")
                self.assertAlmostEqual(finding["evidence"]["seconds"], gap, delta=0.03)
                self.assertEqual(report["verdict"], "problem")
                self.assertEqual([p["boundary"] for p in report["pauses"]], ["mid_word", "sentence"])
                self.assertEqual(len(repair_plan(report)["regenerate"]), 1)

    def test_word_written_in_two_pieces_is_the_same_evidence(self) -> None:
        wav = write_wav(self.root / "pieces.wav", [(0.1, False), (0.9, True), (0.42, False), (0.4, True), (0.4, False), (0.8, True), (0.2, False)])
        heard = timed(("Kaptan", 0.1, 0.6), ("karşı", 0.6, 1.0), ("laştı.", 1.42, 1.82), ("Gemi", 2.22, 2.62), ("döndü.", 2.62, 3.0))
        report = evaluate(TEXT, wav, heard, "Kaptan karşı laştı. Gemi döndü.")
        self.assertEqual(codes(report)["mid_word_pause"]["evidence"]["signs"], ["asr_split_word"])

    def test_same_gap_between_sentences_is_safe(self) -> None:
        wav = write_wav(self.root / "safe.wav", [(0.1, False), (1.3, True), (0.55, False), (0.8, True), (0.2, False)])
        heard = timed(("Kaptan", 0.1, 0.6), ("karşılaştı.", 0.6, 1.5), ("Gemi", 1.9, 2.35), ("döndü.", 2.35, 2.75))
        report = evaluate(TEXT, wav, heard, TEXT, join={"spans": [[1.4, 1.95]], "boundaries": ["sentence"]})
        self.assertEqual(report["verdict"], "ok", report["findings"])
        self.assertEqual((report["pauses"][0]["boundary"], report["pauses"][0]["planned"]), ("sentence", "sentence"))
        # Güvenli yumuşatma yalnız türev yazar; ham dosya ve konuşma örnekleri değişmez.
        before = wav.read_bytes()
        result = render_smoothed(wav, self.root / "derived.wav", report, max_pause=0.3)
        self.assertEqual(wav.read_bytes(), before)
        self.assertAlmostEqual(result["removed_seconds"], 0.25, delta=0.03)
        with self.assertRaises(ValueError):
            render_smoothed(wav, wav, report)

    def test_unknown_position_is_never_a_pass(self) -> None:
        wav = write_wav(self.root / "unknown.wav", [(0.1, False), (0.9, True), (0.42, False), (0.9, True), (0.2, False)])
        report = evaluate("Kaptan gemiyi durdurdu", wav)
        self.assertEqual((report["scope"], report["asr_checked"]), ("audio_only", False))
        self.assertEqual(report["verdict"], "suspect")
        self.assertIn("unexpected_pause", codes(report))
        self.assertFalse(repair_plan(report)["smooth"])
        clean = write_wav(self.root / "clean.wav", [(0.1, False), (1.8, True), (0.2, False)])
        report = evaluate("Kaptan gemiyi durdurdu", clean)
        self.assertEqual(report["verdict"], "audio_only")
        self.assertIn("ASR yok", summarize(report))


class LanguageTests(unittest.TestCase):
    def test_normalisers_do_not_mix(self) -> None:
        text = "Meet Ela at 14:30, pay $20 and keep 3.5% of 1,250."
        self.assertEqual(
            normalize_text(text, language="en").spoken,
            "Meet Ela at fourteen thirty, pay twenty dollars and keep three point five percent of one thousand two hundred fifty.",
        )
        self.assertEqual(normalize_text("Saat 14:30, %25 ve 3,5 kg.").spoken, "Saat on dört otuz, yüzde yirmi beş ve üç virgül beş kg.")
        entries = parse_lexicon("Nyx = niks\n[en] Nyx = nicks\n[tr] Ada = a da")
        self.assertEqual(normalize_text("Nyx ve Ada", entries, "tr").spoken, "niks ve a da")
        self.assertEqual(normalize_text("Nyx and Ada", entries, "en").spoken, "nicks and Ada")
        with self.assertRaises(StudioError):
            parse_lexicon("[xx] Nyx = niks")

    def test_language_reaches_the_recogniser_and_the_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = write_wav(Path(tmp) / "en.wav", [(0.1, False), (2.4, True), (0.2, False)])
            heard = "I will pay twenty dollars in Istanbul"
            calls = []

            def call(engine, cmd, payload, device):
                calls.append(payload["language"])
                automatic = payload["language"] == "auto"
                return {"text": heard, "words": words(heard), "worker": {"model": "TEST"},
                        "detected_language": "en" if automatic else None, "language_probability": 0.97 if automatic else None}

            client = AsrClient(Path(tmp), manager=SimpleNamespace(python_for=lambda _: Path(sys.executable), call=call))
            director = QualityDirector(client)
            for language, used in (("en", "en"), ("auto", "en"), ("tr", "tr")):
                report = director.check(wav, "I will pay $20 in Istanbul.", language=language)
                self.assertEqual(report["language"]["used"], used)
                self.assertEqual(report["metrics"]["cer"] == 0, used == "en", language)
            self.assertEqual(calls, ["en", "auto", "tr"])
            self.assertEqual(director.check(wav, "x", language="auto")["language"]["detected"], "en")

    def test_worker_defaults_to_turkish_and_detects_only_on_auto(self) -> None:
        spec = importlib.util.spec_from_file_location("asr_worker", REPO_ROOT / "scripts" / "quality" / "asr_worker.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        seen = []

        def transcribe(_wav, language, **_):
            seen.append(language)
            return [], SimpleNamespace(duration=1.0, language=language or "en", language_probability=0.9)

        recogniser = module.Recogniser.__new__(module.Recogniser)
        recogniser.model, recogniser.beam_size = SimpleNamespace(transcribe=transcribe), 1
        self.assertIsNone(recogniser.transcribe("x")["detected_language"])
        self.assertEqual(recogniser.transcribe("x", "auto")["detected_language"], "en")
        self.assertEqual(seen, ["tr", None])

    def test_asr_failure_and_uncalibrated_identity_are_stated(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            wav = write_wav(Path(tmp) / "a.wav", [(0.1, False), (2.4, True), (0.2, False)])
            text = "Kaptan gemiyi limana doğru döndürdü"

            class Broken:
                def transcribe(self, *_args, **_kwargs):
                    raise WorkerError("CUDA out of memory / zaman aşımı")

            report = QualityDirector(Broken()).check(wav, text)
            self.assertEqual((report["verdict"], report["scope"]), ("audio_only", "audio_only"))
            self.assertIn("out of memory", report["asr"]["error"])

            class Similar:
                def transcribe(self, *_args, **_kwargs):
                    return {"text": text, "words": words(text), "similarity": 0.55}

            director = QualityDirector(Similar())
            self.assertEqual(director.check(wav, text)["identity"]["status"], "not_calibrated")
            low = director.check(wav, text, identity=IdentityBaseline("tr", (0.8, 0.82, 0.81)))
            self.assertIn("identity_drift", codes(low))
            other = director.check(wav, text, identity=IdentityBaseline("en", (0.8, 0.82, 0.81)))
            self.assertEqual(other["identity"]["status"], "not_calibrated")


class StudioLanguageTests(unittest.TestCase):
    def test_line_language_changes_only_that_line_and_old_keys_survive(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reference = write_wav(root / "reference.wav", [(0.5, True)])
            manager = FakeSynthesisManager()
            manager.resume.set()
            service = StudioService(root / "projects", manager=manager)
            slug = service.create("Diller", "Saat 14:30 oldu. It costs 20 coins.", reference)
            project = service.open(slug)
            first, second = service.segments(slug)
            settings = project.settings
            legacy = {  # VF-024'teki anahtar yükü: eski ses önbelleği geçerli kalmalı
                "spoken_text": first["spoken_text"], "engine_id": settings.engine_id, "model_id": settings.model_id,
                "reference_sha256": project.reference_hash(), "preset": settings.preset, "language": "tr",
                "max_chars": settings.max_chars, "normalizer_version": "tr-1", "adapter_version": "1",
            }
            canonical = json.dumps(legacy, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            self.assertEqual(first["cache_key"], hashlib.sha256(canonical.encode()).hexdigest())

            self.assertEqual(service.set_language(slug, [second["id"]], "en"), 1)
            same, english = service.segments(slug)
            self.assertEqual(same["cache_key"], first["cache_key"])
            self.assertNotEqual(english["cache_key"], second["cache_key"])
            self.assertEqual((english["source_text"], english["spoken_text"]), ("It costs 20 coins.", "It costs twenty coins."))
            service.start(slug)
            service.wait(slug, 5)
            self.assertEqual([request.get("language") for _, request, _ in manager.calls], [None, "en"])
            service.set_language(slug, [english["id"]], None)
            self.assertEqual(service.segments(slug)[1]["cache_key"], second["cache_key"])
            with self.assertRaises(StudioError):
                service.set_language(slug, [english["id"]], "de")

    def test_v7_project_migrates_with_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "projects" / "eski"
            folder.mkdir(parents=True)
            settings = json.dumps({"engine_id": "voxcpm2", "model_id": "m", "lexicon": [{"word": "a", "spoken": "b", "case_sensitive": False}]})
            with closing(sqlite3.connect(folder / DB_FILENAME)) as db:
                db.executescript("".join(MIGRATIONS[v] for v in range(1, 8)) + "PRAGMA user_version = 7;")
                db.execute("INSERT INTO project (id, name, created_at, settings_json) VALUES (1, 'Eski', '', ?)", (settings,))
                db.execute("INSERT INTO chapter (id, title, source_text) VALUES (1, 'Eski', '')")
                db.execute("INSERT INTO segment (id, ord, source_text, spoken_text, updated_at) VALUES (7, 0, 'Bir.', 'Bir.', '')")
                db.commit()
            service = StudioService(Path(tmp) / "projects", manager=FakeSynthesisManager())
            segment, = service.segments("eski")
            self.assertEqual((segment["id"], segment["language"], segment["language_override"]), (7, "tr", None))
            self.assertEqual(service.open("eski").store.schema_version(), SCHEMA_VERSION)
            with closing(sqlite3.connect(folder / f"{DB_FILENAME}.bak-v7")) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 7)


class OfflineTests(unittest.TestCase):
    def test_workers_get_offline_flags_and_the_guard_blocks_only_remote_hosts(self) -> None:
        env = worker_env({})
        self.assertEqual((env["HF_HUB_OFFLINE"], env["TRANSFORMERS_OFFLINE"]), ("1", "1"))
        with closing(socket.create_server(("127.0.0.1", 0))) as server:
            code = (
                "import socket, sys, urllib.request\n"
                "from voxforge.offline import OfflineError, install_network_guard\n"
                "install_network_guard()\n"
                f"socket.create_connection(('127.0.0.1', {server.getsockname()[1]})).close()\n"
                "for target in ('https://huggingface.co/x', 'http://93.184.216.34/'):\n"
                "    try:\n        urllib.request.urlopen(target, timeout=2)\n"
                "    except Exception as exc:\n        assert 'engellendi' in str(exc), exc\n"
                "    else:\n        sys.exit(3)\n"
            )
            result = subprocess.run([sys.executable, "-c", code], cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
