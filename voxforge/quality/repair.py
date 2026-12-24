"""Safe smoothing of pauses whose text boundary is known (VF-025).

Only silence that the checker placed at a sentence or clause boundary is touched, and only
the non-speech frames of it: speech samples stay bit-identical. Gaps inside a word or with an
unknown position are listed as "regenerate"/"listen" instead. The raw WAV is never written.
"""

from __future__ import annotations

import os
import wave
from pathlib import Path
from typing import Any

from voxforge.playground.audio_join import Part, read_part
from voxforge.quality.pauses import SAFE_BOUNDARIES

EDGE_SECONDS = 0.01  # konuşma ile sessizlik arasındaki geçiş (yalnız sessiz karelerde)


def repair_plan(report: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    plan: dict[str, list[dict[str, Any]]] = {"smooth": [], "regenerate": [], "listen": []}
    for pause in report.get("pauses") or []:
        if pause["boundary"] in SAFE_BOUNDARIES and pause["certain"]:
            plan["smooth"].append(pause)
        elif pause["boundary"] == "mid_word":
            plan["regenerate"].append(pause)
        elif pause["planned"] is None:
            plan["listen"].append(pause)
    return plan


def render_smoothed(source: Path, target: Path, report: dict[str, Any], max_pause: float | None = None) -> dict[str, Any]:
    """Write a derivative with ramps inside safe pauses, optionally shortening long safe ones."""
    source, target = Path(source), Path(target)
    if target.resolve() == source.resolve():
        raise ValueError("Ham ses dosyasının üstüne yazılmaz.")
    if max_pause is not None and not 0.1 <= max_pause <= 5:
        raise ValueError("En uzun duraklama 0,1-5 sn arasında olmalı.")
    part = read_part(source)
    data, channels, rate = part.samples, part.channels, part.rate
    edge = int(EDGE_SECONDS * rate)
    removed = 0.0
    applied = []
    for pause in sorted(repair_plan(report)["smooth"], key=lambda item: item["start"], reverse=True):
        start, end = int(pause["start"] * rate), min(int(pause["end"] * rate), len(data) // channels)
        if end - start <= 2 * edge:
            continue
        for index in range(edge):
            for channel in range(channels):
                head, tail = (start + index) * channels + channel, (end - 1 - index) * channels + channel
                data[head] = int(data[head] * (1 - index / edge))
                data[tail] = int(data[tail] * (1 - index / edge))
        if max_pause is not None and (end - start) / rate > max_pause:
            keep = max(2 * edge, int(max_pause * rate))
            cut = (end - start) - keep
            middle = start + keep // 2
            del data[middle * channels : (middle + cut) * channels]
            removed += cut / rate
        applied.append({"start": pause["start"], "end": pause["end"], "boundary": pause["boundary"]})
    _write(Part(data, channels, rate), target)
    return {"source": str(source), "output": str(target), "smoothed": applied[::-1], "removed_seconds": round(removed, 3)}


def _write(part: Part, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".partial")
    with wave.open(str(temporary), "wb") as handle:
        handle.setnchannels(part.channels)
        handle.setsampwidth(2)
        handle.setframerate(part.rate)
        handle.writeframes(part.samples.tobytes())
    os.replace(temporary, target)
