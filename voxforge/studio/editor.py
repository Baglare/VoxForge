"""Timeline editor service (VF-029): view, edits, waveform, preview, background export, own media."""

from __future__ import annotations

import json
import shutil
import subprocess
import threading
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from voxforge.audio.effects import RATE, write_pcm16
from voxforge.audio.loudness import integrated_lufs, true_peak_dbtp
from voxforge.audio.mastering import MASTERS, chain_for
from voxforge.studio import mixdown, timeline
from voxforge.studio.game import DERIVED_DIRNAME, render_cached
from voxforge.studio.project import StudioProject, file_sha256
from voxforge.studio.service import EXPORTS_DIRNAME, StudioError, StudioService, slugify

MEDIA_DIRNAME = "media"
CACHE_DIRNAME = "cache"
MEDIA_EXTENSIONS = (".wav", ".mp3", ".flac", ".m4a", ".ogg", ".mp4", ".mkv", ".mov", ".webm")
MEDIA_PERMISSIONS = {"own": "Bana ait", "licensed": "Lisanslı", "public": "Kamu malı veya serbest lisans"}
MAX_MEDIA_HOURS = 4
MAX_PREVIEW_MS = 120_000
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Editor:
    def __init__(self, service: StudioService) -> None:
        self.service = service
        self._jobs: dict[str, mixdown.RenderJob] = {}
        self._lock = threading.Lock()

    def _call(self, function, *args, **kwargs) -> Any:
        try:
            return function(*args, **kwargs)
        except timeline.TimelineError as exc:
            raise StudioError(str(exc)) from exc
        except OSError as exc:
            raise StudioError(f"Dosya işlemi başarısız: {exc}") from exc

    def compile(self, slug: str, *, chapter_id: int | None = None, allow_missing: bool = False, plain: bool = False) -> dict[str, Any]:
        project = self.service.open(slug)
        self.service._validate_chapter(project, chapter_id)
        engine_id = project.settings.engine_id
        return self._call(
            timeline.compile_clips, project, lambda item, following: self.service._pause_after(engine_id, item, following),
            chapter_id=chapter_id, allow_missing=allow_missing, plain=plain, stretched=lambda item, tempo: self.stretch(slug, project, item, tempo),
        )

    def _mastered(self, slug: str, compiled: dict[str, Any], start: int = 0, end: int | None = None, *, on: bool = True) -> list[Any]:
        """Voice clips in the window with the chosen finishing chain; the same files serve preview and export."""
        project = self.service.open(slug)
        choice = timeline.edits(project).get(timeline.MASTER_KEY) if on else None
        if not choice:
            return compiled["clips"]
        chain, folder = chain_for(choice["master"], denoise=choice["denoise"]), self.service.project_dir(slug)
        result = []
        for clip in compiled["clips"]:
            if not clip.media and clip.start + clip.length > start and (end is None or clip.start < end):
                made = render_cached(project, folder, clip.path, clip.sha256, chain, clip.key)
                clip = replace(clip, path=Path(made["path"]), sha256=made["sha256"])
            result.append(clip)
        return result

    # ---- view and edits ------------------------------------------------------------------------
    def view(self, slug: str, chapter_id: int | None = None) -> dict[str, Any]:
        project = self.service.open(slug)
        compiled = self.compile(slug, chapter_id=chapter_id, allow_missing=True)
        state, voices = timeline.edits(project), project.voices()
        ms = 1000 / RATE
        used = sorted({clip.track for clip in compiled["clips"] if not clip.media} | {item["voice_id"] or timeline.NARRATOR_TRACK for item in project.segments(chapter_id=chapter_id)})
        blank = {"gain_db": 0.0, "pan": 0.0, "mute": False, "solo": False}
        return {
            "length_ms": round(compiled["length"] * ms), "missing": compiled["missing"], "outdated": compiled["outdated"], "warnings": compiled["warnings"],
            "chapters": [{**chapter, "start": round(chapter["start"] * ms)} for chapter in compiled["chapters"]],
            "tracks": [
                {"key": key, "name": voices[key]["name"] if key in voices else "Anlatıcı" if key == timeline.NARRATOR_TRACK else "Ortam sesi", **compiled["tracks"].get(key, blank)}
                for key in [*used, timeline.MEDIA_TRACK]
            ],
            "clips": [
                {
                    "key": clip.key, "track": clip.track, "segment_id": clip.segment_id, "chapter_id": clip.chapter_id, "text": clip.text, "start_ms": round(clip.start * ms),
                    "length_ms": round(clip.length * ms), "media": clip.media, "audio_sha256": clip.sha256, "gain_db": clip.gain_db, "edit": state.get(clip.key),
                }
                for clip in compiled["clips"]
            ],
            "media": [{key: item[key] for key in ("id", "name", "seconds", "permission")} for item in timeline.media_items(project)],
            "master": state.get(timeline.MASTER_KEY), "masters": [{"key": key, "label": item["label"], "note": item["note"]} for key, item in MASTERS.items()],
            "history": timeline.history(project), "formats": mixdown.codecs(),
        }

    def edit(self, slug: str, changes: dict[str, Any], label: str = "Düzenleme") -> None:
        self._call(timeline.edit, self.service.open(slug), changes, label)

    def undo(self, slug: str) -> dict[str, Any]:
        return self._call(timeline.step, self.service.open(slug), undo=True)

    def redo(self, slug: str) -> dict[str, Any]:
        return self._call(timeline.step, self.service.open(slug), undo=False)

    def snap(self, slug: str, segment_id: int, point_ms: int) -> int | None:
        return self._call(timeline.snap, self._audio(slug, segment_id)[0], point_ms)

    def peaks(self, slug: str, segment_id: int | None = None, media_id: int | None = None) -> dict[str, Any]:
        if media_id is not None:
            item = next((item for item in timeline.media_items(self.service.open(slug)) if item["id"] == media_id), None)
            if item is None:
                raise StudioError("Ortam sesi bulunamadı.")
            path, digest = Path(item["path"]), item["sha256"]
        else:
            path, digest = self._audio(slug, segment_id)
        return self._call(timeline.peaks, path, digest, self.service.project_dir(slug) / CACHE_DIRNAME / "peaks")

    def _audio(self, slug: str, segment_id: int | None) -> tuple[Path, str]:
        rows = self.service.open(slug).segments(segment_id) if segment_id is not None else []
        if not rows or rows[0]["state"] != "done":
            raise StudioError("Bu satırın sesi hazır değil.")
        return Path(rows[0]["audio_path"]), rows[0]["audio_sha256"]

    # ---- tempo ---------------------------------------------------------------------------------
    def stretch(self, slug: str, project: StudioProject, item: dict[str, Any], tempo: float) -> tuple[Path, str]:
        """Pitch-preserving copy of a take; limited to ±15 % and cached like other derived sound."""
        low, high = timeline.TEMPO_RANGE
        if not low <= tempo <= high:
            raise timeline.TimelineError("Tempo sınır dışında.")
        chain = f"tempo-1:{tempo:.3f}"
        with project.store.connect() as db:
            row = db.execute("SELECT path, sha256 FROM derivative WHERE source_sha256 = ? AND chain_hash = ?", (item["audio_sha256"], chain)).fetchone()
        if row and Path(row["path"]).is_file() and file_sha256(Path(row["path"])) == row["sha256"]:
            return Path(row["path"]), row["sha256"]
        target = self.service.project_dir(slug) / DERIVED_DIRNAME / f"{item['audio_sha256'][:16]}_tempo{round(tempo * 1000)}.wav"
        self._ffmpeg(["-i", item["audio_path"], "-af", f"atempo={tempo:.3f}", "-ar", str(RATE), "-c:a", "pcm_s16le"], target)
        digest = file_sha256(target)
        with project.store.transaction() as db:
            db.execute(
                "INSERT INTO derivative (source_sha256, chain_hash, path, sha256, report_json) VALUES (?, ?, ?, ?, ?)"
                " ON CONFLICT(source_sha256, chain_hash) DO UPDATE SET path = excluded.path, sha256 = excluded.sha256",
                (item["audio_sha256"], chain, str(target), digest, json.dumps({"tempo": tempo})),
            )
        return target, digest

    @staticmethod
    def _ffmpeg(arguments: list[str], target: Path) -> None:
        tool = shutil.which("ffmpeg")
        if tool is None:
            raise timeline.TimelineError("Bu işlem için FFmpeg gerekli.")
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".{uuid.uuid4().hex}{target.suffix}")
        try:
            result = subprocess.run(
                [tool, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe", *arguments, str(temporary)], capture_output=True, check=False, creationflags=_NO_WINDOW,
            )
            if result.returncode or not temporary.is_file():
                raise timeline.TimelineError(f"FFmpeg dosyayı işleyemedi: {result.stderr.decode('utf-8', 'replace').strip()[:300]}")
            temporary.replace(target)
        finally:
            temporary.unlink(missing_ok=True)

    # ---- the user's own media ------------------------------------------------------------------
    def add_media(self, slug: str, source: Path, permission: str) -> dict[str, Any]:
        """Copy the sound of a local file (audio or video) into the project; the file is only read."""
        source = Path(source)
        if permission not in MEDIA_PERMISSIONS:
            raise StudioError("Bu sesi kullanma hakkınızı seçin.")
        if source.suffix.lower() not in MEDIA_EXTENSIONS or not source.is_file():
            raise StudioError(f"Desteklenen dosyalar: {', '.join(MEDIA_EXTENSIONS)}")
        seconds = self.probe_seconds(source)
        if seconds > MAX_MEDIA_HOURS * 3600:
            raise StudioError(f"Ortam sesi en fazla {MAX_MEDIA_HOURS} saat olabilir.")
        project, folder = self.service.open(slug), self.service.project_dir(slug) / MEDIA_DIRNAME
        folder.mkdir(exist_ok=True)
        if shutil.disk_usage(folder).free < seconds * RATE * 4 + 256 * 1024**2:
            raise StudioError("Ses kopyası için diskte yeterli yer yok.")
        target = folder / f"{slugify(source.stem)[:40]}_{uuid.uuid4().hex[:8]}.wav"
        self._call(self._ffmpeg, ["-i", str(source.resolve()), "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(RATE), "-c:a", "pcm_s16le"], target)
        try:
            media_id = self._call(timeline.register_media, project, target, source.name[:120], permission, str(source.resolve()))
        except StudioError:
            target.unlink(missing_ok=True)
            raise
        return {"id": media_id, "name": source.name, "seconds": round(seconds, 3)}

    @staticmethod
    def probe_seconds(source: Path) -> float:
        tool = shutil.which("ffprobe")
        if tool is None:
            raise StudioError("Medya okumak için FFmpeg ve ffprobe gerekli.")
        result = subprocess.run(
            [tool, "-v", "error", "-protocol_whitelist", "file", "-select_streams", "a:0", "-show_entries", "format=duration:stream=codec_type", "-of", "json", str(source.resolve())],
            capture_output=True, check=False, creationflags=_NO_WINDOW,
        )
        try:
            info = json.loads(result.stdout or b"{}")
            if not info.get("streams"):
                raise StudioError("Dosyada ses kanalı yok.")
            return float(info["format"]["duration"])
        except (ValueError, KeyError) as exc:
            raise StudioError("Medya dosyası okunamadı.") from exc

    # ---- sound ---------------------------------------------------------------------------------
    def preview(self, slug: str, start_ms: int, end_ms: int, *, chapter_id: int | None = None, variant: str = "proposed") -> dict[str, Any]:
        """The exact samples the export will have in this window. For A/B: ``current`` leaves mastering out, ``raw`` every edit."""
        if not 0 <= start_ms < end_ms or end_ms - start_ms > MAX_PREVIEW_MS:
            raise StudioError("Önizleme en fazla 2 dakikalık bir aralık olabilir.")
        if variant not in ("proposed", "current", "raw"):
            raise StudioError("Bilinmeyen karşılaştırma.")
        compiled = self.compile(slug, chapter_id=chapter_id, allow_missing=True, plain=variant == "raw")
        start, end = timeline.frames(start_ms), min(timeline.frames(end_ms), compiled["length"])
        report: dict[str, Any] = {}
        blocks = list(mixdown.mix(self._mastered(slug, compiled, start, end, on=variant == "proposed"), compiled["length"], start=start, end=end, report=report))
        if not blocks:
            raise StudioError("Bu aralıkta ses yok.")
        audio = np.concatenate(blocks)
        folder = self.service.project_dir(slug) / CACHE_DIRNAME / "preview"
        for old in sorted(folder.glob("preview_*.wav"), key=lambda path: path.stat().st_mtime)[:-4]:
            old.unlink(missing_ok=True)
        target = folder / f"preview_{uuid.uuid4().hex[:12]}.wav"
        write_pcm16(target, audio, channels=2)
        mono = audio.mean(axis=1)
        return {
            "path": str(target), "missing": compiled["missing"], "limited": report["limited"], "over_samples": report["over_samples"],
            "lufs": integrated_lufs(mono, RATE), "true_peak_dbtp": true_peak_dbtp(mono),
        }

    def render(
        self, slug: str, *, chapter_id: int | None = None, audio_format: str = "wav", channels: int = 2,
        cancel: threading.Event | None = None, progress: Any = None,
    ) -> dict[str, Any]:
        project = self.service.open(slug)
        compiled = self.compile(slug, chapter_id=chapter_id)
        compiled = {**compiled, "clips": self._mastered(slug, compiled)}
        title = project.name if chapter_id is None else dict(project.chapters())[chapter_id]
        return self._call(
            mixdown.export, compiled, self.service.project_dir(slug) / EXPORTS_DIRNAME, "kitap" if chapter_id is None else f"bolum_{chapter_id:03d}",
            title=title, audio_format=audio_format, channels=channels, cancel=cancel, progress=progress,
        )

    def start_export(self, slug: str, *, chapter_id: int | None = None, audio_format: str = "wav", channels: int = 2, each_chapter: bool = False) -> dict[str, Any]:
        """One export at a time. ``each_chapter`` writes a file per chapter and reuses unchanged ones."""
        project = self.service.open(slug)
        wanted = [key for key, _ in project.chapters()] if each_chapter else [chapter_id]
        if each_chapter:
            filled = {item["chapter_id"] for item in project.segments()}
            wanted = [key for key in wanted if key in filled]

        def work(cancel: threading.Event, progress: Any) -> list[dict[str, Any]]:
            results = []
            for index, key in enumerate(wanted):
                results.append(self.render(
                    slug, chapter_id=key, audio_format=audio_format, channels=channels, cancel=cancel, progress=lambda value: progress((index + value) / len(wanted)),
                ))
            return results

        with self._lock:
            if any(job.state == "running" for job in self._jobs.values()):
                raise StudioError("Bir dışa aktarım sürüyor. Bitmesini bekleyin veya iptal edin.")
            job = mixdown.RenderJob(work)
            self._jobs = {**dict(list(self._jobs.items())[-20:]), job.id: job}
        return job.view()

    def job(self, job_id: str) -> mixdown.RenderJob:
        if job_id not in self._jobs:
            raise StudioError("Dışa aktarım bulunamadı.")
        return self._jobs[job_id]

    def close(self) -> None:
        for job in self._jobs.values():
            job.cancel()
        for job in self._jobs.values():
            job.wait(30)
