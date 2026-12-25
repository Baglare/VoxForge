"""Where is each silence? Boundary evidence for pauses (VF-025).

Before VF-025 a silence was judged by its length only, so a 420/550 ms gap in the middle
of a word passed (Whisper still wrote the full word: CER 0). Here every inner silence gets
a *position*: at a sentence end, at a clause, between two words or inside a word.

Two independent signs are needed before a mid-word gap becomes high confidence, because
Whisper word times are only accurate to about 0.1 s:

- the ASR word span covers the gap with speech on both sides, or the recogniser wrote one
  expected word as two pieces around the gap;
- the gap is *digital* silence (exact zeros: a splice, not a breath) or lies on a join the
  engine made on purpose.

Nothing here edits audio. When the position is unknown the advice is "regenerate or
listen", never "cut".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

CHECKED_PAUSE_SECONDS = 0.2  # daha kısa boşluklar patlamalı ünsüz kapanışı olabilir
WORD_GAP_SECONDS = 0.45  # noktalama olmayan iki kelime arasında olağandışı boşluk
WORD_GAP_CLEAR_SECONDS = 0.7
UNPLACED_PAUSE_SECONDS = 0.35  # konumu bilinmeyen boşluk ancak bu uzunluktan sonra raporlanır
SPEECH_BOTH_SIDES = 0.08  # boşluğun iki yanında, aynı kelimenin içinde kalan sesli süre
SPEECH_BOTH_SIDES_CLEAR = 0.14
SPILL_SECONDS = 0.2
PLAN_TOLERANCE = 0.12
DIGITAL_SHARE = 0.8  # boşluğun bu kadarı tam sıfır örnekse montaj sessizliği
SAFE_BOUNDARIES = ("sentence", "clause")
SENTENCE_MARKS = ".!?…"
CLAUSE_MARKS = ",;:—–"
CLOSERS = "\"'”’»)]"


def text_boundary(text: str) -> str:
    """Boundary type after a piece of text: ``sentence``, ``clause`` or ``word``."""
    stripped = text.rstrip().rstrip(CLOSERS)
    if stripped.endswith(tuple(SENTENCE_MARKS)):
        return "sentence"
    return "clause" if stripped.endswith(tuple(CLAUSE_MARKS)) else "word"


def planned_pauses(join: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Joins the engine made on purpose, with text boundary and time (see ``audio_join``)."""
    if not join:
        return []
    spans = join.get("spans") or []
    boundaries = join.get("boundaries") or []
    return [
        {"start": float(start), "end": float(end), "boundary": boundaries[index] if index < len(boundaries) else "unknown"}
        for index, (start, end) in enumerate(spans)
    ]


@dataclass
class PauseEvidence:
    start: float
    end: float
    boundary: str  # sentence | clause | word | mid_word | unknown
    certain: bool = False
    planned: str | None = None  # planlanan sınır türü; None = motor bilerek eklemedi
    digital: bool = False
    word: str | None = None  # mid_word: beklenen kelime
    before: str | None = None
    after: str | None = None
    signs: list[str] = field(default_factory=list)

    @property
    def seconds(self) -> float:
        return round(self.end - self.start, 3)

    def as_dict(self) -> dict[str, Any]:
        return {
            "start": round(self.start, 3), "end": round(self.end, 3), "seconds": self.seconds, "boundary": self.boundary,
            "certain": self.certain, "planned": self.planned, "digital_silence": self.digital, "word": self.word,
            "before": self.before, "after": self.after, "signs": self.signs,
        }


def _word_pieces(ops: Sequence[tuple[str, int | None, int | None]], ref: Sequence[Any], hyp: Sequence[Any]) -> dict[int, tuple[int, bool]]:
    """hyp index -> (ref index, starts that word) for equal words and for words written in pieces.

    "karşılaştı" heard as "karşı laştı" is one expected word in two pieces; the character
    offsets of the joined span tell which expected word each piece belongs to.
    """
    mapping: dict[int, tuple[int, bool]] = {}
    span: list[tuple[str, int | None, int | None]] = []

    def flush() -> None:
        refs = [r for _, r, _ in span if r is not None]
        hyps = [h for _, _, h in span if h is not None]
        if refs and hyps and "".join(ref[r].text for r in refs) == "".join(hyp[h].text for h in hyps):
            starts, offset = {}, 0
            for r in refs:
                starts[offset] = r
                offset += len(ref[r].text)
            offset, current = 0, refs[0]
            for h in hyps:
                begins = offset in starts
                current = starts.get(offset, next((starts[o] for o in sorted(starts, reverse=True) if o <= offset), current))
                mapping[h] = (current, begins)
                offset += len(hyp[h].text)
        elif len(refs) == len(hyps):  # farklı duyulan ama bire bir hizalı kelimeler
            mapping.update({h: (r, True) for r, h in zip(refs, hyps)})
        span.clear()

    for op in ops:
        if op[0] == "equal":
            flush()
            mapping[op[2]] = (op[1], True)
        else:
            span.append(op)
    flush()
    return mapping


def _speech(mask: Sequence[bool], frame: float, start: float, end: float) -> float:
    return sum(mask[max(0, int(start / frame)) : max(0, int(end / frame))]) * frame


def locate_pauses(
    pauses: Sequence[tuple[float, float]],
    digital: Sequence[bool],
    ref: Sequence[Any],
    hyp: Sequence[Any],
    ops: Sequence[tuple[str, int | None, int | None]],
    planned: Sequence[dict[str, Any]],
    mask: Sequence[bool],
    frame: float,
) -> list[PauseEvidence]:
    """Evidence for every silence of at least ``CHECKED_PAUSE_SECONDS``."""
    timed = bool(hyp) and all(token.start is not None and token.end is not None for token in hyp)
    mapping = _word_pieces(ops, ref, hyp) if timed else {}
    found = []
    for (start, end), is_digital in zip(pauses, digital):
        if end - start < CHECKED_PAUSE_SECONDS:
            continue
        plan = next((p for p in planned if p["start"] - PLAN_TOLERANCE <= (start + end) / 2 <= p["end"] + PLAN_TOLERANCE), None)
        item = PauseEvidence(start, end, "unknown", planned=plan["boundary"] if plan else None, digital=is_digital)
        if timed:
            _place(item, ref, hyp, mapping, mask, frame)
        elif plan and plan["boundary"] != "unknown":
            item.boundary = plan["boundary"]
        found.append(item)
    return found


def _place(item: PauseEvidence, ref: Sequence[Any], hyp: Sequence[Any], mapping: dict[int, tuple[int, bool]], mask: Sequence[bool], frame: float) -> None:
    middle = (item.start + item.end) / 2
    inside = next((i for i, t in enumerate(hyp) if t.start < item.start and t.end > item.end), None)
    if inside is not None:
        token = hyp[inside]
        before = _speech(mask, frame, token.start, item.start)
        after = _speech(mask, frame, item.end, token.end)
        side = min(before, after)
        # Whisper cümle/yan cümle sonundaki boşluğu komşu kelimenin süresine katabilir: orada kısa bir
        # taşma kelime ortası kanıtı sayılmaz.
        ref_index = mapping.get(inside, (None, True))[0]
        at_end = ref_index is not None and ref[ref_index].boundary in SAFE_BOUNDARIES and after < SPILL_SECONDS
        at_start = ref_index is not None and before < SPILL_SECONDS and (ref_index == 0 or ref[ref_index - 1].boundary in SAFE_BOUNDARIES)
        if side >= SPEECH_BOTH_SIDES and not at_end and not at_start:
            item.boundary, item.word = "mid_word", _expected_word(inside, ref, hyp, mapping)
            item.signs.append("asr_word_span")
            item.certain = side >= SPEECH_BOTH_SIDES_CLEAR
            return
    # Whisper sessizliği çoğu zaman komşu kelimeye katar; sınır, orta noktası boşluktan önce olan son kelimedir.
    left = max((i for i, t in enumerate(hyp) if (t.start + t.end) / 2 < middle), default=None)
    right = min((i for i, t in enumerate(hyp) if (t.start + t.end) / 2 >= middle), default=None)
    item.before = hyp[left].text if left is not None else None
    item.after = hyp[right].text if right is not None else None
    if left is None or right is None or left not in mapping or right not in mapping:
        return
    (left_ref, _), (right_ref, right_begins) = mapping[left], mapping[right]
    if left_ref == right_ref and not right_begins:
        item.boundary, item.word, item.certain = "mid_word", ref[left_ref].text, True
        item.signs.append("asr_split_word")
    elif right_ref == left_ref + 1:
        item.boundary, item.certain = ref[left_ref].boundary or "unknown", ref[left_ref].boundary is not None


def _expected_word(index: int, ref: Sequence[Any], hyp: Sequence[Any], mapping: dict[int, tuple[int, bool]]) -> str:
    return ref[mapping[index][0]].text if index in mapping else hyp[index].text
