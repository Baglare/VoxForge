"""Languages VoxForge can normalise and check (VF-025).

``auto`` is only a request to the recogniser ("detect it"); text normalisation always
needs a concrete language, so ``auto`` never silently picks the Turkish rules for an
English line: the caller resolves it from the detected language or the text itself.
"""

from __future__ import annotations

import re

LANGUAGES: dict[str, str] = {"tr": "Türkçe", "en": "İngilizce"}
DEFAULT_LANGUAGE = "tr"  # eski çağrıların davranışı
AUTO = "auto"
LANGUAGE_CHOICES = (*LANGUAGES, AUTO)

_TR_ONLY = re.compile(r"[çğışöüÇĞİŞÖÜ]")
_WORD = re.compile(r"[^\W\d_]+")
_TR_HINTS = frozenset("ve bir bu da de için ile çok ama gibi ne mi mı değil var yok ben sen biz siz şu o daha en".split())
_EN_HINTS = frozenset("the a an and of to in is are was you we they it that this for with not do does have has on at be".split())
_TR_VOWELS = frozenset("aeıioöuüâîûAEIİOÖUÜÂÎÛ")
_EN_VOWEL_GROUP = re.compile(r"[aeiouy]+", re.IGNORECASE)


class LanguageError(ValueError):
    """Unsupported language code (user-facing message)."""


def validate_language(value: str | None, *, allow_auto: bool = False) -> str:
    code = (value or DEFAULT_LANGUAGE).strip().lower()
    if code in LANGUAGES or (allow_auto and code == AUTO):
        return code
    choices = ", ".join(LANGUAGE_CHOICES if allow_auto else LANGUAGES)
    raise LanguageError(f"Desteklenmeyen dil: {value!r}. Seçenekler: {choices}.")


def guess_language(text: str) -> str | None:
    """Cheap text-side guess (letters + function words); ``None`` when the text gives no clue."""
    if _TR_ONLY.search(text or ""):
        return "tr"
    words = [word.lower() for word in _WORD.findall(text or "")]
    turkish = sum(word in _TR_HINTS for word in words)
    english = sum(word in _EN_HINTS for word in words)
    if turkish == english:
        return None
    return "tr" if turkish > english else "en"


def syllable_count(text: str, language: str = DEFAULT_LANGUAGE) -> int:
    """Turkish: exact (one vowel per syllable). English: vowel groups, an *estimate*."""
    if language != "en":
        return sum(1 for char in text if char in _TR_VOWELS)
    total = 0
    for word in _WORD.findall(text):
        count = len(_EN_VOWEL_GROUP.findall(word))
        if count > 1 and word.lower().endswith("e") and not word.lower().endswith(("le", "ee")):
            count -= 1  # sessiz son "e": "time" -> 1
        total += max(1, count)
    return total
