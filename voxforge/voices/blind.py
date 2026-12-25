"""Listening room (VF-032 D, VF-033 B-D-E): compare candidates without knowing which is which.

One mechanism for casting a voice, calibrating a character, choosing a reading and judging a
scene. Each text is made once per candidate, the clips get letters in a new random order per
text, and names stay hidden until the listener closes the room. Only the listener's own scores
count as acceptance; closing a room never changes a project, a card or a default setting.
"""

from __future__ import annotations

import functools
import json
import random
import re
import secrets
import shutil
import threading
import uuid
from pathlib import Path
from statistics import mean
from typing import Any, Callable

from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.studio.project import file_sha256
from voxforge.text import LANGUAGES

_ID = re.compile(r"[0-9a-f]{32}")
KINDS = {"casting": "Ses seçimi", "calibration": "Karakter ayarı", "pronunciation": "Okunuş", "scene": "Sahne"}
SCORES = {"naturalness": "Doğallık", "similarity": "Karaktere benzerlik", "pronunciation": "Telaffuz", "acting": "Oyunculuk"}
MAX_CANDIDATES, MAX_TEXTS, MAX_CLIPS = 4, 6, 12
MIN_CLIPS_FOR_DEFAULT = 6
# aday: {"name", "engine", "voice", "controls", "preset", "seed", "text"?}; üretici: (metin, dil, aday, klasör) -> {"wav", "record"}
Maker = Callable[[str, str, dict[str, Any], Path], dict[str, Any]]


def _locked(method: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(method)
    def run(self: "ListeningRooms", *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return method(self, *args, **kwargs)

    return run


class RoomError(ValueError):
    """User-facing listening room problem."""


class ListeningRooms:
    def __init__(self, studio_root: Path) -> None:
        self.root = Path(studio_root) / ".listening"
        self._lock = threading.RLock()  # puanlar art arda gelir; okuyup yazma bölünmemeli

    def _folder(self, room_id: str) -> Path:
        if not isinstance(room_id, str) or not _ID.fullmatch(room_id):
            raise RoomError("Geçersiz oda kimliği.")
        return self.root / room_id

    def _read(self, room_id: str) -> dict[str, Any]:
        try:
            return json.loads((self._folder(room_id) / "room.json").read_text(encoding="utf-8"))
        except OSError as exc:
            raise RoomError("Dinleme odası bulunamadı.") from exc

    def _write(self, room: dict[str, Any]) -> None:
        write_json_atomic(self._folder(room["id"]) / "room.json", room)

    # ---- set-up ------------------------------------------------------------------------------------
    def create(self, kind: str, title: str, texts: list[dict[str, str]], candidates: list[dict[str, Any]], *, about: dict[str, Any] | None = None) -> str:
        title = " ".join(str(title or "").split())
        if kind not in KINDS or not 1 <= len(title) <= 100:
            raise RoomError("Tür ve başlık gerekli.")
        if not 2 <= len(candidates) <= MAX_CANDIDATES or not 1 <= len(texts) <= MAX_TEXTS or len(candidates) * len(texts) > MAX_CLIPS:
            raise RoomError(f"2–{MAX_CANDIDATES} aday, 1–{MAX_TEXTS} metin ve toplam en çok {MAX_CLIPS} kısa ses olabilir.")
        names = [" ".join(str(item.get("name") or "").split()) for item in candidates]
        if not all(names) or len({name.casefold() for name in names}) != len(names):
            raise RoomError("Her adayın ayrı bir adı olmalı.")
        lines = []
        for number, item in enumerate(texts):
            text = " ".join(str(item.get("text") or "").split())
            if not 1 <= len(text) <= 400 or item.get("language") not in LANGUAGES:
                raise RoomError("Metin 1–400 karakter ve dili seçili olmalı.")
            lines.append({"id": number, "text": text, "language": item["language"]})
        room = {
            "id": uuid.uuid4().hex, "kind": kind, "title": title, "texts": lines, "candidates": [{**item, "id": number, "name": names[number]} for number, item in enumerate(candidates)],
            "about": about or {}, "clips": [], "state": "planned", "decision": None, "created_at": utc_now_iso(), "closed_at": None,
        }
        self._folder(room["id"]).mkdir(parents=True)
        self._write(room)
        return room["id"]

    def discard(self, room_id: str) -> None:
        """Drop a room that never got a clip (its work could not start)."""
        if self._read(room_id)["clips"]:
            raise RoomError("Sesi olan oda silinmez.")
        shutil.rmtree(self._folder(room_id))

    def make(self, room_id: str, maker: Maker, progress: Callable[[float], None] | None = None) -> int:
        """Produce the missing clips one after another; a repeated call continues where it stopped."""
        room = self._read(room_id)
        if room["state"] == "closed":
            raise RoomError("Bu oda kapandı.")
        folder = self._folder(room_id)
        have = {(clip["text"], clip["candidate"]) for clip in room["clips"]}
        todo = [(text, candidate) for candidate in room["candidates"] for text in room["texts"] if (text["id"], candidate["id"]) not in have]
        for index, (text, candidate) in enumerate(todo):
            scratch = folder / ".making"
            scratch.mkdir(exist_ok=True)
            try:
                made = maker(candidate.get("text") or text["text"], text["language"], candidate, scratch)
                clip_id = secrets.token_hex(12)
                shutil.move(str(made["wav"]), str(folder / f"{clip_id}.wav"))
            finally:
                shutil.rmtree(scratch, ignore_errors=True)
            room["clips"].append({"id": clip_id, "text": text["id"], "candidate": candidate["id"], "sha256": file_sha256(folder / f"{clip_id}.wav"), "record": made.get("record") or {}, "scores": None, "note": "", "heard": False})
            self._write(room)
            if progress:
                progress((index + 1) / len(todo))
        if room["state"] == "planned":
            order = {}
            for text in room["texts"]:
                clips = [clip["id"] for clip in room["clips"] if clip["text"] == text["id"]]
                random.SystemRandom().shuffle(clips)
                order[str(text["id"])] = clips
            room.update(order=order, state="listening")
            self._write(room)
        return len(todo)

    # ---- listening ---------------------------------------------------------------------------------
    @_locked
    def view(self, room_id: str) -> dict[str, Any]:
        """What the listener may see. Candidate names and settings only after closing."""
        room, folder = self._read(room_id), self._folder(room_id)
        closed = room["state"] == "closed"
        clips = {clip["id"]: clip for clip in room["clips"]}
        names = {item["id"]: item["name"] for item in room["candidates"]}
        rows = []
        for text in room["texts"]:
            row = []
            for letter, clip_id in zip("ABCD", (room.get("order") or {}).get(str(text["id"]), [])):
                clip = clips[clip_id]
                row.append({"id": clip_id, "letter": letter, "wav": str(folder / f"{clip_id}.wav"), "scores": clip["scores"], "note": clip["note"], **({"candidate": names[clip["candidate"]]} if closed else {})})
            rows.append({**text, "clips": row})
        rated = sum(clip["scores"] is not None for clip in room["clips"])
        return {
            "id": room_id, "kind": room["kind"], "kind_label": KINDS[room["kind"]], "title": room["title"], "state": room["state"], "texts": rows, "rated": rated, "total": len(room["texts"]) * len(room["candidates"]), "about": room["about"],
            "score_labels": SCORES, "candidate_count": len(room["candidates"]), "mock": any(clip["record"].get("mock") for clip in room["clips"]), "created_at": room["created_at"], "decision": room["decision"], **({"result": self._result(room)} if closed else {}),
        }

    def list(self) -> list[dict[str, Any]]:
        found = []
        for folder in self.root.glob("*"):
            if _ID.fullmatch(folder.name):
                try:
                    view = self.view(folder.name)
                    found.append({key: view[key] for key in ("id", "kind", "kind_label", "title", "state", "rated", "total", "created_at", "decision", "mock")})
                except (OSError, ValueError, KeyError):
                    continue
        return sorted(found, key=lambda item: item["created_at"], reverse=True)

    @_locked
    def rate(self, room_id: str, clip_id: str, scores: dict[str, int], note: str = "") -> None:
        room = self._read(room_id)
        if room["state"] != "listening":
            raise RoomError("Puan yalnız açık dinleme odasında verilir.")
        clip = next((item for item in room["clips"] if item["id"] == clip_id), None)
        if clip is None:
            raise RoomError("Ses bulunamadı.")
        if not scores or set(scores) - set(SCORES) or any(isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5 for value in scores.values()):
            raise RoomError("Puanlar 1 ile 5 arasında olmalı.")
        clip.update(scores={**(clip["scores"] or {}), **scores}, note=" ".join(str(note or "").split())[:500])
        self._write(room)

    @staticmethod
    def _result(room: dict[str, Any]) -> list[dict[str, Any]]:
        rows = []
        for candidate in room["candidates"]:
            clips = [clip for clip in room["clips"] if clip["candidate"] == candidate["id"]]
            rated = [clip for clip in clips if clip["scores"]]
            averages = {key: round(mean(values), 2) for key in SCORES if (values := [clip["scores"][key] for clip in rated if key in clip["scores"]])}
            rows.append({
                "id": candidate["id"], "name": candidate["name"], "settings": {key: candidate.get(key) for key in ("engine", "voice", "controls", "preset", "seed", "text", "about")}, "clips": len(clips), "rated": len(rated), "averages": averages,
                "notes": [clip["note"] for clip in rated if clip["note"]],
            })
        return rows

    @_locked
    def close(self, room_id: str) -> dict[str, Any]:
        """Show the names. Not possible before every clip has a score, so the names cannot steer a score."""
        room = self._read(room_id)
        if room["state"] != "listening":
            raise RoomError("Oda dinlemeye hazır değil.")
        if any(clip["scores"] is None for clip in room["clips"]) or len(room["clips"]) < len(room["texts"]) * len(room["candidates"]):
            raise RoomError("Adları görmek için önce bütün sesleri puanlayın.")
        room.update(state="closed", closed_at=utc_now_iso())
        self._write(room)
        return self.view(room_id)

    @_locked
    def decide(self, room_id: str, candidate_id: int | None, note: str = "") -> dict[str, Any]:
        """Store the choice (``None`` = none of them). Projects are not changed."""
        room = self._read(room_id)
        if room["state"] != "closed":
            raise RoomError("Önce sesleri puanlayıp adları açın.")
        chosen = next((item for item in room["candidates"] if item["id"] == candidate_id), None)
        if candidate_id is not None and chosen is None:
            raise RoomError("Aday bulunamadı.")
        rated, mock = sum(clip["candidate"] == candidate_id for clip in room["clips"]), any(clip["record"].get("mock") for clip in room["clips"])
        room["decision"] = {
            "candidate": candidate_id, "name": chosen["name"] if chosen else None, "note": " ".join(str(note or "").split())[:500], "at": utc_now_iso(), "human_accepted": chosen is not None and not mock,
            "enough_for_default": chosen is not None and not mock and len(room["clips"]) >= MIN_CLIPS_FOR_DEFAULT and rated >= 2,
        }
        self._write(room)
        return room["decision"]

    def sheet(self, room_id: str) -> Path:
        """The record of a closed room: every setting, seed, hash and score, for the report."""
        room = self._read(room_id)
        if room["state"] != "closed":
            raise RoomError("Ayarlar, puanlama bitene kadar gizlidir.")
        return self._folder(room_id) / "room.json"


def playground_maker(playground: Any, reference_of: Callable[[str], Path], controls_of: Callable[[dict[str, Any]], Any]) -> Maker:
    """Clips through the same engine manager as quick voice; their records move into the room."""

    def make(text: str, language: str, candidate: dict[str, Any], folder: Path) -> dict[str, Any]:
        engine, voice = candidate["engine"], candidate.get("voice")
        extra = {} if candidate.get("seed") is None else {"seed": int(candidate["seed"])}
        record = playground.generate(
            text, engine, None, reference=reference_of(voice) if voice and engine != "mock" else None, device=candidate.get("device") or ("cpu" if engine == "mock" else "cuda"), controls=controls_of(candidate), language=language, out_dir=folder, **extra,
        )
        (playground.audio_dir / f"{record['id']}.json").unlink(missing_ok=True)  # bu çağrının yazdığı kayıt; hızlı ses geçmişinde adı ele vermesin
        settings = record.get("settings") or {}
        return {"wav": record["wav"], "record": {
            "engine": record["engine"], "model": record["model"], "device": record["device"], "seed": settings.get("seed"), "controls": settings.get("controls"), "applied": settings.get("applied"), "spoken_text": record["spoken_text"], "language": language,
            "timing": record["timing"], "vram_peak_mb": (record.get("vram") or {}).get("generation_peak_mb"), "reference_sha256": file_sha256(Path(record["reference"])) if record.get("reference") else None, "mock": record["engine"] == "mock",
        }}

    return make
