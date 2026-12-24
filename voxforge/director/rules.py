"""Deterministic reading of a novel paragraph: who speaks where, and why we think so.

No model is involved and the UI must not call this AI. The rules prefer silence over a wrong
name: a speaker is set only from an explicit label or a speech tag that names somebody
("dedi Mira", "said Mira"). Everything else stays open, with candidates when there are any.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from voxforge.director.schema import NARRATOR
from voxforge.text.dialogue import speaker_label

ASSIGN = 0.7  # bu güvenin altındaki ad yalnız adaydır
QUOTES = {"“": "”", "«": "»", "„": "“", '"': '"'}
_NAME = r"[A-ZÇĞİÖŞÜ][a-zçğıöşü]+(?:\s+[A-ZÇĞİÖŞÜ][a-zçğıöşü]+){0,2}"
_AFTER_NAME = r"(?![\w'’])"  # "Mira'ya" konuşanı değil, seslenileni gösterir
_SAY = {
    "tr": (
        "dedi|sordu|bağırdı|haykırdı|fısıldadı|mırıldandı|homurdandı|ekledi|yanıtladı|cevapladı|seslendi|söylendi|inledi"
        "|cevap verdi|yanıt verdi|karşılık verdi|devam etti|itiraz etti|uyardı"
    ),
    "en": "said|asked|whispered|shouted|yelled|cried|replied|answered|muttered|murmured|added|called|warned|insisted|continued",
}
_THINK = {"tr": r"düşündü|geçirdi (?:içinden|aklından)|içinden geçirdi", "en": "thought|wondered"}
_DELIVERY = {
    "fısılda": "whisper", "whisper": "whisper", "mırılda": "mutter", "homurda": "mutter", "mutter": "mutter", "murmur": "mutter",
    "bağır": "shout", "haykır": "shout", "shout": "shout", "yell": "shout",
}
_EMOTION = {
    r"öfke(?:yle|li)|kızgın|sinirl[ei]|angr(?:y|ily)|furious": ("anger", 2),
    r"korku(?:yla|lu)|ürkek|dehşet|afraid|fearful|terrified": ("fear", 2),
    r"üzgün|hüzün(?:le|lü)|ağlayarak|ağlamaklı|sad(?:ly)?|tearful": ("sadness", 2),
    r"sevinç(?:le|li)|neşe(?:yle|li)|gülerek|gülümseyerek|happily|cheerful|laughing": ("joy", 2),
    r"şaşkın(?:lıkla)?|hayretle|surprised|astonished": ("surprise", 2),
    r"gergin|tedirgin|telaşla|nervous(?:ly)?|tense": ("tension", 2),
    r"sakin(?:ce)?|soğukkanlılıkla|calm(?:ly)?": ("calm", 1),
    r"alay(?:la|cı)|iğneleyerek|mocking(?:ly)?|sarcastic": ("irony", 2),
}
_TEMPO = {r"hızla|aceleyle|soluk soluğa|quickly|hurriedly|breathless": "fast", r"yavaşça|ağır ağır|tane tane|slowly": "slow"}
_WORDS = {
    "tr": frozenset("ve bir bu da de için ne ama ben sen çok var yok mı mi değil gibi daha ile o şey kadar sonra her".split()),
    "en": frozenset("the and is are you to of in it i that was for not with this have be on my what do we he she will".split()),
}
_NOT_NAMES = frozenset(
    "sonra ardından kimse herkes biri hepsi bir bu şu o ve ama fakat belki evet hayır the then nobody everyone he she they it and but someone".split()
)


@dataclass
class Span:
    """A stretch of one paragraph; offsets are into the paragraph text."""

    start: int
    end: int
    kind: str = "narration"
    speaker: str | None = NARRATOR
    candidates: list[str] = field(default_factory=list)
    confidence: float = 0.9
    reason: str = "Tırnak veya konuşma işareti yok."
    cue: str = ""  # konuşmanın yanındaki etiket cümlesi
    label_end: int = 0


def guess_language(text: str) -> str | None:
    """``tr``/``en`` only when function words agree clearly; short or mixed text gives ``None``."""
    words = re.findall(r"[^\W\d_]+", text.replace("I", "i").replace("İ", "i").lower())
    score = {language: sum(word in known for word in words) for language, known in _WORDS.items()}
    if re.search(r"[çğışöü]", text.lower()):
        score["tr"] += 2
    best, other = sorted(score, key=score.get, reverse=True)
    return best if score[best] >= 2 and score[best] >= 3 * score[other] else None


class _Names:
    def __init__(self, known: dict[str, list[str]]) -> None:
        self.aliases = {alias.casefold(): name for name, values in known.items() for alias in (name, *values) if alias.strip()}
        options = "|".join(re.escape(alias) for alias in sorted(self.aliases, key=len, reverse=True))
        self.known = re.compile(rf"(?:{options}){_AFTER_NAME}", re.IGNORECASE) if options else None

    def at_start(self, text: str) -> tuple[str, bool] | None:
        """``(name, is_known)`` when ``text`` begins with a character's name."""
        if self.known and (match := self.known.match(text)):
            return self.aliases[match.group().casefold()], True
        match = re.match(rf"{_NAME}{_AFTER_NAME}", text)
        if not match or match.group().split()[0].casefold() in _NOT_NAMES:
            return None
        return match.group(), False


def _quotes(text: str) -> list[tuple[int, int, bool]]:
    """Outermost quotations as ``(start, end, closed)``; quotes inside them stay part of the speech."""
    found, index = [], 0
    while index < len(text):
        closing = QUOTES.get(text[index])
        if closing is None:
            index += 1
            continue
        depth, position, opening = 1, index + 1, text[index]
        while position < len(text) and depth:
            if text[position] == closing:
                depth -= 1
            elif text[position] == opening:
                depth += 1
            position += 1
        found.append((index, position, depth == 0))
        index = position
    return found


def _tag(outside: str, names: _Names) -> tuple[str, str | None, float, str, int] | None:
    """``(kind, name, confidence, reason, length)`` from the text right after a speech."""
    lead = re.match(r"[\s,.;…—–-]*", outside).end()
    rest = outside[lead:]
    clause = re.match(r"[^.!?…:]*[.!?…:]?", rest).group()
    length = lead + len(clause)
    for language in ("tr", "en"):
        for kind, verbs in (("dialogue", _SAY[language]), ("thought", _THINK[language])):
            for match in re.finditer(rf"\b(?:{verbs})\b", clause):
                before, after = clause[: match.start()].strip(), clause[match.end() :].lstrip()
                verb = match.group()
                if (found := names.at_start(after)) is not None:
                    return kind, found[0], 0.9 if found[1] else 0.75, f"“{verb} {found[0]}” etiketi", length
                if len(before.split()) <= 6 and (found := names.at_start(before)) is not None:
                    name, known = found
                    return kind, name, 0.9 if known else 0.5, f"“{name} … {verb}” etiketi", length
                if len(before.split()) <= 6:
                    return kind, None, 0.3, f"“{verb}” etiketi var ama adlı bir özne yok.", length
    return None


def _lead_in(outside: str, names: _Names) -> tuple[str | None, float, str] | None:
    """A name introducing the speech: ``Mira başını kaldırdı: “…”``."""
    sentence = re.split(r"(?<=[.!?…])\s+", outside.rstrip())[-1]
    if not sentence.endswith((":", ",")):
        return None
    found = names.at_start(sentence.lstrip())
    spoken = re.search(rf"\b(?:{_SAY['tr']}|{_SAY['en']})\b", sentence)
    if found is None or not (spoken or sentence.endswith(":")):
        return None
    name, known = found
    return name, (0.9 if spoken else 0.75) if known else (0.75 if spoken else 0.5), f"Konuşmadan önce “{name}” özne."


def _is_citation(text: str, start: int, end: int) -> bool:
    """``“Gece Treni” adlı kitap`` is a title, not somebody speaking."""
    inner = text[start + 1 : end - 1].strip()
    following = text[end:].lstrip()
    if re.match(r"(?:adlı|isimli|başlıklı|denilen|denen|yazan|yazılı|yazıyordu|yazılıydı|kelimesi|sözcüğü|sözü|was written|sign)\b", following):
        return True
    return bool(text[:start].strip()) and not inner.endswith((".", ",", "!", "?", "…", "...")) and len(inner.split()) <= 4 and not text[:start].rstrip().endswith((":", ","))


def read_paragraph(text: str, names: _Names) -> list[Span]:
    labelled = speaker_label(text)
    if labelled:
        name, _ = labelled
        found = names.at_start(name + " ")
        known = bool(found and found[1])
        colon = text.index(":") + 1
        colon += len(text[colon:]) - len(text[colon:].lstrip())
        return [Span(0, len(text), "dialogue", found[0] if known else name, [], 0.95 if known else 0.8, "Satır “Ad:” ile başlıyor.", label_end=colon)]
    dash = re.match(r"\s*[—–-]\s+(?=\S)", text)
    if dash:
        return _read_dash(text, dash.end(), names)
    spans: list[Span] = []
    cursor = 0
    quotes = _quotes(text)
    for number, (start, end, closed) in enumerate(quotes):
        if _is_citation(text, start, end):
            continue
        if start > cursor:
            spans.append(Span(cursor, start))
        following = quotes[number + 1][0] if number + 1 < len(quotes) else len(text)
        tag = _tag(text[end:following], names)
        lead = _lead_in(text[cursor:start], names) if tag is None or tag[1] is None else None
        if lead and (tag is None or lead[1] > tag[2]):
            kind, name, confidence, reason, cue = tag[0] if tag else "dialogue", *lead, text[cursor:start]
        elif tag:
            kind, name, confidence, reason, cue = *tag[:4], text[end : end + tag[4]]
        else:
            kind, name, confidence, reason, cue = "dialogue", None, 0.3, "Tırnak içinde; konuşan belirtilmemiş.", ""
        if not closed:
            confidence, reason = min(confidence, 0.5), reason + " Tırnak kapanmıyor."
        spans.append(_speech(start, end, kind, name, confidence, reason, cue))
        cursor = end
    if not spans:
        return _read_thought(text, names)
    if cursor < len(text):
        spans.append(Span(cursor, len(text)))
    _share_speaker(spans)
    return spans


def _speech(start: int, end: int, kind: str, name: str | None, confidence: float, reason: str, cue: str) -> Span:
    sure = name is not None and confidence >= ASSIGN
    return Span(start, end, kind, name if sure else None, [] if sure or name is None else [name], confidence, reason, cue)


def _read_dash(text: str, start: int, names: _Names) -> list[Span]:
    """``— Bekle, dedi Mira. Ben de geliyorum.`` The tag clause is narration, the rest is speech."""
    verbs = "|".join((_SAY["tr"], _SAY["en"], _THINK["tr"], _THINK["en"]))
    for cut in re.finditer(r"[,.!?…]\s+|\s[—–-]\s", text[start:]):
        position = start + cut.end()
        clause = re.match(r"[^.!?…]*", text[position:]).group()
        if len(clause.split()) > 9 or not re.match(rf"(?:diye\s+)?(?:\w+\s+){{0,3}}?(?:{verbs})\b|{_NAME}\s+(?:\w+\s+){{0,3}}?(?:{verbs})\b", clause):
            continue
        tag = _tag(text[position:], names)
        if tag is None:
            continue
        end = min(len(text), position + tag[4])
        speech = _speech(0, position, *tag[:4], text[position:end])
        spans = [speech, Span(position, end)]
        if text[end:].strip():
            spans.append(Span(end, len(text), speech.kind, speech.speaker, list(speech.candidates), min(speech.confidence, 0.8), "Aynı konuşma satırının devamı.", speech.cue))
        elif end < len(text):
            spans[-1].end = len(text)
        return spans
    return [Span(0, len(text), "dialogue", None, [], 0.3, "Konuşma çizgisi var; konuşan belirtilmemiş.")]


def _read_thought(text: str, names: _Names) -> list[Span]:
    """Unquoted inner voice: ``Geç kaldım, diye düşündü Mira.``"""
    match = re.search(rf",\s+(?=(?:diye\s+(?:{_THINK['tr']})|{_NAME}\s+(?:{_THINK['en']})|(?:{_THINK['en']})\s+{_NAME})\b)", text)
    tag = _tag(text[match.end() :], names) if match else None
    if not match or tag is None or tag[0] != "thought":
        return [Span(0, len(text))]
    start = max((m.end() for m in re.finditer(r"[.!?…]\s+", text[: match.start()])), default=0)
    spans = [Span(0, start)] if start else []
    return [*spans, _speech(start, match.end(), *tag[:4], text[match.end() :]), Span(match.end(), len(text))]


def _share_speaker(spans: list[Span]) -> None:
    """Untagged speech in a paragraph belongs to its only named speaker, if there is exactly one."""
    speeches = [span for span in spans if span.kind != "narration"]
    named = {span.speaker for span in speeches if span.speaker}
    if len(named) != 1 or any(span.candidates for span in speeches):
        return
    name = named.pop()
    for span in speeches:
        if span.speaker is None and not span.cue:
            span.speaker, span.confidence, span.reason = name, 0.8, f"Aynı paragrafta tek konuşan “{name}”."


def _lookup(patterns: dict[str, Any], text: str) -> Any:
    return next((value for pattern, value in patterns.items() if re.search(rf"(?<!\w)(?:{pattern})(?!\w)", text, re.IGNORECASE)), None)


def analyse(lines: Iterable[dict[str, Any]], known: dict[str, list[str]], project_language: str) -> dict[int, dict[str, Any]]:
    """Plan entries by segment id. ``lines`` are ordered Studio segments; ``known`` maps names to aliases."""
    names = _Names(known)
    groups: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for line in lines:
        groups.setdefault((line["chapter_id"], line["paragraph"]), []).append(line)
    result: dict[int, dict[str, Any]] = {}
    recent: list[str] = []
    chapter = None
    for (chapter_id, _), group in groups.items():
        if chapter_id != chapter:
            chapter, recent = chapter_id, []
        joiners = ["" if line["source_text"][-1:].isspace() else " " for line in group]
        text = "".join(line["source_text"] + joiner for line, joiner in zip(group, joiners)).rstrip()
        spans = read_paragraph(text, names)
        for span in spans:
            if span.kind == "narration":
                continue
            if span.speaker is None and not span.candidates and len(set(recent[-2:])) == 2:
                span.candidates = [recent[-2]]  # sırayla konuşma yalnız ipucudur, atama değildir
                span.reason += " Sıraya göre aday var."
            if span.speaker and recent[-1:] != [span.speaker]:
                recent.append(span.speaker)
        offset = 0
        for line, joiner in zip(group, joiners):
            result[line["id"]] = _entry(line["source_text"], offset, spans, line.get("language") or project_language)
            offset += len(line["source_text"]) + len(joiner)
    return result


def _entry(text: str, offset: int, spans: list[Span], language: str) -> dict[str, Any]:
    pieces = []
    for span in spans:
        start, end = max(0, span.start - offset), min(len(text), span.end - offset)
        if start < end:
            pieces.append((start, end, span))
    spoken = [piece for piece in pieces if re.search(r"\w", text[piece[0] : piece[1]])] or pieces
    main = next((span for _, _, span in spoken if span.kind != "narration"), spoken[0][2] if spoken else Span(0, 0))
    kinds = {span.kind for _, _, span in spoken}
    speakers = {span.speaker for _, _, span in spoken if span.kind != "narration"}
    mixed = len(kinds) > 1 or len(speakers) > 1
    entry: dict[str, Any] = {
        "kind": "mixed" if mixed else main.kind, "speaker": main.speaker if len(speakers) < 2 else None, "candidates": main.candidates,
        "confidence": main.confidence, "reason": main.reason + (" Satırda konuşma ve anlatı birlikte." if mixed else ""),
        "label_end": max(0, main.label_end - offset) if main.label_end else 0,
    }
    if mixed:  # boşluk ve noktalama önceki parçada kalır; parçalar metnin tamamını kaplar
        cuts: list[list[Any]] = []
        for start, end, span in spoken:
            if cuts and cuts[-1][2] == span.kind:
                cuts[-1][1] = end
            else:
                cuts.append([start, end, span.kind])
        for left, right in zip(cuts, cuts[1:]):
            lead = re.match(r"[\s,.;!?…]*", text[right[0] : right[1]]).end() if left[2] != "narration" else 0
            left[1] = right[0] = right[0] + (lead if lead < right[1] - right[0] else 0)
        cuts[0][0], cuts[-1][1] = 0, len(text)
        entry["pieces"] = cuts
    guess = guess_language(text[entry["label_end"] :])
    if guess and guess != language:
        entry["language"] = guess
        entry["reason"] += f" Metin {'İngilizce' if guess == 'en' else 'Türkçe'} görünüyor."
    if main.kind != "narration":
        cue = main.cue
        entry["delivery"] = next((value for stem, value in _DELIVERY.items() if stem in cue.lower()), "normal")
        entry["tempo"] = _lookup(_TEMPO, cue) or "normal"
        if feeling := _lookup(_EMOTION, cue):
            entry["emotion"], entry["intensity"] = feeling
    stripped = text.rstrip(" \"”»'’")
    if stripped.endswith(("…", "...")):
        entry["pause_after_ms"] = 700
    entry["emphasis"] = [
        [match.start(1), match.end(1)] for match in re.finditer(r"(?<!\w)[*_](\w[^*_\n]{0,60})[*_](?!\w)", text)
    ] or [[match.start(), match.end()] for match in re.finditer(r"(?<!\w)[A-ZÇĞİÖŞÜ]{4,}(?!\w)", text)]
    return entry


def known_names(names: dict[str, list[str]]) -> _Names:
    return _Names(names)
