"""Pronunciation Lab (VF-033 E): dictionary scopes, effect of a change, shared words.

Scopes: ``global`` (a shared list the user keeps), ``project`` and ``character`` (one project
voice). A project only follows its own dictionary; a shared word reaches it when the user copies
it, after seeing which lines change. Original texts are never touched.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, replace
from typing import Any, Iterable

from voxforge.runs import write_json_atomic
from voxforge.studio.service import StudioError, StudioService, format_lexicon, parse_lexicon
from voxforge.text import LexiconEntry, entries_for, normalize_text
from voxforge.text.pronunciation import candidates, conflicts

PHONEME_NOTE = "Kurulu motorlar düz yazı okur, fonem girişi almaz. Adaylar farklı yazımlardır; doğru olanı dinleyerek seçin."
Key = tuple[str, bool, str, str]


def _key(entry: LexiconEntry) -> Key:
    return entry.word if entry.case_sensitive else entry.word.casefold(), entry.case_sensitive, entry.language, entry.voice


class PronunciationLab:
    def __init__(self, service: StudioService) -> None:
        self.service, self.path = service, service.root / ".lexicon.json"

    # ---- shared words ------------------------------------------------------------------------------
    def shared(self) -> list[LexiconEntry]:
        try:
            return [LexiconEntry(**item) for item in json.loads(self.path.read_text(encoding="utf-8"))["entries"]]
        except FileNotFoundError:
            return []
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise StudioError(f"Ortak sözlük okunamadı, üzerine yazılmadı: {self.path.name}") from exc

    def _save_shared(self, entries: Iterable[LexiconEntry]) -> None:
        write_json_atomic(self.path, {"entries": [asdict(entry) for entry in entries]})

    # ---- views -------------------------------------------------------------------------------------
    def view(self, slug: str) -> dict[str, Any]:
        project = self.service.open(slug)
        entries, shared = project.settings.lexicon_entries(), self.shared()
        own = {_key(entry): entry for entry in entries}
        items, voices = project.segments(), project.voices()

        def used(entry: LexiconEntry) -> int:
            return sum(entry.applies_to(item["language"]) and (not entry.voice or entry.voice == item["voice_id"]) and bool(entry.pattern().search(item["source_text"])) for item in items)

        return {
            "entries": [{**asdict(entry), "scope": "character" if entry.voice else "project", "voice_name": voices[entry.voice]["name"] if entry.voice in voices else None, "used": used(entry)} for entry in entries],
            "shared": [{**asdict(entry), "used": used(entry), "state": "same" if _key(entry) in own and own[_key(entry)].spoken == entry.spoken else "different" if _key(entry) in own else "absent"} for entry in shared],
            "conflicts": conflicts(entries), "voices": [{"key": voice["key"], "name": voice["name"]} for voice in voices.values()], "phoneme_input": False, "note": PHONEME_NOTE,
        }

    @staticmethod
    def candidates(word: str, language: str) -> list[dict[str, str]]:
        return candidates(word, language)

    def entry(self, word: str, spoken: str, *, language: str = "", voice: str = "", exact: bool = False) -> LexiconEntry:
        """Checked by the same rules as the dictionary text."""
        line = f"{f'[{language}] ' if language else ''}{f'[ses:{voice}] ' if voice else ''}{'!' if exact else '~'} {word} = {spoken}"
        if "=" in word or "\n" in f"{word}{spoken}":
            raise StudioError("Sözcükte '=' veya satır sonu olamaz.")
        found = parse_lexicon(line)
        if len(found) != 1:
            raise StudioError("Sözcük ve okunuş yazın.")
        return found[0]

    # ---- changes: look first, then apply with the token --------------------------------------------
    def _after(self, slug: str, put: list[LexiconEntry], drop: list[LexiconEntry]) -> list[LexiconEntry]:
        project = self.service.open(slug)
        voices = project.voices()
        if any(entry.voice and entry.voice not in voices for entry in put):
            raise StudioError("Bu ses projede yok.")
        gone = {_key(entry) for entry in (*put, *drop)}
        return [entry for entry in project.settings.lexicon_entries() if _key(entry) not in gone] + put

    def preview(self, slug: str, put: list[LexiconEntry], drop: list[LexiconEntry] = ()) -> dict[str, Any]:
        """Which lines would be read differently. Manual readings stay as they are."""
        project = self.service.open(slug)
        settings, after, rows, kept = project.settings, self._after(slug, put, list(drop)), [], 0
        before = settings.lexicon_entries()
        for item in project.segments():
            text = " ".join((item["pronunciation_source"] or item["source_text"]).split())
            old, new = (normalize_text(text, entries_for(entries, item["voice_id"]), item["language"]).spoken for entries in (before, after))
            if old == new:
                continue
            if old != item["spoken_text"]:
                kept += 1  # elle yazılmış okunuş sözlükten etkilenmez
                continue
            rows.append({"id": item["id"], "before": item["spoken_text"], "after": new, "has_audio": item["state"] == "done"})
        state = [format_lexicon(before), format_lexicon(after), [[row["id"], row["after"]] for row in rows]]
        return {
            "lines": rows[:200], "count": len(rows), "audio": sum(row["has_audio"] for row in rows), "manual_kept": kept, "conflicts": conflicts(after),
            "token": hashlib.sha256(json.dumps(state, ensure_ascii=False).encode()).hexdigest()[:24],
        }

    def apply(self, slug: str, put: list[LexiconEntry], drop: list[LexiconEntry], token: str) -> int:
        if self.preview(slug, put, drop)["token"] != token:
            raise StudioError("Proje önizlemeden sonra değişti. Yeniden bakın.")
        return self.service.update_lexicon(slug, format_lexicon(self._after(slug, put, drop)))

    def share(self, entries: list[LexiconEntry]) -> None:
        """Put words into the shared list. No project changes."""
        chosen = {_key(entry): replace(entry, voice="") for entry in entries}
        chosen = {_key(entry): entry for entry in chosen.values()}
        self._save_shared([*(entry for entry in self.shared() if _key(entry) not in chosen), *chosen.values()])

    def unshare(self, entries: list[LexiconEntry]) -> None:
        gone = {_key(entry) for entry in entries}
        self._save_shared(entry for entry in self.shared() if _key(entry) not in gone)
