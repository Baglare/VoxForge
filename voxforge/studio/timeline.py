"""Non-destructive edit list for a Studio project (VF-029).

Takes are only read. Everything the user changes is a small JSON value under a key, and
``compile_clips`` turns project + edits into absolute clip positions at 48 kHz. Preview, export
and subtitles all start from that same list, so they cannot disagree.

``master:all`` is the finishing chain of every voice clip. Keys: ``mix:<segment>`` (gain, pause; shared with the older Studio editor), ``clip:<segment>``
(pan, fades, cuts, inserted silence), ``track:<voice>`` / ``track:media``, ``slot:<segment>``
(dubbing time and tempo) and ``media:<name>`` (a placed copy of the user's own audio).
"""

from __future__ import annotations

import json
import math
import re
import shutil
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable

import numpy as np

from voxforge.audio.effects import RATE, read_mono, to_rate
from voxforge.audio.mastering import MASTERS
from voxforge.runs import utc_now_iso
from voxforge.studio.project import StudioProject, file_sha256

NARRATOR_TRACK = "narrator"
MEDIA_TRACK = "media"
MASTER_KEY = "master:all"
TEMPO_RANGE = (0.85, 1.15)
PEAKS_PER_SECOND = 100
_NUMBERS: dict[str, dict[str, tuple[float, float, float | None]]] = {
    "mix": {"gain_db": (-24, 12, 0.0), "pause_s": (0, 5, None)},
    "clip": {"pan": (-1, 1, 0.0), "fade_in_ms": (0, 5000, 0), "fade_out_ms": (0, 5000, 0)},
    "track": {"gain_db": (-36, 12, 0.0), "pan": (-1, 1, 0.0)},
    "slot": {"start_ms": (0, 86_400_000, None), "end_ms": (1, 86_400_000, None), "tempo": (*TEMPO_RANGE, 1.0)},
    "media": {
        "media_id": (1, 2**31, None), "chapter_id": (0, 2**31, 0), "start_ms": (0, 86_400_000, 0), "in_ms": (0, 86_400_000, 0),
        "out_ms": (0, 86_400_000, None), "gain_db": (-48, 12, 0.0), "fade_in_ms": (0, 30_000, 0), "fade_out_ms": (0, 30_000, 0),
    },
}
_WHOLE = {"fade_in_ms", "fade_out_ms", "start_ms", "end_ms", "in_ms", "out_ms", "media_id", "chapter_id"}
_FLAGS = {"track": ("mute", "solo")}


class TimelineError(ValueError):
    """User-facing edit problem."""


@dataclass(frozen=True)
class Clip:
    """One placed sound; positions and lengths are 48 kHz frames."""

    key: str
    track: str
    path: Path
    sha256: str
    start: int
    length: int
    gain_db: float = 0.0
    track_gain_db: float = 0.0
    pan: float = 0.0
    fade_in: int = 0
    fade_out: int = 0
    cuts: tuple[tuple[int, int], ...] = ()
    gaps: tuple[tuple[int, int], ...] = ()
    media: bool = False
    offset: int = 0
    segment_id: int | None = None
    chapter_id: int = 1
    text: str = ""
    speaker: str = ""


def frames(ms: float) -> int:
    return round(ms * RATE / 1000)


def resampled_length(path: Path) -> int:
    with wave.open(str(path), "rb") as handle:
        count, rate = handle.getnframes(), handle.getframerate()
    divisor = math.gcd(rate, RATE)
    return -(-count * (RATE // divisor) // (rate // divisor))


# ---- edits -----------------------------------------------------------------------------------
def _pairs(value: Any, name: str, *, minimum: int) -> list[list[int]]:
    if not isinstance(value, list) or len(value) > 50:
        raise TimelineError(f"{name} en fazla 50 öğelik liste olmalı.")
    for item in value:
        if not isinstance(item, list) or len(item) != 2 or any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in item) or item[1] < minimum:
            raise TimelineError(f"{name} [ms, ms] çiftleri içermeli.")
    return sorted(value)


def validate_edit(key: str, value: Any) -> dict[str, Any]:
    kind = key.partition(":")[0]
    if key == MASTER_KEY and isinstance(value, dict):
        if set(value) - {"master", "denoise"} or value.get("master") not in MASTERS or not isinstance(value.get("denoise", False), bool):
            raise TimelineError("Mastering seçimi geçersiz.")
        return {"master": value["master"], "denoise": value.get("denoise", False)}
    if not isinstance(value, dict) or kind not in _NUMBERS:
        raise TimelineError("Düzenleme geçersiz.")
    numbers, flags = _NUMBERS[kind], _FLAGS.get(kind, ())
    allowed = {*numbers, *flags, *({"cuts", "gaps", "audio_sha256"} if kind == "clip" else ())}
    if set(value) - allowed:
        raise TimelineError(f"Bilinmeyen düzenleme alanı: {', '.join(sorted(map(str, set(value) - allowed)))}")
    result: dict[str, Any] = {}
    for name, (low, high, default) in numbers.items():
        number = value.get(name, default)
        if number is not None:
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not low <= number <= high:
                raise TimelineError(f"{name} {low:g} ile {high:g} arasında olmalı.")
            number = int(number) if name in _WHOLE else round(float(number), 4)
        result[name] = number
    for name in flags:
        if not isinstance(value.get(name, False), bool):
            raise TimelineError(f"{name} açık veya kapalı olmalı.")
        result[name] = value.get(name, False)
    if kind == "clip":
        result["cuts"] = _pairs(value.get("cuts", []), "Kesimler", minimum=1)
        result["gaps"] = _pairs(value.get("gaps", []), "Eklenen boşluklar", minimum=10)
        if any(a >= b for a, b in result["cuts"]) or any(x[1] > y[0] for x, y in zip(result["cuts"], result["cuts"][1:])):
            raise TimelineError("Kesimler çakışıyor veya ters.")
        if any(length > 5000 for _, length in result["gaps"]):
            raise TimelineError("Eklenen boşluk en fazla 5 saniye olabilir.")
        digest = value.get("audio_sha256")
        if (result["cuts"] or result["gaps"]) and not (isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise TimelineError("Kesim, hangi sese ait olduğunu belirtmeli.")
        result["audio_sha256"] = digest if result["cuts"] or result["gaps"] else None
    if kind == "slot" and result["start_ms"] is not None and result["end_ms"] is not None and result["end_ms"] <= result["start_ms"]:
        raise TimelineError("Bitiş başlangıçtan sonra olmalı.")
    if kind == "media" and result["media_id"] is None:
        raise TimelineError("Ortam sesi seçilmedi.")
    return result


def edits(project: StudioProject) -> dict[str, dict[str, Any]]:
    with project.store.connect() as db:
        return {row["key"]: json.loads(row["value_json"]) for row in db.execute("SELECT * FROM edl")}


def edit(project: StudioProject, changes: dict[str, dict[str, Any] | None], label: str) -> None:
    """Apply one user action. ``None`` removes an edit. The whole action is one undo step."""
    if not changes or len(changes) > 5000:
        raise TimelineError("Uygulanacak düzenleme yok.")
    checked = {key: None if value is None else validate_edit(key, value) for key, value in changes.items()}
    segments = {item["id"]: item for item in project.segments()} if any(key.startswith("clip:") for key in checked) else {}
    for key, value in checked.items():
        if key.startswith("clip:") and value and (value["cuts"] or value["gaps"]):
            item = segments.get(int(key[5:])) if key[5:].isdigit() else None
            if item is None or item["audio_sha256"] != value["audio_sha256"]:
                raise TimelineError("Ses değişmiş; kesimi yeni ses üzerinde yeniden yapın.")
            check_safe(Path(item["audio_path"]), [n for pair in value["cuts"] for n in pair] + [at for at, _ in value["gaps"]])
    with project.store.transaction() as db:
        for key, value in checked.items():
            _check_target(db, key, value)
        before = {key: _read(db, key) for key in checked}
        for key, value in checked.items():
            _write(db, key, value)
        after = {key: _read(db, key) for key in checked}
        if before != after:
            db.execute("DELETE FROM edl_log WHERE undone = 1")
            db.execute(
                "INSERT INTO edl_log (label, before_json, after_json, created_at) VALUES (?, ?, ?, ?)",
                (" ".join(label.split())[:80] or "Düzenleme", json.dumps(before), json.dumps(after), utc_now_iso()),
            )


def _check_target(db: Any, key: str, value: dict[str, Any] | None) -> None:
    kind, _, target = key.partition(":")
    if key == MASTER_KEY:
        return
    if kind in ("mix", "clip", "slot"):
        table = "slot WHERE segment_id" if kind == "slot" else "segment WHERE id"
        if not target.isdigit() or not db.execute(f"SELECT 1 FROM {table} = ?", (int(target),)).fetchone():
            raise TimelineError("Düzenlenecek satır bulunamadı.")
    elif kind == "track":
        if target not in (NARRATOR_TRACK, MEDIA_TRACK) and not db.execute("SELECT 1 FROM voice WHERE key = ?", (target,)).fetchone():
            raise TimelineError("Kanal bulunamadı.")
    elif not re.fullmatch(r"[a-z0-9-]{1,40}", target):
        raise TimelineError("Ortam sesi kimliği geçersiz.")
    elif value and not db.execute("SELECT 1 FROM media WHERE id = ?", (value["media_id"],)).fetchone():
        raise TimelineError("Ortam sesi bulunamadı.")


def _read(db: Any, key: str) -> dict[str, Any] | None:
    if key.startswith("mix:"):
        row = db.execute("SELECT gain_db, pause_s FROM segment_mix WHERE segment_id = ? ORDER BY id DESC LIMIT 1", (int(key[4:]),)).fetchone()
        return {"gain_db": row["gain_db"], "pause_s": row["pause_s"]} if row else {"gain_db": 0.0, "pause_s": None}
    row = db.execute("SELECT value_json FROM edl WHERE key = ?", (key,)).fetchone()
    return json.loads(row["value_json"]) if row else None


def _write(db: Any, key: str, value: dict[str, Any] | None) -> None:
    if key.startswith("mix:"):
        value = value or {"gain_db": 0.0, "pause_s": None}
        if value != _read(db, key):
            db.execute("INSERT INTO segment_mix (segment_id, gain_db, pause_s) VALUES (?, ?, ?)", (int(key[4:]), value["gain_db"], value["pause_s"]))
    elif value is None:
        db.execute("DELETE FROM edl WHERE key = ?", (key,))
    else:
        db.execute("INSERT INTO edl (key, value_json) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json", (key, json.dumps(value, sort_keys=True)))


def history(project: StudioProject) -> dict[str, str | None]:
    with project.store.connect() as db:
        last = db.execute("SELECT label FROM edl_log WHERE undone = 0 ORDER BY id DESC LIMIT 1").fetchone()
        following = db.execute("SELECT label FROM edl_log WHERE undone = 1 ORDER BY id LIMIT 1").fetchone()
    return {"undo": last["label"] if last else None, "redo": following["label"] if following else None}


def step(project: StudioProject, *, undo: bool) -> dict[str, Any]:
    """Undo or redo one action; keys changed elsewhere in between are kept and reported."""
    with project.store.transaction() as db:
        row = db.execute(
            "SELECT * FROM edl_log WHERE undone = 0 ORDER BY id DESC LIMIT 1" if undo else "SELECT * FROM edl_log WHERE undone = 1 ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None:
            raise TimelineError("Geri alınacak düzenleme yok." if undo else "Yinelenecek düzenleme yok.")
        before, after = json.loads(row["before_json"]), json.loads(row["after_json"])
        expected, wanted = (after, before) if undo else (before, after)
        kept = [key for key in wanted if _read(db, key) != expected[key]]
        for key, value in wanted.items():
            if key not in kept:
                _write(db, key, value)
        db.execute("UPDATE edl_log SET undone = ? WHERE id = ?", (int(undo), row["id"]))
    return {"label": row["label"], "kept": kept}


# ---- safe cutting ------------------------------------------------------------------------------
def quiet_ranges(samples: np.ndarray, rate: int, *, minimum_ms: int = 30) -> list[tuple[int, int]]:
    """Stretches (ms) where the voice is at rest: 40 dB below the loudest 10 ms frame."""
    size = max(1, rate // 100)
    count = len(samples) // size
    if not count:
        return []
    level = np.sqrt(np.mean(samples[: count * size].reshape(count, size) ** 2, axis=1))
    quiet = level <= max(level.max() * 0.01, 1e-5)
    edges = np.flatnonzero(np.diff(np.concatenate([[False], quiet, [False]]).astype(int)))
    return [(int(a) * 10, int(b) * 10) for a, b in zip(edges[::2], edges[1::2]) if (b - a) * 10 >= minimum_ms]


def check_safe(path: Path, points_ms: Iterable[int]) -> None:
    samples, rate, _ = read_mono(path)
    length = len(samples) * 1000 / rate
    ranges = quiet_ranges(samples, rate)
    for point in points_ms:
        if point > length + 1:
            raise TimelineError("Kesim sesin dışında.")
        if 0 < point < length - 1 and not any(a <= point <= b for a, b in ranges):
            raise TimelineError(f"{point / 1000:.2f} sn konuşmanın ortasında. Kesim yalnız sessiz noktada yapılır; gerekirse satırı yeniden üretin.")


def snap(path: Path, point_ms: int, *, reach_ms: int = 250) -> int | None:
    """Nearest quiet point, or ``None`` when there is none within ``reach_ms``."""
    samples, rate, _ = read_mono(path)
    options = [min(max(point_ms, a + 10), b - 10) for a, b in quiet_ranges(samples, rate)]
    best = min(options, key=lambda option: abs(option - point_ms), default=None)
    return best if best is not None and abs(best - point_ms) <= reach_ms else None


# ---- waveform ------------------------------------------------------------------------------------
def peaks(path: Path, sha256: str, cache: Path) -> dict[str, Any]:
    """Min/max pairs (int8) at 100 points per second, cached by content hash."""
    target = cache / f"{sha256[:32]}.json"
    if target.is_file():
        return json.loads(target.read_text(encoding="utf-8"))
    low, high = [], []
    with wave.open(str(path), "rb") as handle:
        rate, channels, total = handle.getframerate(), handle.getnchannels(), handle.getnframes()
        size = max(1, rate // PEAKS_PER_SECOND)
        while data := handle.readframes(size * 6000):  # dakikalık bloklar; uzun medya belleğe alınmaz
            block = np.frombuffer(data, dtype="<i2").reshape(-1, channels).mean(axis=1)
            padded = np.pad(block, (0, -len(block) % size)).reshape(-1, size)
            low += (padded.min(axis=1) / 256).astype(int).tolist()
            high += (padded.max(axis=1) / 256).astype(int).tolist()
    result = {"per_second": rate / size, "duration_ms": round(total * 1000 / rate), "low": low, "high": high}
    cache.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".partial")
    temporary.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
    temporary.replace(target)
    return result


# ---- the user's own audio ------------------------------------------------------------------------
def media_items(project: StudioProject) -> list[dict[str, Any]]:
    with project.store.connect() as db:
        return [dict(row) for row in db.execute("SELECT * FROM media ORDER BY id")]


def register_media(project: StudioProject, wav: Path, name: str, permission: str, origin: str | None) -> int:
    with wave.open(str(wav), "rb") as handle:
        if (handle.getframerate(), handle.getsampwidth()) != (RATE, 2) or handle.getnchannels() not in (1, 2):
            raise TimelineError("Ortam sesi 48 kHz PCM16 olmalı.")
        seconds = handle.getnframes() / RATE
    with project.store.transaction() as db:
        return db.execute(
            "INSERT INTO media (name, path, sha256, seconds, permission, origin_path, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, str(wav), file_sha256(wav), seconds, permission, origin, utc_now_iso()),
        ).lastrowid


# ---- compile ---------------------------------------------------------------------------------------
def compile_clips(
    project: StudioProject, pause_after: Callable[[dict[str, Any], dict[str, Any]], float], *, chapter_id: int | None = None,
    allow_missing: bool = False, plain: bool = False, stretched: Callable[[dict[str, Any], float], tuple[Path, str]] | None = None,
) -> dict[str, Any]:
    """``{"clips", "length", "missing", "outdated", "chapters", "tracks", "warnings"}`` in 48 kHz frames. ``plain``: takes without edits."""
    state, voices, kind = {} if plain else edits(project), project.voices(), project.kind
    segments = project.segments(chapter_id=chapter_id)
    if plain:
        segments = [{**item, "gain_db": 0.0} for item in segments]
    titles = dict(project.chapters())
    with project.store.connect() as db:
        slots = {row["segment_id"]: dict(row) for row in db.execute("SELECT * FROM slot")}
    tracks = {key[6:]: value for key, value in state.items() if key.startswith("track:")}
    solo = {key for key, value in tracks.items() if value["solo"]}
    silent = {"gain_db": 0.0, "pan": 0.0, "mute": False, "solo": False}
    clips: list[Clip] = []
    chapters: list[dict[str, Any]] = []
    missing, outdated, warnings = [], [], []
    cursor = 0
    for index, item in enumerate(segments):
        if not chapters or chapters[-1]["id"] != item["chapter_id"]:
            chapters.append({"id": item["chapter_id"], "title": titles.get(item["chapter_id"], ""), "start": cursor})
        track = item["voice_id"] or NARRATOR_TRACK
        channel = tracks.get(track, silent)
        slot = {**slots.get(item["id"], {}), **{k: v for k, v in state.get(f"slot:{item['id']}", {}).items() if v is not None}}
        if item["state"] != "done":
            missing.append(item["id"])
            continue
        clip = state.get(f"clip:{item['id']}") or validate_edit("clip:0", {})
        cuts, gaps = clip["cuts"], clip["gaps"]
        if (cuts or gaps) and clip["audio_sha256"] != item["audio_sha256"]:
            outdated.append(item["id"])
            cuts, gaps = [], []
        path, digest = Path(item["audio_path"]), item["audio_sha256"]
        tempo = slot.get("tempo", 1.0) if kind == "dub" else 1.0
        if tempo != 1.0:
            if stretched is None:
                raise TimelineError("Tempo ayarı için FFmpeg gerekli.")
            path, digest = stretched(item, tempo)
            cuts, gaps = [[round(a / tempo), round(b / tempo)] for a, b in cuts], [[round(a / tempo), b] for a, b in gaps]
        length = resampled_length(path)
        cut_frames = tuple((min(length, frames(a)), min(length, frames(b))) for a, b in cuts)
        gap_frames = tuple((min(length, frames(a)), frames(b)) for a, b in gaps)
        length += sum(b for _, b in gap_frames) - sum(b - a for a, b in cut_frames)
        start = frames(slot["start_ms"]) if kind == "dub" else cursor
        if length > 0 and not channel["mute"] and (not solo or track in solo):
            clips.append(Clip(
                f"clip:{item['id']}", track, path, digest, start, length, item["gain_db"], channel["gain_db"],
                max(-1.0, min(1.0, clip["pan"] + channel["pan"])), frames(clip["fade_in_ms"]), frames(clip["fade_out_ms"]), cut_frames, gap_frames,
                segment_id=item["id"], chapter_id=item["chapter_id"], text=item["source_text"], speaker=voices[track]["name"] if track in voices else "",
            ))
        if kind == "dub":
            cursor = max(cursor, start + length)
        else:
            following = segments[index + 1] if index + 1 < len(segments) else None
            cursor += length + (frames(pause_after(item, following) * 1000) if following else 0)
    if missing and not allow_missing:
        raise TimelineError(f"{len(missing)} satırın sesi hazır değil.")
    length = cursor
    channel = tracks.get(MEDIA_TRACK, silent)
    library = {item["id"]: item for item in media_items(project)}
    starts = {chapter["id"]: chapter["start"] for chapter in chapters}
    for key, value in state.items():
        if not key.startswith("media:") or channel["mute"] or (solo and MEDIA_TRACK not in solo):
            continue
        anchor = value["chapter_id"] or (chapters[0]["id"] if chapters else 0)
        item = library.get(value["media_id"])
        if item is None or anchor not in starts:
            continue
        begin, end = frames(value["in_ms"]), frames(min(value["out_ms"] or math.inf, item["seconds"] * 1000)) if value["out_ms"] else round(item["seconds"] * RATE)
        if end <= begin:
            warnings.append(f"{item['name']}: seçilen aralık boş.")
            continue
        start = starts[anchor] + frames(value["start_ms"])
        clips.append(Clip(
            key, MEDIA_TRACK, Path(item["path"]), item["sha256"], start, end - begin, value["gain_db"], channel["gain_db"], channel["pan"],
            frames(value["fade_in_ms"]), frames(value["fade_out_ms"]), media=True, offset=begin, chapter_id=anchor, text=item["name"],
        ))
        length = max(length, start + end - begin)
    return {
        "clips": sorted(clips, key=lambda clip: (clip.start, clip.key)), "length": length, "missing": missing, "outdated": outdated,
        "chapters": chapters, "tracks": tracks, "warnings": warnings,
    }


def load_voice(clip: Clip) -> np.ndarray:
    """A take at 48 kHz mono with its cuts and inserted silence applied."""
    samples, rate, _ = read_mono(clip.path)
    samples = to_rate(samples, rate)
    marks = sorted([(a, "cut", b) for a, b in clip.cuts] + [(a, "gap", b) for a, b in clip.gaps])
    parts, position = [], 0
    for at, kind, value in marks:
        if at > position:
            parts.append(samples[position:at])
            position = at
        if kind == "gap":
            parts.append(np.zeros(value))
        else:
            position = max(position, value)
    parts.append(samples[position:])
    return np.concatenate(parts)


def copy_media(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
