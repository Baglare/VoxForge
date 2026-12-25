"""Dubbing on Studio (VF-029): timed slots from the user's subtitles or local speech recognition.

The source media is only read. Translation is the user's own text. A take that does not fit is
reported with what would help; tempo stays within ±15 % and nothing is squeezed silently. Lip
sync and video rendering are out of scope.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from voxforge.audio.subtitles import read_subtitles
from voxforge.runs import utc_now_iso
from voxforge.studio import timeline
from voxforge.studio.editor import Editor
from voxforge.studio.service import StudioError
from voxforge.text import LANGUAGES, normalize_text

SHORT_MS = 700  # yuvanın sonunda bundan uzun sessizlik kalırsa bildirilir
MATCH_MS = 200


def cues_from_words(words: list[dict[str, Any]], *, gap_s: float = 0.6, longest_s: float = 7.0) -> list[dict[str, Any]]:
    """Group recognised words into subtitle-sized cues at pauses and sentence ends."""
    cues: list[dict[str, Any]] = []
    group: list[dict[str, Any]] = []

    def flush() -> None:
        if group:
            cues.append({"start_ms": round(group[0]["start"] * 1000), "end_ms": round(group[-1]["end"] * 1000), "text": " ".join(w["word"].strip() for w in group)})
            group.clear()

    for word in words:
        if word.get("start") is None or word.get("end") is None or not word["word"].strip():
            continue
        if group and (word["start"] - group[-1]["end"] > gap_s or word["end"] - group[0]["start"] > longest_s or group[-1]["word"].strip()[-1] in ".!?…"):
            flush()
        group.append(word)
    flush()
    return [cue for cue in cues if cue["end_ms"] > cue["start_ms"]]


class Dubbing:
    def __init__(self, editor: Editor) -> None:
        self.editor, self.service = editor, editor.service

    def _project(self, slug: str):
        project = self.service.open(slug)
        if project.kind != "dub":
            raise StudioError("Bu proje bir dublaj projesi değil.")
        return project

    # ---- input ---------------------------------------------------------------------------------
    def create(self, name: str, cues: list[dict[str, Any]], *, original_language: str, language: str = "tr", engine_id: str | None = None) -> str:
        if original_language not in LANGUAGES:
            raise StudioError("Kaynak dil desteklenmiyor.")
        if not cues:
            raise StudioError("Altyazıda replik yok.")
        slug = self.service.create_line_project(name, "dub", engine_id=engine_id, language=language)
        project, now = self.service.open(slug), utc_now_iso()
        same = original_language == language
        with project.store.transaction() as db:
            for index, cue in enumerate(cues):
                spoken = normalize_text(cue["text"], [], language).spoken if same else cue["text"]
                segment_id = db.execute(
                    "INSERT INTO segment (ord, paragraph, source_text, spoken_text, updated_at, chapter_id) VALUES (?, ?, ?, ?, ?, 1)", (index, index, cue["text"], spoken, now),
                ).lastrowid
                db.execute("INSERT INTO slot VALUES (?, ?, ?, ?, ?, ?)", (segment_id, cue["start_ms"], cue["end_ms"], cue["text"], original_language, int(same)))
        return slug

    @staticmethod
    def read_cues(data: bytes) -> tuple[list[dict[str, Any]], list[str]]:
        try:
            return read_subtitles(data)
        except ValueError as exc:
            raise StudioError(str(exc)) from exc

    def transcribe(self, source: Path, language: str, asr: Any) -> list[dict[str, Any]]:
        """Cues from local speech recognition; a draft for the user to correct."""
        with tempfile.TemporaryDirectory(prefix="voxforge-asr-") as temporary:
            wav = Path(temporary) / "source.wav"
            self.editor._call(self.editor._ffmpeg, ["-i", str(Path(source).resolve()), "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le"], wav)
            reply = asr.transcribe(wav, None, language)
        cues = cues_from_words(reply.get("words") or [])
        if not cues:
            raise StudioError("Kayıtta konuşma bulunamadı.")
        return cues

    # ---- translation ---------------------------------------------------------------------------
    def translate(self, slug: str, texts: dict[int, str]) -> int:
        """The user's own translation, line by line; only changed lines need new audio."""
        project = self._project(slug)
        slots = {item["segment_id"]: item for item in self.slots(slug)}
        for segment_id, text in texts.items():
            if segment_id not in slots or not (text or "").strip():
                raise StudioError("Çeviri boş veya satır bulunamadı.")
        changed = 0
        for segment_id, text in texts.items():
            if " ".join(text.split()) != slots[segment_id]["text"] or not slots[segment_id]["translated"]:
                project.update_segment_text(segment_id, text)
                with project.store.transaction() as db:
                    db.execute("UPDATE slot SET translated = 1 WHERE segment_id = ?", (segment_id,))
                changed += 1
        return changed

    def import_translation(self, slug: str, data: bytes) -> dict[str, Any]:
        """Match a translated subtitle file by start time; unmatched cues are reported, not guessed."""
        cues, warnings = self.read_cues(data)
        slots = self.slots(slug)
        texts, unmatched = {}, []
        for cue in cues:
            found = [slot for slot in slots if abs(slot["source_start_ms"] - cue["start_ms"]) <= MATCH_MS and slot["segment_id"] not in texts]
            if len(found) == 1:
                texts[found[0]["segment_id"]] = cue["text"]
            else:
                unmatched.append(cue["start_ms"])
        changed = self.translate(slug, texts) if texts else 0
        return {"changed": changed, "unmatched_ms": unmatched, "untranslated": sum(not slot["translated"] for slot in self.slots(slug)), "warnings": warnings}

    # ---- timing --------------------------------------------------------------------------------
    def slots(self, slug: str) -> list[dict[str, Any]]:
        """Every slot with its take, the tempo it would need and plain-language problems."""
        project = self._project(slug)
        state = timeline.edits(project)
        with project.store.connect() as db:
            rows = {row["segment_id"]: row for row in db.execute("SELECT * FROM slot")}
        items = []
        for segment in project.segments():
            row = rows[segment["id"]]
            change = state.get(f"slot:{segment['id']}") or {}
            start = change["start_ms"] if change.get("start_ms") is not None else row["start_ms"]
            end = change["end_ms"] if change.get("end_ms") is not None else row["end_ms"]
            tempo = change.get("tempo") or 1.0
            items.append({
                "segment_id": segment["id"], "ord": segment["ord"], "start_ms": start, "end_ms": end, "source_start_ms": row["start_ms"], "tempo": tempo,
                "original_text": row["original_text"], "original_language": row["original_language"], "text": segment["source_text"], "translated": bool(row["translated"]),
                "voice_id": segment["voice_id"], "state": segment["state"], "take_ms": round(segment["duration_s"] * 1000) if segment["duration_s"] is not None else None,
            })
        items.sort(key=lambda item: (item["start_ms"], item["ord"]))
        low, high = timeline.TEMPO_RANGE
        for index, item in enumerate(items):
            following = items[index + 1]["start_ms"] if index + 1 < len(items) else None
            limit = max(item["end_ms"], following) if following is not None and following > item["start_ms"] else item["end_ms"]
            room, problems, needed = limit - item["start_ms"], [], None
            if following is not None and following < item["end_ms"]:
                problems.append("Yuva sonraki replikle çakışıyor.")
                room = max(1, following - item["start_ms"])
            if not item["translated"]:
                problems.append("Çeviri girilmedi.")
            if item["take_ms"]:
                played = item["take_ms"] / item["tempo"]
                needed = round(item["take_ms"] / room, 3)
                if played > room + 20:
                    if needed <= high:
                        problems.append(f"{(played - room) / 1000:.2f} sn uzun; {needed:.2f}× tempo yeter.")
                    else:
                        problems.append(f"{(played - room) / 1000:.2f} sn uzun; tempo yetmez. Metni kısaltın veya başka take üretin.")
                elif item["end_ms"] - item["start_ms"] - played > SHORT_MS:
                    problems.append(f"Yuvada {(item['end_ms'] - item['start_ms'] - played) / 1000:.2f} sn boş kalıyor.")
            item.update(room_ms=room, needed_tempo=needed, fits=bool(item["take_ms"]) and item["take_ms"] / item["tempo"] <= room + 20, problems=problems)
        return items

    def fit(self, slug: str, segment_ids: list[int]) -> dict[str, Any]:
        """Set the gentle tempo that makes a take fit; lines that need more are left and listed."""
        high = timeline.TEMPO_RANGE[1]
        changes, impossible = {}, []
        project = self._project(slug)
        state = timeline.edits(project)
        for item in self.slots(slug):
            if item["segment_id"] not in segment_ids or not item["take_ms"] or item["fits"]:
                continue
            tempo = -(-item["needed_tempo"] * 1000 // 5) * 5 / 1000  # yukarı yuvarla: tam sığsın
            if tempo > high:
                impossible.append(item["segment_id"])
            else:
                key = f"slot:{item['segment_id']}"
                changes[key] = {**(state.get(key) or {}), "tempo": tempo}
        if changes:
            self.editor.edit(slug, changes, "Tempo uydurma")
        return {"fitted": len(changes), "impossible": impossible}

    def generate(self, slug: str, segment_ids: list[int] | None = None) -> int:
        items = [item for item in self.slots(slug) if segment_ids is None or item["segment_id"] in segment_ids]
        waiting = sum(not item["translated"] for item in items)
        if waiting:
            raise StudioError(f"{waiting} replikte çeviri yok. Önce çeviriyi girin.")
        settings = self._project(slug).settings
        if self.service._engine_spec(settings.engine_id)["needs_reference"] and any(item["voice_id"] is None for item in items):
            raise StudioError("Önce repliklere ses atayın.")
        return self.service.start_segments(slug, [item["segment_id"] for item in items])
