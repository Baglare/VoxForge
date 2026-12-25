"""Meaning-based segmentation (VF-033 C). Opt-in; ``segment.py`` stays the default.

Units follow paragraph, speaker turn and sentence. Very short neighbours of the same speaker are
read together, because a two-word clip gives the model nothing to pace; long sentences are cut
where a reader would breathe. A cut never falls inside a word, a number or a protected name. When
no such place exists the piece stays longer than the limit and says so, instead of being chopped.
Offsets always point into the unchanged original text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from voxforge.text.segment import (
    ABBREVIATIONS,
    TERMINALS,
    Segment,
    _dialogue_line_spans,
    _paragraph_spans,
    _strip_span,
    _word_before,
    collapse_whitespace,
)

SEMANTIC_VERSION = "sem-1"
MODES = {"classic": "Klasik (cümle ve noktalama)", "semantic": "Anlam birimi (deneysel)"}
SHORT_CHARS, JOINED_CHARS = 28, 150
MIN_PIECE = 24
EN_ABBREVIATIONS = frozenset("mr mrs ms dr prof st sr jr vs etc inc ltd co no vol fig gen col sgt capt lt rev hon e.g i.e a.m p.m approx dept est".split())
_TITLES = frozenset("mr mrs ms dr prof st gen col sgt capt lt rev hon doç av op uzm yrd hz sn no".split())
_CLOSERS = "\"'”’»)]"
_JOINERS = {
    "tr": ("ama", "fakat", "ancak", "çünkü", "oysa", "lakin", "yani", "böylece", "üstelik", "halbuki", "ve", "veya", "ya da", "ki"),
    "en": ("but", "because", "although", "however", "while", "which", "so", "unless", "until", "and", "or", "when", "where", "that"),
}
REASONS = {"sentence": "Cümle", "joined": "Kısa cümleler birlikte", "clause": "Uzun cümle, ifade sınırından", "space": "Uzun cümle, noktalama yok: kelime arasından", "over_limit": "Bölünecek güvenli yer yok, sınırdan uzun"}


@dataclass(frozen=True)
class Unit:
    segment: Segment
    reason: str


def _sentence_end(text: str, start: int, end: int, limit: int, floor: int, language: str) -> bool:
    if end >= limit:
        return True
    if not text[end].isspace():
        return False
    following = text[end:limit].lstrip()
    if not following:
        return True
    first = following.lstrip("\"'“‘«([—–- ")[:1]
    if first and first.islower():
        return False  # "Gel!" dedi. / Wait... what
    if text[start:end].rstrip(_CLOSERS) != ".":
        return True
    word = _word_before(text, start, floor).strip("'’")
    lowered = word.lower()
    known = EN_ABBREVIATIONS if language == "en" else ABBREVIATIONS
    if lowered in known:
        return lowered not in _TITLES and lowered in ("etc", "vb", "vs", "a.m", "p.m") and bool(first) and first.isupper()
    if re.fullmatch(r"(?:[^\W\d_]\.)*[^\W\d_]", word) and word[0].isupper():
        return False  # A. Yılmaz, U.S. Army
    if word.isdigit():
        return language == "en" and len(word) > 2  # "3. bölüm" sıra sayısı; İngilizcede "in 1999." cümle sonu
    return True


def _sentences(text: str, start: int, end: int, language: str) -> list[tuple[int, int]]:
    spans, begin, index = [], start, start
    while index < end:
        if text[index] not in TERMINALS:
            index += 1
            continue
        stop = index
        while stop < end and text[stop] in TERMINALS:
            stop += 1
        while stop < end and text[stop] in _CLOSERS:
            stop += 1
        if _sentence_end(text, index, stop, end, begin, language):
            spans.append(_strip_span(text, begin, stop))
            begin = stop
        index = stop
    if text[begin:end].strip():
        spans.append(_strip_span(text, begin, end))
    return [span for span in spans if span[1] > span[0]]


def _breaks(text: str, start: int, end: int, language: str) -> list[tuple[int, float]]:
    """``(position, strength)`` of every place a reader could breathe."""
    found = []
    for match in re.finditer(r"\s+", text[start:end]):
        position = start + match.end()
        before, after = text[start + match.start() - 1] if match.start() else "", text[position:end]
        if before in TERMINALS:
            strength = 3.5
        elif before in ";:":
            strength = 3.0
        elif before in "—–" or after[:1] in "—–(":
            strength = 2.6
        elif before == ",":
            strength = 2.2
        else:
            strength = 0.0
        joiner = next((word for word in _JOINERS.get(language, ()) if re.match(rf"{word}(?!\w)", after, re.IGNORECASE)), None)
        if joiner == "ki":  # "ki" önceki sözcüğe aittir; kesim ondan sonra gelir
            joiner = None
        if joiner:
            strength = max(strength + 0.4, 1.6 if joiner not in ("ve", "and", "or", "that", "veya") else 1.0)
        found.append((position, strength))
    return found


def _split(text: str, start: int, end: int, limit: int, language: str, protected: list[tuple[int, int]]) -> list[tuple[int, int, str]]:
    pieces: list[tuple[int, int, str]] = []
    while end - start > limit:
        safe = [(position, strength) for position, strength in _breaks(text, start, end, language) if not any(left < position < right for left, right in protected)]
        inside = [(position, strength) for position, strength in safe if MIN_PIECE <= position - start <= limit + 1 and end - position >= 1]
        if inside:
            parts = max(2, -(-(end - start) // limit))
            ideal = (end - start) / parts  # eşit uzunluk: sonda iki kelimelik artık kalmasın
            position, strength = max(inside, key=lambda item: (item[1] - 2.0 * abs(item[0] - start - ideal) / limit - (1.5 if end - item[0] < MIN_PIECE else 0), item[0]))
            reason = "clause" if strength >= 1 else "space"
        else:
            later = [position for position, _ in safe if position - start > limit or position - start < MIN_PIECE]
            position = min((value for value in later if value - start > limit), default=max(later, default=end))
            reason = "over_limit" if position - start > limit else "space"
        left, right = _strip_span(text, start, position)
        pieces.append((left, right, reason if right - left <= limit else "over_limit"))
        start, _ = _strip_span(text, position, end)
        if start >= end:
            return pieces
    pieces.append((start, end, pieces[-1][2] if pieces and pieces[-1][2] != "over_limit" else "clause" if pieces else "sentence"))
    return pieces


def semantic_units(text: str, max_chars: int = 220, *, language: str = "tr", protected: list[tuple[int, int]] | None = None) -> list[Unit]:
    if max_chars < 20:
        raise ValueError("max_chars en az 20 olmalı.")
    units: list[Unit] = []
    for paragraph, (p_start, p_end) in enumerate(_paragraph_spans(text)):
        for start, end in _dialogue_line_spans(text, p_start, p_end):  # her blok tek konuşmacı
            joined: list[tuple[int, int, str]] = []
            for left, right in _sentences(text, start, end, language):
                previous = joined[-1] if joined else None
                if previous and min(previous[1] - previous[0], right - left) < SHORT_CHARS and right - previous[0] <= min(max_chars, JOINED_CHARS):
                    joined[-1] = (previous[0], right, "joined")
                else:
                    joined.append((left, right, "sentence"))
            for left, right, reason in joined:
                for a, b, why in _split(text, left, right, max_chars, language, protected or []) if right - left > max_chars else [(left, right, reason)]:
                    units.append(Unit(Segment(len(units), paragraph, a, b, collapse_whitespace(text[a:b])), why))
    return units


def compare(text: str, max_chars: int = 220, *, language: str = "tr") -> dict:
    """Both segmentations side by side, for looking before choosing. Nothing is stored."""
    from voxforge.text.segment import segment_text

    classic, semantic = segment_text(text, max_chars), semantic_units(text, max_chars, language=language)
    same = {(item.start, item.end) for item in classic} & {(unit.segment.start, unit.segment.end) for unit in semantic}
    return {
        "version": SEMANTIC_VERSION, "max_chars": max_chars, "same": len(same),
        "classic": [{"text": item.text, "chars": len(item.text), "same": (item.start, item.end) in same} for item in classic],
        "semantic": [{"text": unit.segment.text, "chars": len(unit.segment.text), "same": (unit.segment.start, unit.segment.end) in same, "reason": unit.reason, "reason_text": REASONS[unit.reason]} for unit in semantic],
    }
