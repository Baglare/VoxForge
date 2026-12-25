"""Candidate readings for a difficult word (VF-033 E).

VoxCPM2 and the other installed models read plain text; none takes phoneme input here. So a
candidate is always a *spelling*, and which one sounds right is decided by listening.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

from voxforge.text.languages import guess_language
from voxforge.text.normalize import LexiconEntry, normalize_text

TR_LETTERS = dict(zip("abcçdefgğhıijklmnoöprsştuüvyzqwx", "a be ce çe de e fe ge yumuşak_ge he ı i je ke le me ne o ö pe re se şe te u ü ve ye ze kü çift_ve iks".split()))
EN_LETTERS_IN_TR = dict(zip("abcdefghijklmnopqrstuvwxyz", "ey bi si di i ef ci eyç ay cey key el em en o pi kyu ar es ti yu vi dabılyu eks vay zi".split()))
EN_LETTERS = dict(zip("abcdefghijklmnopqrstuvwxyz", "ay bee see dee ee eff jee aitch eye jay kay el em en oh pee cue ar ess tee you vee double-you ex why zee".split()))
# İngilizce yazımın Türkçe okunuşa kabaca karşılığı; uzun kalıp önce denenir
_RESPELL = (
    ("tion", "şın"), ("sion", "jın"), ("ough", "o"), ("augh", "o"), ("igh", "ay"), ("eigh", "ey"), ("tch", "ç"), ("sch", "ş"), ("sh", "ş"), ("ch", "ç"), ("ph", "f"), ("th", "t"), ("wh", "v"), ("ck", "k"), ("qu", "kv"),
    ("ee", "i"), ("ea", "i"), ("oo", "u"), ("ou", "au"), ("ow", "ov"), ("ai", "ey"), ("ay", "ey"), ("oa", "o"), ("aw", "o"), ("w", "v"), ("x", "ks"), ("q", "k"), ("ce", "s"), ("ci", "si"), ("cy", "si"), ("c", "k"), ("j", "c"),
)
_FOREIGN = re.compile(r"[qwx]|sh|ch|th|ph|ck|ee|oo|tion|igh|(?<![aeıioöuü])y(?![aeıioöuü])", re.IGNORECASE)
_VOWELS = "aeıioöuüAEIİOÖUÜ"


def syllables_tr(word: str) -> list[str]:
    """Turkish hyphenation: a consonant goes with the vowel after it."""
    parts, start = [], 0
    vowels = [index for index, char in enumerate(word) if char in _VOWELS]
    for left, right in zip(vowels, vowels[1:]):
        cut = right if right - left == 1 else right - 1
        parts.append(word[start:cut])
        start = cut
    return [*parts, word[start:]]


def respell_for_turkish(word: str) -> str:
    lowered, result, index = word.lower(), "", 0
    while index < len(lowered):
        for pattern, sound in _RESPELL:
            if lowered.startswith(pattern, index):
                result, index = result + sound, index + len(pattern)
                break
        else:
            result, index = result + lowered[index], index + 1
    result = re.sub(r"(.)\1", r"\1", result)
    if lowered.endswith("e") and result.endswith("e") and sum(char in _VOWELS for char in result) > 1:
        result = result[:-1]  # sondaki sessiz e
    result = re.sub(r"y$", "i", result)
    return result.capitalize() if word[:1].isupper() else result


def candidates(word: str, language: str) -> list[dict[str, str]]:
    """Two or three different spellings to compare, the first being the word as written."""
    word = " ".join((word or "").split())
    if not word or len(word) > 60:
        raise ValueError("Sözcük 1–60 karakter olmalı.")
    found = [{"spoken": word, "how": "Yazıldığı gibi"}]
    letters = re.sub(r"[^\w]", "", word)

    def add(spoken: str, how: str) -> None:
        spoken = " ".join(spoken.split())
        if spoken and spoken.casefold() not in {item["spoken"].casefold() for item in found} and len(found) < 3:
            found.append({"spoken": spoken, "how": how})

    if any(char.isdigit() for char in word):
        add(normalize_text(word, (), language).spoken, "Sayı ve tarih kuralı")
        add(" ".join(normalize_text(part, (), language).spoken for part in re.findall(r"\d|[^\W\d_]+", word)), "Rakam rakam")
    elif letters.isupper() and 2 <= len(letters) <= 5:
        spelled = letters.replace("İ", "i").lower()
        if language == "tr":
            add(" ".join(TR_LETTERS.get(char, char).replace("_", " ") for char in spelled), "Türkçe harf adlarıyla")
            add(" ".join(EN_LETTERS_IN_TR.get(char, char) for char in spelled), "İngilizce harf adlarıyla")
        else:
            add(" ".join(EN_LETTERS.get(char, char) for char in spelled), "Harf harf")
        add(letters.capitalize(), "Sözcük gibi")
    elif language == "tr":
        if _FOREIGN.search(word) or guess_language(word) == "en":
            add(" ".join(respell_for_turkish(part) for part in word.split()), "Türkçe okunuşa yakın yazım")
        base = found[-1]["spoken"]
        add(" ".join("-".join(syllables_tr(part)) for part in base.split()), "Hecelere ayrılmış")
    else:
        turkish = str.maketrans({"ç": "ch", "ş": "sh", "ğ": "", "ı": "uh", "ö": "oe", "ü": "ue", "Ç": "Ch", "Ş": "Sh", "İ": "I", "Ö": "Oe", "Ü": "Ue"})
        add(word.translate(turkish), "İngilizce okunuşa yakın yazım")
        add(" ".join("-".join(syllables_tr(part)) for part in word.translate(turkish).split()), "Hecelere ayrılmış")
    return found


def conflicts(entries: Iterable[LexiconEntry]) -> list[dict[str, Any]]:
    """Entries that compete for the same text, and which one wins."""
    items, found = list(entries), []
    for index, one in enumerate(items):
        for other in items[index + 1 :]:
            if one.language and other.language and one.language != other.language or one.voice and other.voice and one.voice != other.voice:
                continue
            same = one.word == other.word if one.case_sensitive and other.case_sensitive else one.word.casefold() == other.word.casefold()
            if same and one.spoken != other.spoken:
                winner = min((one, other), key=lambda item: (not item.voice, not item.language, not item.case_sensitive))
                found.append({"words": [one.word, other.word], "winner": winner.spoken, "why": "Aynı sözcük iki kapsamda; dar kapsam (ses, sonra dil) kazanır."})
            elif not same and (one.pattern().search(other.word) or other.pattern().search(one.word)):
                longer = max((one, other), key=lambda item: len(item.word))
                found.append({"words": [one.word, other.word], "winner": longer.spoken, "why": "Biri diğerinin içinde geçiyor; uzun olan önce uygulanır."})
    return found
