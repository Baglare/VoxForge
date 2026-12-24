"""Streaming mix and export of a compiled timeline (VF-029).

``mix`` renders any window block by block; a preview window is therefore sample-identical to
the same stretch of the final file. Memory holds only the clips that sound in the current
block. Output is written next to the target and renamed at the end: a cancelled or failed
export leaves older files untouched and removes only its own scratch folder.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import threading
import uuid
import wave
from dataclasses import astuple
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterator

import numpy as np

from voxforge.audio.effects import RATE
from voxforge.audio.subtitles import write_srt, write_vtt
from voxforge.studio.timeline import Clip, TimelineError, load_voice

BLOCK = RATE * 5
PEAK_LIMIT = 0.97
FORMATS = {"wav": "WAV (PCM16)", "flac": "FLAC", "mp3": "MP3", "m4b": "M4B (AAC, bölümlü)"}
_CODECS = {"flac": ("flac", ["-c:a", "flac"]), "mp3": ("libmp3lame", ["-c:a", "libmp3lame", "-q:a", "2"]), "m4b": ("aac", ["-c:a", "aac", "-b:a", "128k", "-f", "mp4", "-movflags", "+faststart"])}
WAV_LIMIT = 4 * 1024**3 - 4096
MIX_VERSION = "mix-1"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Cancelled(Exception):
    pass


@lru_cache(maxsize=1)
def codecs() -> dict[str, str | None]:
    """Format -> ``None`` when usable, otherwise the reason."""
    result: dict[str, str | None] = {"wav": None}
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return result | {name: "FFmpeg ve ffprobe bulunamadı." for name in _CODECS}
    listing = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True, check=False, creationflags=_NO_WINDOW).stdout.split()
    return result | {name: None if codec in listing else f"FFmpeg derlemesinde {codec} yok." for name, (codec, _) in _CODECS.items()}


def _soft(x: np.ndarray) -> np.ndarray:
    """Memoryless safety curve above 0.97, so the result does not depend on the rendered window."""
    over = np.abs(x) > PEAK_LIMIT
    if over.any():
        room = 1.0 - PEAK_LIMIT
        x = np.where(over, np.sign(x) * (PEAK_LIMIT + room * np.tanh((np.abs(x) - PEAK_LIMIT) / room)), x)
    return x


def _factor(clip: Clip, peak: float) -> tuple[float, float]:
    """``(factor, applied dB)``: a boost stops at the peak limit and never turns into a cut."""
    requested = clip.gain_db + clip.track_gain_db
    factor = 10 ** (requested / 20)
    if requested > 0 and peak * factor > PEAK_LIMIT:
        factor = max(1.0, PEAK_LIMIT / peak)
    return factor, 20 * math.log10(factor)


def _envelope(clip: Clip, begin: int, end: int) -> np.ndarray | float:
    if not clip.fade_in and not clip.fade_out:
        return 1.0
    position = np.arange(begin, end)
    curve = np.ones(end - begin)
    if clip.fade_in:
        curve = np.minimum(curve, position / clip.fade_in)
    if clip.fade_out:
        curve = np.minimum(curve, (clip.length - position) / clip.fade_out)
    return np.clip(curve, 0.0, 1.0)


def _media_block(clip: Clip, begin: int, end: int) -> np.ndarray:
    with wave.open(str(clip.path), "rb") as handle:
        handle.setpos(clip.offset + begin)
        data = np.frombuffer(handle.readframes(end - begin), dtype="<i2").reshape(-1, handle.getnchannels()) / 32768.0
    return data if data.shape[1] == 2 else np.repeat(data, 2, axis=1)


def mix(
    clips: list[Clip], length: int, *, channels: int = 2, start: int = 0, end: int | None = None, cancel: threading.Event | None = None,
    report: dict[str, Any] | None = None,
) -> Iterator[np.ndarray]:
    """Float blocks of shape ``(frames, channels)`` for ``start:end``."""
    end = length if end is None else min(end, length)
    waiting = [clip for clip in clips if clip.start < end and clip.start + clip.length > start]
    active: list[tuple[Clip, np.ndarray | None, float]] = []
    info = report if report is not None else {}
    info.update(limited=[], over_samples=0, peak=0.0)
    for low in range(start, end, BLOCK):
        high = min(end, low + BLOCK)
        if cancel is not None and cancel.is_set():
            raise Cancelled
        out = np.zeros((high - low, 2))
        while waiting and waiting[0].start < high:
            clip = waiting.pop(0)
            if clip.media:
                active.append((clip, None, 10 ** ((clip.gain_db + clip.track_gain_db) / 20)))
                continue
            samples = load_voice(clip)
            factor, applied = _factor(clip, float(np.abs(samples).max(initial=0.0)))
            requested = clip.gain_db + clip.track_gain_db
            if requested - applied > 0.05:
                info["limited"].append({"segment_id": clip.segment_id, "requested_db": round(requested, 2), "applied_db": round(applied, 2)})
            active.append((clip, samples, factor))
        for clip, samples, factor in active:
            begin, stop = max(low, clip.start) - clip.start, min(high, clip.start + clip.length) - clip.start
            if begin >= stop:
                continue
            data = _media_block(clip, begin, stop) if samples is None else np.repeat(samples[begin:stop, None], 2, axis=1)
            envelope = _envelope(clip, begin, stop)
            data = data * factor * (envelope if isinstance(envelope, float) else envelope[:, None])
            data = data * (min(1.0, 1.0 - clip.pan), min(1.0, 1.0 + clip.pan)) if clip.pan and channels == 2 else data
            out[clip.start + begin - low : clip.start + begin - low + len(data)] += data
        active = [entry for entry in active if entry[0].start + entry[0].length > high]
        if channels == 1:
            out = out.mean(axis=1, keepdims=True)
        magnitude = np.abs(out)
        info["peak"] = max(info["peak"], float(magnitude.max(initial=0.0)))
        info["over_samples"] += int((magnitude > 1.0).sum())
        yield _soft(out)


def _pcm(block: np.ndarray) -> bytes:
    return np.clip(np.round(block * 32768.0), -32768, 32767).astype("<i2").tobytes()


def digest(timeline: dict[str, Any], **options: Any) -> str:
    """Same edits, takes and options give the same export name; anything else gives a new file."""
    content = [[str(value) for value in astuple(clip) if not isinstance(value, Path)] for clip in timeline["clips"]]
    return hashlib.sha256(json.dumps([MIX_VERSION, content, timeline["length"], timeline["chapters"], sorted(options.items())], ensure_ascii=False).encode()).hexdigest()


def cues(timeline: dict[str, Any], *, start: int = 0) -> list[dict[str, Any]]:
    return [
        {"start_ms": round((clip.start - start) * 1000 / RATE), "end_ms": round((clip.start + clip.length - start) * 1000 / RATE), "text": clip.text, "speaker": clip.speaker}
        for clip in timeline["clips"] if not clip.media
    ]


def _metadata(title: str, timeline: dict[str, Any]) -> str:
    def escape(text: str) -> str:
        return "".join("\\" + char if char in "=;#\\" else " " if char in "\r\n" else char for char in text)

    lines = [";FFMETADATA1", f"title={escape(title)}"]
    ends = [chapter["start"] for chapter in timeline["chapters"][1:]] + [timeline["length"]]
    for chapter, end in zip(timeline["chapters"], ends):
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(chapter['start'] * 1000 / RATE)}", f"END={round(end * 1000 / RATE)}", f"title={escape(chapter['title'])}"]
    return "\n".join(lines) + "\n"


def _probe(path: Path) -> dict[str, Any]:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", "-show_chapters", str(path)],
        capture_output=True, check=False, creationflags=_NO_WINDOW,
    )
    if result.returncode:
        raise TimelineError("Kodlanan dosya ffprobe ile okunamadı.")
    return json.loads(result.stdout.decode("utf-8", "replace"))


def export(
    timeline: dict[str, Any], folder: Path, stem: str, *, title: str, audio_format: str = "wav", channels: int = 2,
    cancel: threading.Event | None = None, progress: Callable[[float], None] | None = None, reuse: bool = True,
) -> dict[str, Any]:
    """Atomic export with SRT and VTT. An identical finished export is reused."""
    if audio_format not in FORMATS or channels not in (1, 2):
        raise TimelineError("Çıktı biçimi geçersiz.")
    if problem := codecs()[audio_format]:
        raise TimelineError(f"{FORMATS[audio_format]}: {problem}")
    if not timeline["clips"]:
        raise TimelineError("Dışa aktarılacak ses yok.")
    length = timeline["length"]
    size = length * channels * 2
    if audio_format == "wav" and size > WAV_LIMIT:
        raise TimelineError("WAV 4 GB sınırını aşıyor. Bölüm bölüm veya FLAC/M4B olarak aktarın.")
    folder.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(folder).free < size + 256 * 1024**2:
        raise TimelineError(f"Diskte yeterli yer yok; yaklaşık {size / 1024**2:.0f} MB gerekir.")
    name = f"{stem}_{digest(timeline, format=audio_format, channels=channels, title=title)[:12]}"
    target = folder / f"{name}.{audio_format}"
    record = folder / f"{name}.json"
    if reuse and target.is_file() and record.is_file():
        try:
            saved = json.loads(record.read_text(encoding="utf-8"))
            if saved["sha256"] == _sha(target):
                return {**saved, "path": str(target), "reused": True}
        except (ValueError, KeyError):
            pass  # bozuk kayıt: dosya yeniden üretilir
    report: dict[str, Any] = {}
    scratch = Path(tempfile.mkdtemp(prefix=f".render-{uuid.uuid4().hex[:6]}-", dir=folder))
    try:
        output = scratch / target.name
        done = 0

        def blocks() -> Iterator[bytes]:
            nonlocal done
            for block in mix(timeline["clips"], length, channels=channels, cancel=cancel, report=report):
                yield _pcm(block)
                done += len(block)
                if progress:
                    progress(done / length)

        if audio_format == "wav":
            with wave.open(str(output), "wb") as handle:
                handle.setparams((channels, 2, RATE, 0, "NONE", ""))
                for data in blocks():
                    handle.writeframes(data)
        else:
            _encode(blocks(), output, scratch, audio_format, channels, _metadata(title, timeline))
            info = _probe(output)
            if abs(float(info["format"]["duration"]) - length / RATE) > 0.25:
                raise TimelineError("Kodlanan dosyanın süresi zaman çizelgesiyle uyuşmuyor.")
            if audio_format == "m4b" and len(info.get("chapters", [])) != len(timeline["chapters"]):
                raise TimelineError("M4B bölüm işaretleri yazılamadı.")
        (scratch / f"{name}.srt").write_text(write_srt(cues(timeline)), encoding="utf-8", newline="\n")
        (scratch / f"{name}.vtt").write_text(write_vtt(cues(timeline)), encoding="utf-8", newline="\n")
        result = {
            "path": str(target), "format": audio_format, "channels": channels, "sample_rate": RATE, "duration_s": round(length / RATE, 3),
            "sha256": _sha(output), "limited": report["limited"], "over_samples": report["over_samples"],
            "peak_dbfs": round(20 * math.log10(report["peak"]), 2) if report["peak"] else None, "warnings": timeline["warnings"], "reused": False,
        }
        (scratch / record.name).write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        for path in (scratch / f"{name}.srt", scratch / f"{name}.vtt", output, scratch / record.name):  # kayıt en son: yarım çıktı "hazır" sayılmaz
            path.replace(folder / path.name)
        return result
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _sha(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _encode(blocks: Iterator[bytes], output: Path, scratch: Path, audio_format: str, channels: int, metadata: str) -> None:
    (scratch / "meta.txt").write_text(metadata, encoding="utf-8", newline="\n")
    command = [
        "ffmpeg", "-nostdin", "-v", "error", "-f", "s16le", "-ar", str(RATE), "-ac", str(channels), "-i", "pipe:0",
        "-f", "ffmetadata", "-i", str(scratch / "meta.txt"), "-map", "0:a", "-map_metadata", "1", "-map_chapters", "1" if audio_format == "m4b" else "-1", *_CODECS[audio_format][1], str(output),
    ]
    with (scratch / "ffmpeg.log").open("w+b") as log:
        process = subprocess.Popen([shutil.which("ffmpeg"), *command[1:]], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log, creationflags=_NO_WINDOW)
        try:
            for data in blocks:
                process.stdin.write(data)
            process.stdin.close()
            code = process.wait(timeout=600)
        except OSError:
            code = process.wait(timeout=30) or 1
        except BaseException:
            process.kill()  # yalnız bu çağrının başlattığı kodlayıcı
            process.wait()
            with contextlib.suppress(OSError):
                process.stdin.close()
            raise
        if code:
            log.seek(0)
            raise TimelineError(f"Kodlama başarısız: {log.read(600).decode('utf-8', 'replace').strip()}")


class RenderJob:
    """One export in the background with progress and cancel."""

    def __init__(self, work: Callable[[threading.Event, Callable[[float], None]], Any]) -> None:
        self.id = uuid.uuid4().hex
        self.state, self.progress, self.error, self.result = "running", 0.0, None, None
        self._cancel = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(work,), name="voxforge-export", daemon=True)
        self._thread.start()

    def _run(self, work: Callable[[threading.Event, Callable[[float], None]], Any]) -> None:
        try:
            self.result = work(self._cancel, lambda value: setattr(self, "progress", round(value, 4)))
            self.state = "done"
        except Cancelled:
            self.state = "cancelled"
        except Exception as exc:  # noqa: BLE001 - arka plan hatası arayüze durum olarak döner
            self.state, self.error = "failed", str(exc)

    def cancel(self) -> None:
        self._cancel.set()

    def wait(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def view(self) -> dict[str, Any]:
        return {"id": self.id, "state": self.state, "progress": self.progress, "error": self.error, "result": self.result}
