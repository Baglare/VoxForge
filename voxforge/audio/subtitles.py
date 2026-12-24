"""SRT and WebVTT: strict writing, tolerant reading (VF-027/VF-029)."""

from __future__ import annotations

import re
from typing import Any, Iterable

_TIME = r"(?:(\d{1,3}):)?(\d{1,2}):(\d{2})[,.](\d{1,3})"
_CUE = re.compile(rf"^\s*{_TIME}\s*-->\s*{_TIME}(?:\s+.*)?$")
MAX_CUES = 20_000


def stamp(ms: int, separator: str) -> str:
    hours, rest = divmod(int(ms), 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"


def write_srt(cues: Iterable[dict[str, Any]]) -> str:
    return "\n".join(
        f"{number}\n{stamp(cue['start_ms'], ',')} --> {stamp(cue['end_ms'], ',')}\n{_text(cue)}\n" for number, cue in enumerate(cues, start=1)
    )


def write_vtt(cues: Iterable[dict[str, Any]]) -> str:
    body = (
        f"{stamp(cue['start_ms'], '.')} --> {stamp(cue['end_ms'], '.')}\n"
        + _text(cue).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;") + "\n" for cue in cues
    )
    return "WEBVTT\n\n" + "\n".join(body)


def _text(cue: dict[str, Any]) -> str:
    """No blank line inside a cue and no fake arrow, so the text cannot start a new cue."""
    text = " ".join(str(cue["text"]).replace("-->", "→").split())
    return f"{cue['speaker']}: {text}" if cue.get("speaker") else text


def _ms(groups: tuple[str | None, ...]) -> int:
    hours, minutes, seconds, millis = groups
    if int(minutes) > 59 or int(seconds) > 59:
        raise ValueError("Altyazı saati geçersiz.")
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int((millis or "0").ljust(3, "0"))


def read_subtitles(data: bytes) -> tuple[list[dict[str, Any]], list[str]]:
    """``(cues, warnings)`` from SRT or VTT. Broken cues are reported, never silently repaired."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("Altyazı dosyası UTF-8 olmalı.") from exc
    cues, warnings = [], []
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    index = 0
    while index < len(lines):
        match = _CUE.match(lines[index])
        number = index + 1
        index += 1
        if not match:
            continue
        body = []
        while index < len(lines) and lines[index].strip():
            body.append(lines[index].strip())
            index += 1
        content = re.sub(r"</?[a-zA-Z][^>]{0,80}>|\{\\[^}]{0,80}\}", "", " ".join(body)).strip()
        content = content.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
        try:
            start, end = _ms(match.groups()[:4]), _ms(match.groups()[4:])
        except ValueError:
            warnings.append(f"Satır {number}: zaman okunamadı, atlandı.")
            continue
        if end <= start:
            warnings.append(f"Satır {number}: bitiş başlangıçtan önce, atlandı.")
        elif not content:
            warnings.append(f"Satır {number}: metin boş, atlandı.")
        else:
            cues.append({"start_ms": start, "end_ms": end, "text": content})
    if not cues:
        raise ValueError("Dosyada okunabilir altyazı yok.")
    if len(cues) > MAX_CUES:
        raise ValueError(f"En fazla {MAX_CUES} altyazı okunur.")
    if any(a["start_ms"] > b["start_ms"] for a, b in zip(cues, cues[1:])):
        warnings.append("Altyazılar zaman sırasında değildi; sıralandı.")
        cues.sort(key=lambda cue: cue["start_ms"])
    return cues, warnings
