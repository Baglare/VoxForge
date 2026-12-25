"""VF-029 (E01-E04): edit list, preview = export, book formats, dubbing slots, media and backup."""

from __future__ import annotations

import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import wave
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_studio_takes import FakeSynthesisManager  # noqa: E402

from voxforge.audio.effects import RATE, read_mono, write_pcm16  # noqa: E402
from voxforge.audio.subtitles import read_subtitles  # noqa: E402
from voxforge.playground.adapter import worker_engine_spec  # noqa: E402
from voxforge.studio import book, mixdown  # noqa: E402
from voxforge.studio.dubbing import Dubbing, cues_from_words  # noqa: E402
from voxforge.studio.editor import Editor  # noqa: E402
from voxforge.studio.project import file_sha256  # noqa: E402
from voxforge.studio.service import StudioError, StudioService  # noqa: E402
from voxforge.studio.store import DB_FILENAME, MIGRATIONS  # noqa: E402

HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
RATE_IN = 24000


def marker(path: Path, seed: int) -> None:
    """0.4 s tone, 0.2 s silence, 0.4 s tone; every call has its own pitch."""
    t = np.arange(int(0.4 * RATE_IN)) / RATE_IN
    tone = 0.5 * np.sin(2 * np.pi * (200 + 40 * seed) * t)
    write_pcm16(path, np.concatenate([tone, np.zeros(int(0.2 * RATE_IN)), tone]), RATE_IN)


class MarkerManager(FakeSynthesisManager):
    def synthesize(self, engine, request, device):
        self.calls.append(request)
        marker(Path(request["out"]), len(self.calls))
        model_id = worker_engine_spec(engine, self.env)["model_id"]
        model, _, revision = model_id.partition("@")
        return {"worker": {"model": model_id, "source": {"model": model, "revision": revision}, "device": device}, "seed": request["seed"], "applied_settings": {}}


class EditorTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.manager = MarkerManager()
        self.service = StudioService(self.root / "projects", manager=self.manager)
        self.editor = Editor(self.service)
        self.reference = self.root / "ref.wav"
        marker(self.reference, 0)

    def ready(self, text: str) -> tuple[str, list[dict]]:
        document = self.root / "kitap.txt"
        document.write_text(text, encoding="utf-8")
        slug = self.service.create("Kitap", "", self.reference, document=document)
        self.service.start(slug)
        self.service.wait(slug, 20)
        return slug, self.service.segments(slug)

    def test_e01_edits_keep_takes_and_preview_equals_export(self) -> None:
        slug, items = self.ready("Bölüm 1\n\nBir cümle. İki cümle.")
        hashes = {item["audio_path"]: file_sha256(Path(item["audio_path"])) for item in items}
        first, second = items[0]["id"], items[1]["id"]
        digest = items[0]["audio_sha256"]
        before = self.editor.view(slug)["length_ms"]
        with self.assertRaises(StudioError):  # konuşmanın ortasından kesilmez
            self.editor.edit(slug, {f"clip:{first}": {"cuts": [[200, 500]], "audio_sha256": digest}})
        self.assertIsNone(self.editor.snap(slug, first, 100))
        self.assertTrue(400 <= self.editor.snap(slug, first, 350) <= 600)
        self.editor.edit(slug, {f"clip:{first}": {"cuts": [[450, 550]], "audio_sha256": digest, "fade_in_ms": 50, "pan": -0.5}}, "Kesim")
        self.assertEqual(self.editor.view(slug)["length_ms"], before - 100)
        self.editor.edit(slug, {f"mix:{second}": {"gain_db": 12.0, "pause_s": 0.5}, "track:narrator": {"gain_db": -3.0}}, "Seviye")
        result = self.editor.render(slug)
        with wave.open(result["path"], "rb") as handle:
            full = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").reshape(-1, 2)
        self.assertEqual(result["limited"][0]["segment_id"], second)
        self.assertLess(result["limited"][0]["applied_db"], 9.0)
        self.assertLess(np.abs(full[: RATE // 3, 1]).max(), np.abs(full[: RATE // 3, 0]).max())
        preview = self.editor.preview(slug, 300, 1500)
        with wave.open(preview["path"], "rb") as handle:
            part = np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").reshape(-1, 2)
        self.assertTrue(np.array_equal(part, full[300 * 48 : 1500 * 48]))
        path, _ = self.service.export_audio_with_report(slug)  # eski ekran da aynı düzenlemeyi kullanır
        self.assertEqual(str(path), result["path"])

        self.assertEqual(self.editor.undo(slug)["label"], "Seviye")
        self.assertEqual(self.service.segments(slug)[1]["gain_db"], 0.0)
        self.editor.undo(slug)
        self.assertEqual(self.editor.view(slug)["length_ms"], before)
        self.editor.redo(slug)
        self.service.change_mix(slug, first, (2.0, None))
        self.assertEqual(self.editor.view(slug)["history"], {"undo": "Kesim", "redo": "Seviye"})
        self.assertEqual({path: file_sha256(Path(path)) for path in hashes}, hashes)
        peaks = self.editor.peaks(slug, first)
        self.assertEqual((peaks["duration_ms"], len(peaks["low"])), (1000, 100))
        for bad in ({"clip:999": {"pan": 0}}, {f"clip:{first}": {"pan": 3}}, {f"clip:{first}": {"file": "x"}}, {"track:yok": {}}, {"media:x": {"media_id": 9}}):
            with self.assertRaises(StudioError):
                self.editor.edit(slug, bad)

    def test_mastering_is_one_undoable_edit_with_the_same_preview_and_export(self) -> None:
        def pcm(path: str) -> np.ndarray:
            with wave.open(path, "rb") as handle:
                return np.frombuffer(handle.readframes(handle.getnframes()), dtype="<i2").reshape(-1, 2)

        slug, items = self.ready("Bir cümle. İki cümle.")
        hashes = {item["audio_path"]: file_sha256(Path(item["audio_path"])) for item in items}
        length, clean = self.editor.view(slug)["length_ms"], pcm(self.editor.render(slug)["path"])
        self.editor.edit(slug, {"master:all": {"master": "radio", "denoise": False}}, "Ses sonu işlemi")
        view = self.editor.view(slug)
        self.assertEqual((view["length_ms"], view["master"]["master"]), (length, "radio"))
        full = pcm(self.editor.render(slug)["path"])
        self.assertEqual(full.shape, clean.shape)
        self.assertFalse(np.array_equal(full, clean))
        window = slice(300 * 48, 1500 * 48)
        self.assertTrue(np.array_equal(pcm(self.editor.preview(slug, 300, 1500)["path"]), full[window]))
        self.assertTrue(np.array_equal(pcm(self.editor.preview(slug, 300, 1500, variant="current")["path"]), clean[window]))
        with self.assertRaises(StudioError):
            self.editor.edit(slug, {"master:all": {"master": "sinema", "denoise": False}})
        self.editor.undo(slug)
        self.assertTrue(np.array_equal(pcm(self.editor.render(slug)["path"]), clean))
        self.assertEqual({path: file_sha256(Path(path)) for path in hashes}, hashes)

    @unittest.skipUnless(HAS_FFMPEG, "WAITING_RUNTIME: FFmpeg/ffprobe yok")
    def test_e02_book_formats_cancel_and_reuse(self) -> None:
        slug, items = self.ready("Bölüm 1: Liman\n\nBir cümle.\n\nBölüm 2: Gece\n\nİki cümle. Üç cümle.")
        for audio_format in ("m4b", "flac", "mp3"):
            result = self.editor.render(slug, audio_format=audio_format)
            info = mixdown._probe(Path(result["path"]))
            self.assertAlmostEqual(float(info["format"]["duration"]), result["duration_s"], delta=0.25)
            if audio_format == "m4b":
                self.assertEqual([c["tags"]["title"] for c in info["chapters"]], ["Bölüm 1: Liman", "Bölüm 2: Gece"])
                self.assertEqual(info["format"]["tags"]["title"], "Kitap")
                self.assertEqual(info["streams"][0]["codec_name"], "aac")
        cues, _ = read_subtitles(Path(result["path"]).with_suffix(".srt").read_bytes())
        self.assertEqual([cue["text"] for cue in cues], [item["source_text"] for item in items])
        self.assertAlmostEqual(cues[-1]["end_ms"] / 1000, result["duration_s"], delta=0.01)

        self.assertTrue(self.editor.render(slug, audio_format="mp3")["reused"])
        job = self.editor.start_export(slug, audio_format="flac", each_chapter=True)
        self.editor.job(job["id"]).wait(60)
        view = self.editor.job(job["id"]).view()
        self.assertEqual((view["state"], len(view["result"])), ("done", 2))
        self.editor.edit(slug, {f"mix:{items[-1]['id']}": {"gain_db": -3.0}})
        redo = self.editor.job(self.editor.start_export(slug, audio_format="flac", each_chapter=True)["id"])
        redo.wait(60)
        self.assertEqual([item["reused"] for item in redo.result], [True, False])  # yalnız değişen bölüm yeniden yazıldı

        folder = self.service.project_dir(slug) / "exports"
        names = {path.name for path in folder.iterdir()}
        compiled = self.editor.compile(slug)
        cancel = threading.Event()
        with patch.object(mixdown, "BLOCK", RATE // 2), self.assertRaises(mixdown.Cancelled):
            mixdown.export(compiled, folder, "iptal", title="x", audio_format="m4b", cancel=cancel, progress=lambda _: cancel.set())
        self.assertEqual({path.name for path in folder.iterdir()}, names)
        self.assertEqual(self.editor.render(slug, audio_format="m4b")["format"], "m4b")

    @unittest.skipUnless(HAS_FFMPEG, "WAITING_RUNTIME: FFmpeg/ffprobe yok")
    def test_e03_dubbing_slots_media_and_backup(self) -> None:
        srt = "1\n00:00:00,000 --> 00:00:01,100\nHello there.\n\n2\n00:00:01,000 --> 00:00:01,900\nWho is it?\n\n3\n00:00:04,000 --> 00:00:06,500\n<i>Open the door.</i>\n\n4\n00:00:09,000 --> 00:00:08,000\nBroken\n"
        dub = Dubbing(self.editor)
        cues, warnings = dub.read_cues(srt.encode())
        self.assertEqual((len(cues), len(warnings), cues[2]["text"]), (3, 1, "Open the door."))
        slug = dub.create("Sahne", cues, original_language="en", engine_id="voxcpm2")
        ids = [slot["segment_id"] for slot in dub.slots(slug)]
        self.assertIn("çakışıyor", " ".join(dub.slots(slug)[0]["problems"]))
        with self.assertRaises(StudioError):
            dub.generate(slug)
        translated = srt.replace("Hello there.", "Merhaba.").replace("Who is it?", "Kim o?").replace("00:00:04,000", "00:00:05,000")
        report = dub.import_translation(slug, translated.encode())
        self.assertEqual((report["changed"], report["unmatched_ms"], report["untranslated"]), (2, [5000], 1))
        dub.translate(slug, {ids[2]: "Kapıyı aç."})
        voice = self.service.add_voice(slug, "Ses", self.reference)
        self.service.assign_voice(slug, ids, voice)
        dub.generate(slug)
        self.service.wait(slug, 20)
        slots = dub.slots(slug)
        self.assertEqual([slot["original_text"] for slot in slots], ["Hello there.", "Who is it?", "Open the door."])
        self.assertIn("boş kalıyor", " ".join(slots[2]["problems"]))
        self.editor.edit(slug, {f"slot:{ids[1]}": {"start_ms": 1100, "end_ms": 2000}, f"slot:{ids[2]}": {"start_ms": 4000, "end_ms": 4500}})
        fit = dub.fit(slug, ids)
        self.assertEqual((fit["fitted"], fit["impossible"]), (0, [ids[2]]))  # ağır hız değişimi yapılmaz
        self.editor.edit(slug, {f"slot:{ids[2]}": {"start_ms": 4000, "end_ms": 4900}})
        self.assertEqual(dub.fit(slug, ids)["fitted"], 1)
        slot = dub.slots(slug)[2]
        self.assertTrue(slot["fits"] and 1.0 < slot["tempo"] <= 1.15, slot)

        video = self.root / "film.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=6", "-f", "lavfi", "-i", "sine=f=330:d=6", "-shortest", "-c:a", "aac", str(video)], check=True)
        original = file_sha256(video)
        with self.assertRaises(StudioError):
            self.editor.add_media(slug, video, "")
        media = self.editor.add_media(slug, video, "own")
        self.editor.edit(slug, {"media:zemin": {"media_id": media["id"], "gain_db": -12.0, "fade_out_ms": 500}})
        view = self.editor.view(slug)
        self.assertGreaterEqual(view["length_ms"], 5900)
        self.assertEqual([clip["start_ms"] for clip in view["clips"] if not clip["media"]], [0, 1100, 4000])
        solo = self.editor.preview(slug, 2200, 3500)
        self.assertGreater(np.abs(read_mono(Path(solo["path"]))[0]).max(), 0.005)
        self.editor.edit(slug, {f"track:{voice}": {"solo": True}})
        self.assertEqual(np.abs(read_mono(Path(self.editor.preview(slug, 2200, 3500)["path"]))[0]).max(), 0)
        self.assertEqual(file_sha256(video), original)

        restored = self.service.restore(self.service.backup(slug), "Sahne kopya")
        self.assertEqual(self.editor.view(restored)["length_ms"], self.editor.view(slug)["length_ms"])
        self.assertEqual(self.editor.render(restored)["sha256"], self.editor.render(slug)["sha256"])

    def test_e04_old_project_migrates_and_pdf_is_honest(self) -> None:
        slug, items = self.ready("Bölüm 1\n\nBir cümle. İki cümle.")
        self.service.change_mix(slug, items[0]["id"], (-2.0, 0.4))
        folder = self.service.project_dir(slug)
        with closing(sqlite3.connect(folder / DB_FILENAME)) as db, db:  # v8 projeye geri çevrilmiş kopya
            newer = "".join(sql for version, sql in MIGRATIONS.items() if version > 8)
            for table in re.findall(r"CREATE TABLE (\w+)", newer):
                db.execute(f"DROP TABLE {table}")
            for table, column in re.findall(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", newer):
                db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
            db.execute("PRAGMA user_version = 8")
        reopened = StudioService(self.root / "projects", manager=self.manager)
        after = reopened.segments(slug)
        keys = ("id", "cache_key", "audio_path", "audio_sha256", "gain_db", "pause_s", "state")
        self.assertEqual([[x[k] for k in keys] for x in after], [[x[k] for k in keys] for x in StudioService(self.root / "projects", manager=self.manager).segments(slug)])
        self.assertEqual([x["cache_key"] for x in after], [x["cache_key"] for x in items])
        self.assertEqual((after[0]["gain_db"], after[0]["state"]), (-2.0, "done"))
        self.assertTrue((folder / f"{DB_FILENAME}.bak-v8").is_file())

        empty = self.root / "tarama.pdf"
        empty.write_bytes(pdf([""]))
        if book.pdf_tool() is None:
            with self.assertRaisesRegex(ValueError, "pdftotext"):
                book.read_book(empty)
            return
        with self.assertRaisesRegex(ValueError, "metin katmanı yok"):
            book.read_book(empty)
        document = self.root / "kitap.pdf"
        document.write_bytes(pdf(["The storm set-", "tled at dawn."], ["7"], []))
        result = book.read_book(document)
        self.assertEqual(result.chapters[0].text, "The storm settled at dawn.")
        self.assertEqual((len(result.warnings), result.original), (3, document.read_bytes()))

    def test_words_become_cues(self) -> None:
        words = [{"word": w, "start": s, "end": s + 0.3} for w, s in (("Hello", 0.0), ("there.", 0.35), ("Who", 0.8), ("is", 1.2), ("it", 3.0))]
        self.assertEqual([cue["text"] for cue in cues_from_words(words)], ["Hello there.", "Who is", "it"])


def pdf(*pages: list[str]) -> bytes:
    """Minimal text PDF; an empty page has no text layer."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", "", "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        body = "BT /F1 12 Tf 14 TL 72 700 Td " + " ".join(f"({line}) Tj T*" for line in lines) + " ET" if any(lines) else ""
        objects.append(f"<< /Length {len(body)} >>\nstream\n{body}\nendstream")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects)} 0 R /Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objects)} 0 R")
    objects[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for number, content in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{content}\nendobj\n".encode("latin-1")
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    return out + f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF".encode()


if __name__ == "__main__":
    unittest.main()
