"""Character cards (VF-028): one identity, immutable voice versions, languages and acting variants.

A version is a folder that is written once: WAV, transcript, language, style and where the
permission comes from. A better recording is a new version; projects keep their own copy, so
changing a card never changes finished audio. Cards never create or clone a voice by themselves.
"""

from __future__ import annotations

import json
import re
import shutil
import uuid
import wave
from pathlib import Path
from typing import Any

from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.studio.project import file_sha256
from voxforge.text import LANGUAGES

_ID = re.compile(r"[0-9a-f]{32}")
PERMISSIONS = {
    "own": "Kendi sesim", "consent": "Konuşanın açık izni var", "licensed": "Lisanslı kayıt", "synthetic": "Özgün, tasarlanmış ses",
}
STYLES = {"neutral": "Nötr", "calm": "Sakin", "joy": "Sevinç", "sadness": "Üzüntü", "anger": "Öfke", "fear": "Korku", "tension": "Gerilim", "surprise": "Şaşkınlık", "irony": "Alay"}
MAX_SECONDS = 60.0


class CharacterError(ValueError):
    """User-facing character card problem."""


def _clean(value: Any, limit: int, name: str, *, required: bool = False) -> str:
    text = " ".join(str(value or "").split())
    if len(text) > limit or (required and not text):
        raise CharacterError(f"{name} {'1' if required else '0'}–{limit} karakter olmalı.")
    return text


class CharacterLibrary:
    def __init__(self, studio_root: Path) -> None:
        self.root = Path(studio_root) / ".characters"

    def _folder(self, card_id: str) -> Path:
        if not isinstance(card_id, str) or not _ID.fullmatch(card_id):
            raise CharacterError("Geçersiz karakter kimliği.")
        folder = self.root / card_id
        if folder.resolve().parent != self.root.resolve():
            raise CharacterError("Karakter klasörü kütüphane dışında.")
        return folder

    # ---- cards ---------------------------------------------------------------------------------
    def list(self) -> list[dict[str, Any]]:
        cards = []
        for folder in self.root.glob("*"):
            if _ID.fullmatch(folder.name) and (folder / "card.json").is_file():
                try:
                    cards.append(self.get(folder.name))
                except (OSError, ValueError, KeyError):
                    continue  # bozuk bir kart kütüphaneyi gizlemez
        return sorted(cards, key=lambda card: card["name"].casefold())

    def get(self, card_id: str) -> dict[str, Any]:
        folder = self._folder(card_id)
        if not (folder / "card.json").is_file():
            raise CharacterError("Karakter bulunamadı.")
        card = json.loads((folder / "card.json").read_text(encoding="utf-8"))
        versions = [json.loads(path.read_text(encoding="utf-8")) for path in folder.glob("versions/*/voice.json")]
        for version in versions:
            version["wav"] = str(folder / "versions" / version["id"] / "voice.wav")
            version["rating"] = card["ratings"].get(version["id"])
        return {**card, "versions": sorted(versions, key=lambda item: item["created_at"])}

    def names(self) -> dict[str, list[str]]:
        return {card["name"]: card["aliases"] for card in self.list()}

    def create(self, name: str, *, aliases: list[str] | None = None, description: str = "") -> dict[str, Any]:
        card_id = uuid.uuid4().hex
        card = {
            "id": card_id, "revision": 0, "name": "", "aliases": [], "description": "", "preferred": {}, "ratings": {}, "created_at": utc_now_iso(),
        }
        self._save(card, name=name, aliases=aliases or [], description=description)
        return self.get(card_id)

    def update(self, card_id: str, revision: int, **changes: Any) -> dict[str, Any]:
        """Edit name, aliases or description; ``revision`` guards against overwriting a newer edit."""
        card = self._read(card_id, revision)
        if set(changes) - {"name", "aliases", "description"}:
            raise CharacterError("Bu alan karttan değiştirilemez.")
        self._save(card, **{**{key: card[key] for key in ("name", "aliases", "description")}, **changes})
        return self.get(card_id)

    def _read(self, card_id: str, revision: int | None = None) -> dict[str, Any]:
        path = self._folder(card_id) / "card.json"
        if not path.is_file():
            raise CharacterError("Karakter bulunamadı.")
        card = json.loads(path.read_text(encoding="utf-8"))
        if revision is not None and card["revision"] != revision:
            raise CharacterError("Kart bu arada değişti. Yenileyip tekrar deneyin.")
        return card

    def _save(self, card: dict[str, Any], *, name: str, aliases: list[str], description: str) -> None:
        name = _clean(name, 60, "Karakter adı", required=True)
        if not isinstance(aliases, list) or len(aliases) > 12:
            raise CharacterError("En çok 12 takma ad olabilir.")
        aliases = list(dict.fromkeys(alias for alias in (_clean(item, 60, "Takma ad") for item in aliases) if alias and alias != name))
        taken = {other.casefold() for item in self.list() if item["id"] != card["id"] for other in (item["name"], *item["aliases"])}
        clash = [value for value in (name, *aliases) if value.casefold() in taken]
        if clash:
            raise CharacterError(f"Bu ad başka bir karakterde kullanılıyor: {', '.join(clash)}")
        card.update(name=name, aliases=aliases, description=_clean(description, 600, "Tanım"), revision=card["revision"] + 1)
        write_json_atomic(self._folder(card["id"]) / "card.json", card)

    def archive(self, card_id: str) -> Path:
        """Move the whole card to ``trash/``; projects keep their copies."""
        folder = self._folder(card_id)
        self._read(card_id)
        target = self.root / "trash" / f"{card_id}-{uuid.uuid4().hex[:8]}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(target))
        return target

    # ---- voice versions ------------------------------------------------------------------------
    def add_version(
        self, card_id: str, wav: Path, *, language: str, style: str = "neutral", transcript: str = "", permission: str, source: str = "",
        origin: str = "recording",
    ) -> dict[str, Any]:
        card = self._read(card_id)
        if language not in LANGUAGES or style not in STYLES:
            raise CharacterError("Dil veya oyunculuk türü geçersiz.")
        if permission not in PERMISSIONS:
            raise CharacterError("Bu sesi kullanma iznini seçin.")
        source = _clean(source, 300, "Kaynak notu", required=permission in ("consent", "licensed"))
        transcript = _clean(transcript, 1000, "Kayıttaki metin")
        try:
            with wave.open(str(wav), "rb") as handle:
                seconds = handle.getnframes() / handle.getframerate()
                if handle.getsampwidth() != 2 or not 1.0 <= seconds <= MAX_SECONDS:
                    raise CharacterError(f"Referans 16-bit WAV ve 1–{MAX_SECONDS:.0f} saniye olmalı.")
        except (OSError, EOFError, wave.Error) as exc:
            raise CharacterError("Referans WAV okunamadı.") from exc
        version_id = uuid.uuid4().hex
        target = self._folder(card_id) / "versions" / version_id
        temporary = target.with_name(f".{version_id}.partial")
        temporary.mkdir(parents=True)
        try:
            shutil.copyfile(wav, temporary / "voice.wav")
            write_json_atomic(temporary / "voice.json", {
                "id": version_id, "language": language, "style": style, "transcript": transcript, "permission": permission, "source": source,
                "origin": origin, "seconds": round(seconds, 2), "sha256": file_sha256(temporary / "voice.wav"), "created_at": utc_now_iso(),
            })
            temporary.rename(target)
        finally:
            shutil.rmtree(temporary, ignore_errors=True)
        if style == "neutral" and language not in card["preferred"]:
            self.prefer(card_id, language, version_id)
        return self.version(card_id, version_id)

    def version(self, card_id: str, version_id: str) -> dict[str, Any]:
        """Metadata with a verified WAV path."""
        found = next((item for item in self.get(card_id)["versions"] if item["id"] == version_id), None)
        if found is None:
            raise CharacterError("Ses sürümü bulunamadı.")
        if not Path(found["wav"]).is_file() or file_sha256(Path(found["wav"])) != found["sha256"]:
            raise CharacterError("Ses sürümünün WAV dosyası eksik veya değişmiş.")
        return found

    def prefer(self, card_id: str, language: str, version_id: str) -> None:
        """The main recording for a language."""
        version = self.version(card_id, version_id)
        if version["language"] != language:
            raise CharacterError("Ana kayıt aynı dilde olmalı.")
        card = self._read(card_id)
        card["preferred"][language] = version_id
        card["revision"] += 1
        write_json_atomic(self._folder(card_id) / "card.json", card)

    def rate(self, card_id: str, version_id: str, *, identity: int | None, emotion: int | None) -> None:
        """Listener's scores. Identity and emotion stay separate: a strong emotion can still be another person."""
        for value in (identity, emotion):
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5):
                raise CharacterError("Puan 1 ile 5 arasında olmalı.")
        self.version(card_id, version_id)
        card = self._read(card_id)
        card["ratings"][version_id] = {"identity": identity, "emotion": emotion}
        card["revision"] += 1
        write_json_atomic(self._folder(card_id) / "card.json", card)
