"""Conservative English spoken-text rules (VF-025), separate from the Turkish normaliser.

Same philosophy as ``normalize.py``: only unambiguous patterns are rewritten and every
change is a ``Transformation``. Left as written: ambiguous dates (``12/05/2024``), ordinals
(``3rd``), codes glued to letters (``A4``), leading-zero groups, versions (``1.2.3``).
"""

from __future__ import annotations

import re

EN_NORMALIZER_VERSION = "en-1"

ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
    "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen",
]
TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
SCALES = [(10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (10**3, "thousand")]
MAX_NUMBER = 10**15 - 1
CURRENCIES = {
    "$": (("dollar", "dollars"), ("cent", "cents")),
    "£": (("pound", "pounds"), ("penny", "pence")),
    "€": (("euro", "euros"), ("cent", "cents")),
}

_NUM = r"\d{1,3}(?:,\d{3})+|\d+"
_TIME = re.compile(r"(?<![\w.,:])([01]?\d|2[0-3]):([0-5]\d)(?![\w:])(?![.,]\d)")
_MONEY = re.compile(rf"([$£€])\s?({_NUM})(?:\.(\d{{2}}))?(?![\w])(?![.,]\d)")
_PERCENT = re.compile(rf"(?<![\w.,])({_NUM})(?:\.(\d+))?\s?%(?!\w)")
_NUMBER = re.compile(rf"(?<![\w.,:/%$£€-])({_NUM})(?:\.(\d+))?(?![\w])(?![.,:/]\d)(?!\s?%)")
_DIGIT_BEFORE = re.compile(r"\d[ -]$")
_DIGIT_AFTER = re.compile(r"^[ -]\d")


def _below_thousand(value: int) -> str:
    hundreds, rest = divmod(value, 100)
    words = [ONES[hundreds], "hundred"] if hundreds else []
    if rest >= 20:
        tens, ones = divmod(rest, 10)
        words.append(TENS[tens] + (f"-{ONES[ones]}" if ones else ""))
    elif rest:
        words.append(ONES[rest])
    return " ".join(words)


def number_to_words_en(value: int) -> str:
    if value < 0 or value > MAX_NUMBER:
        raise ValueError(f"Unsupported number: {value}")
    if value == 0:
        return ONES[0]
    words = []
    for scale, name in SCALES:
        count, value = divmod(value, scale)
        if count:
            words += [_below_thousand(count), name]
    if value:
        words.append(_below_thousand(value))
    return " ".join(words)


def _integer(text: str) -> int | None:
    plain = text.replace(",", "")
    if len(plain) > 1 and plain.startswith("0"):
        return None
    value = int(plain)
    return value if value <= MAX_NUMBER else None


def _spoken_number(integer_text: str, fraction: str | None) -> str | None:
    value = _integer(integer_text)
    if value is None:
        return None
    words = number_to_words_en(value)
    if fraction:
        words += " point " + " ".join(ONES[int(digit)] for digit in fraction)
    return words


def add_english_rules(collector) -> None:
    """Fill a ``normalize._Collector`` (lexicon entries are already in it and win)."""
    text = collector.text
    for match in _TIME.finditer(text):
        hour, minute = int(match.group(1)), int(match.group(2))
        spoken = ONES[hour] if hour < 20 else number_to_words_en(hour)
        if minute:
            spoken += " " + (f"oh {ONES[minute]}" if minute < 10 else number_to_words_en(minute))
        else:
            spoken += " o'clock" if 1 <= hour <= 12 else " hundred hours"
        collector.add(match.start(), match.end(), spoken, "time", keep_suffix=False)
    for match in _MONEY.finditer(text):
        amount = _integer(match.group(2))
        if amount is None:
            continue
        major, minor = CURRENCIES[match.group(1)]
        spoken = f"{number_to_words_en(amount)} {major[amount != 1]}"
        cents = int(match.group(3) or 0)
        if cents:
            spoken += f" and {number_to_words_en(cents)} {minor[cents != 1]}"
        collector.add(match.start(), match.end(), spoken, "money", keep_suffix=False)
    for match in _PERCENT.finditer(text):
        words = _spoken_number(match.group(1), match.group(2))
        if words:
            collector.add(match.start(), match.end(), words + " percent", "percent", keep_suffix=False)
    for match in _NUMBER.finditer(text):
        start, end = match.span()
        if _DIGIT_BEFORE.search(text[:start]) or _DIGIT_AFTER.match(text[end:]):
            continue
        words = _spoken_number(match.group(1), match.group(2))
        if words:
            collector.add(start, end, words, "number")
