"""Recording Studio (VF-032 D): permitted reference recordings, raw first.

``<studio>/.recordings/<id>/raw.wav`` is written once and checked by hash on every use. A cut or a
cleaned copy is a separate version that says how it was made. Nothing here listens to a
microphone: the page records only while the user holds the recording open and sends the result.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import uuid
import wave
from pathlib import Path
from typing import Any

from voxforge.quality import reference
from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.studio.project import file_sha256
from voxforge.text import LANGUAGES
from voxforge.voices.characters import PERMISSIONS, STYLES
from voxforge.voices.scripts import SCRIPTS, find

_ID = re.compile(r"[0-9a-f]{32}")
SOURCES = {"microphone": "Mikrofon", "file": "Dosya"}
SCOPES = {"trial": "Yalnız kişisel deneme", "project": "Belirttiğim projeler", "all": "Bu bilgisayardaki bütün projelerim"}
MAX_SECONDS = 600


class RecordingError(ValueError):
    """User-facing recording problem."""


def _text(value: Any, limit: int, name: str, *, required: bool = False) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit or (required and not text):
        raise RecordingError(f"{name} {'1' if required else '0'}–{limit} karakter olmalı.")
    return text


class RecordingStudio:
    def __init__(self, studio_root: Path) -> None:
        self.root = Path(studio_root) / ".recordings"

    def _folder(self, recording_id: str) -> Path:
        if not isinstance(recording_id, str) or not _ID.fullmatch(recording_id):
            raise RecordingError("Geçersiz kayıt kimliği.")
        return self.root / recording_id

    # ---- store -------------------------------------------------------------------------------------
    def add(self, wav: Path, *, name: str, source_kind: str, permission: str, source: str = "", scope: str = "trial", language: str, style: str = "neutral", script: str = "", transcript: str = "", notes: str = "") -> dict[str, Any]:
        if source_kind not in SOURCES or scope not in SCOPES or language not in LANGUAGES or style not in STYLES:
            raise RecordingError("Kayıt bilgilerinden biri geçersiz.")
        if permission not in PERMISSIONS:
            raise RecordingError("Bu sesi kullanma iznini seçin.")
        source = _text(source, 300, "Kaynak notu", required=permission in ("consent", "licensed"))
        chosen = find(script) if script else None
        if script and chosen is None:
            raise RecordingError("Okuma metni bulunamadı.")
        recording_id = uuid.uuid4().hex
        target = self._folder(recording_id)
        temporary = self.root / f".{recording_id}.partial"
        temporary.mkdir(parents=True)
        try:
            shutil.copyfile(wav, temporary / "raw.wav")
            self._readable(temporary)
            view = reference.inspect(self._audio(temporary))
            write_json_atomic(temporary / "recording.json", {
                "id": recording_id, "name": _text(name, 80, "Kayıt adı", required=True), "source_kind": source_kind, "permission": permission, "source": source, "scope": scope, "language": language, "style": style,
                "script": script or None, "transcript": _text(transcript or (chosen["text"] if chosen else ""), 2000, "Kayıttaki metin"), "notes": _text(notes, 1000, "Not"),
                "sha256": file_sha256(temporary / "raw.wav"), "seconds": view["metrics"]["duration"], "inspection": view, "created_at": utc_now_iso(),
            })
            temporary.rename(target)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
        return self.get(recording_id)

    @staticmethod
    def _audio(folder: Path) -> Path:
        return folder / "pcm.wav" if (folder / "pcm.wav").is_file() else folder / "raw.wav"

    @staticmethod
    def _readable(folder: Path) -> None:
        """A 16-bit working copy only when the recording has another sample format."""
        try:
            with wave.open(str(folder / "raw.wav"), "rb") as handle:
                seconds, width = handle.getnframes() / handle.getframerate(), handle.getsampwidth()
        except (OSError, EOFError, wave.Error, ZeroDivisionError):
            seconds, width = None, 0
        if width != 2:
            done = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-i", str(folder / "raw.wav"), "-t", str(MAX_SECONDS + 1), "-c:a", "pcm_s16le", str(folder / "pcm.wav")], capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if done.returncode:
                raise RecordingError("Ses dosyası okunamadı. WAV seçin.")
            with wave.open(str(folder / "pcm.wav"), "rb") as handle:
                seconds = handle.getnframes() / handle.getframerate()
        if not seconds or not 1 <= seconds <= MAX_SECONDS:
            raise RecordingError(f"Kayıt 1–{MAX_SECONDS} saniye olmalı.")

    def list(self) -> list[dict[str, Any]]:
        found = []
        for folder in self.root.glob("*"):
            if _ID.fullmatch(folder.name) and (folder / "recording.json").is_file():
                try:
                    found.append(self.get(folder.name))
                except (OSError, ValueError, KeyError):
                    continue
        return sorted(found, key=lambda item: item["created_at"], reverse=True)

    def get(self, recording_id: str) -> dict[str, Any]:
        folder = self._folder(recording_id)
        try:
            card = json.loads((folder / "recording.json").read_text(encoding="utf-8"))
        except OSError as exc:
            raise RecordingError("Kayıt bulunamadı.") from exc
        versions = [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("versions/*/version.json")]
        for version in versions:
            version["wav"] = str(folder / "versions" / version["id"] / "voice.wav")
        return {**card, "wav": str(self._audio(folder)), "versions": sorted(versions, key=lambda item: item["order"])}

    def audio(self, recording_id: str, version_id: str | None = None) -> tuple[Path, dict[str, Any]]:
        """Verified audio of the raw recording or one version."""
        card = self.get(recording_id)
        if file_sha256(self._folder(recording_id) / "raw.wav") != card["sha256"]:
            raise RecordingError("Ham kayıt değişmiş; kullanılmadı.")
        if not version_id:
            return Path(card["wav"]), card
        version = next((item for item in card["versions"] if item["id"] == version_id), None)
        if version is None or file_sha256(Path(version["wav"])) != version["sha256"]:
            raise RecordingError("Kayıt sürümü eksik veya değişmiş.")
        return Path(version["wav"]), card

    def note(self, recording_id: str, *, name: str | None = None, notes: str | None = None, transcript: str | None = None) -> None:
        folder = self._folder(recording_id)
        card = json.loads((folder / "recording.json").read_text(encoding="utf-8"))
        if name is not None:
            card["name"] = _text(name, 80, "Kayıt adı", required=True)
        if notes is not None:
            card["notes"] = _text(notes, 1000, "Not")
        if transcript is not None:
            card["transcript"] = _text(transcript, 2000, "Kayıttaki metin")
        write_json_atomic(folder / "recording.json", card)

    def archive(self, recording_id: str) -> None:
        self.get(recording_id)
        target = self.root / "trash" / f"{recording_id}-{uuid.uuid4().hex[:8]}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(self._folder(recording_id)), str(target))

    # ---- versions ----------------------------------------------------------------------------------
    def _version(self, recording_id: str, kind: str, make: Any) -> dict[str, Any]:
        source, _ = self.audio(recording_id)
        version_id = uuid.uuid4().hex
        target = self._folder(recording_id) / "versions" / version_id
        temporary = target.with_name(f".{version_id}.partial")
        temporary.mkdir(parents=True)
        try:
            details = make(source, temporary / "voice.wav")
            with wave.open(str(temporary / "voice.wav"), "rb") as handle:
                seconds = round(handle.getnframes() / handle.getframerate(), 2)
            write_json_atomic(temporary / "version.json", {"id": version_id, "kind": kind, "seconds": seconds, "sha256": file_sha256(temporary / "voice.wav"), "details": details, "created_at": utc_now_iso(), "order": time.time_ns()})
            temporary.rename(target)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
        self.audio(recording_id)  # ham kayıt aynı kaldı
        return next(item for item in self.get(recording_id)["versions"] if item["id"] == version_id)

    def cut(self, recording_id: str, start_ms: int, end_ms: int) -> dict[str, Any]:
        def make(source: Path, target: Path) -> dict[str, Any]:
            reference.write_cut(source, target, start_ms, end_ms)
            return {"start_ms": start_ms, "end_ms": end_ms, "after": reference.inspect(target)["metrics"]}

        return self._version(recording_id, "cut", make)

    def clean(self, recording_id: str, steps: list[str]) -> dict[str, Any]:
        return self._version(recording_id, "clean", lambda source, target: reference.clean(source, target, steps))

    # ---- plan --------------------------------------------------------------------------------------
    def plan(self) -> dict[str, Any]:
        """Which original texts are recorded, per language and style."""
        done: dict[str, int] = {}
        for item in self.list():
            if item["script"]:
                done[item["script"]] = done.get(item["script"], 0) + 1
        return {language: [{**item, "style_label": STYLES[item["style"]], "recordings": done.get(item["id"], 0)} for item in items] for language, items in SCRIPTS.items()}
