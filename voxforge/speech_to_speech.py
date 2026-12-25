"""Speech-to-Speech contract (VF-032 E). No conversion model is installed, so nothing is converted.

A request keeps the performance recording, whose voice it is and who allowed it, and the target
voice version. It waits until an engine that really declares ``speech_to_speech`` is verified.
There is deliberately no stand-in: a pitch shift is not a voice conversion.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable, Protocol

from voxforge.quality import reference
from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.studio.project import file_sha256
from voxforge.text import LANGUAGES
from voxforge.voices.characters import PERMISSIONS, CharacterLibrary

SCHEMA = "voxforge-s2s/1"
_ID = re.compile(r"[0-9a-f]{32}")


class S2SError(ValueError):
    """User-facing speech-to-speech problem."""


class Converter(Protocol):
    engine_id: str
    capabilities: dict[str, bool]

    def convert(self, performance: Path, target_reference: Path, out: Path, *, language: str) -> dict[str, Any]: ...


def status(models: list[dict[str, Any]]) -> dict[str, Any]:
    ready = [item["engine_variant"] for item in models if (item.get("capabilities") or {}).get("speech_to_speech") and item.get("runnable")]
    if ready:
        return {"status": "READY_FOR_MODEL_TEST", "engines": ready, "note": "Model kurulu, dönüşüm kalitesi doğrulanmadı."}
    return {"status": "WAITING_MODEL", "engines": [], "note": "Konuşmayı konuşmaya çeviren doğrulanmış yerel model yok. Kayıt ve izin bilgisi hazırlanabilir, dönüşüm yapılmaz."}


class SpeechToSpeech:
    def __init__(self, studio_root: Path, characters: CharacterLibrary) -> None:
        self.root, self.characters = Path(studio_root) / ".s2s", characters

    def _folder(self, request_id: str) -> Path:
        if not isinstance(request_id, str) or not _ID.fullmatch(request_id):
            raise S2SError("Geçersiz istek kimliği.")
        return self.root / request_id

    def prepare(self, performance: Path, *, language: str, permission: str, source: str, card: str, version: str) -> dict[str, Any]:
        if language not in LANGUAGES or permission not in PERMISSIONS:
            raise S2SError("Dil ve performansı kullanma izni gerekli.")
        source = " ".join(source.split())
        if not 1 <= len(source) <= 300:
            raise S2SError("Performansın kime ait olduğunu yazın.")
        target = self.characters.version(card, version)
        view = reference.inspect(performance)
        request_id = uuid.uuid4().hex
        folder = self._folder(request_id)
        folder.mkdir(parents=True)
        shutil.copyfile(performance, folder / "performance.wav")
        request = {
            "schema": SCHEMA, "id": request_id, "created_at": utc_now_iso(), "status": "waiting_model", "language": language, "performance": {"sha256": file_sha256(folder / "performance.wav"), "seconds": view["metrics"]["duration"], "level": view["level"]},
            "consent": {"performance": permission, "source": source, "target": target["permission"], "target_source": target["source"]}, "target": {"card": card, "version": version, "sha256": target["sha256"]}, "output": None, "quality": None,
        }
        write_json_atomic(folder / "request.json", request)
        return request

    def get(self, request_id: str) -> dict[str, Any]:
        try:
            return json.loads((self._folder(request_id) / "request.json").read_text(encoding="utf-8"))
        except OSError as exc:
            raise S2SError("İstek bulunamadı.") from exc

    def list(self) -> list[dict[str, Any]]:
        return sorted((self.get(folder.name) for folder in self.root.glob("*") if _ID.fullmatch(folder.name) and (folder / "request.json").is_file()), key=lambda item: item["created_at"], reverse=True)

    def run(self, request_id: str, engine: Converter | None, check: Callable[[Path, Path], dict[str, Any]] | None = None) -> dict[str, Any]:
        """Only with an engine that declares the capability. Sources are verified, output is new."""
        request, folder = self.get(request_id), self._folder(request_id)
        if engine is None or not engine.capabilities.get("speech_to_speech"):
            raise S2SError(status([])["note"])
        if file_sha256(folder / "performance.wav") != request["performance"]["sha256"]:
            raise S2SError("Performans kaydı değişmiş.")
        target = self.characters.version(request["target"]["card"], request["target"]["version"])
        partial = folder / "output.partial.wav"
        details = engine.convert(folder / "performance.wav", Path(target["wav"]), partial, language=request["language"])
        partial.replace(folder / "output.wav")
        request.update(
            status="done", output={"sha256": file_sha256(folder / "output.wav"), "engine": engine.engine_id, "details": details, "mock": bool(engine.capabilities.get("mock"))},
            quality=check(folder / "output.wav", Path(target["wav"])) if check else None,
        )
        write_json_atomic(folder / "request.json", request)
        return request
