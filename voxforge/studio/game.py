"""Game Voice Studio (VF-027): characters, batches, derived sounds and engine-neutral exports.

Uses the ordinary Studio project, queue and takes. The clean take is the master and is only
read; device sound goes to ``derived/`` and is rebuilt from the master whenever its preset
changes. Exports stay inside the project's ``exports/`` folder; nothing is written into a
game's repository.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from voxforge.audio.effects import RATE, chain_hash, read_mono, render_device, to_rate, write_pcm16
from voxforge.audio.subtitles import write_srt, write_vtt
from voxforge.runs import utc_now_iso
from voxforge.studio import lines as store
from voxforge.studio.project import StudioProject, file_sha256
from voxforge.studio.service import EXPORTS_DIRNAME, StudioError, StudioService

DERIVED_DIRNAME = "derived"
REEL_GAP_MS = 500
MANIFEST_COLUMNS = (
    "line_id", "language", "variant", "character_id", "source_text", "spoken_text", "emotion", "delivery_hint", "device_preset",
    "target_duration_ms", "duration_ms", "duration_delta_ms", "clean_path", "clean_sha256", "processed_path", "processed_sha256",
    "master_sha256", "source_sample_rate", "sample_rate", "channels", "engine", "model", "seed", "take_id", "voice_key", "voice_name",
    "voice_version", "reference_sha256", "quality_verdict", "quality_scope", "quality_codes", "needs_review", "approved", "mock", "license",
)


def render_cached(project: StudioProject, folder: Path, source: Path, sha256: str, chain: list[dict[str, Any]], label: str) -> dict[str, Any]:
    """Processed copy of a clean WAV, keyed by its hash and the chain; the clean file is only read."""
    digest = chain_hash(chain)
    with project.store.connect() as db:
        row = db.execute("SELECT * FROM derivative WHERE source_sha256 = ? AND chain_hash = ?", (sha256, digest)).fetchone()
    if row and Path(row["path"]).is_file() and file_sha256(Path(row["path"])) == row["sha256"]:
        return {**json.loads(row["report_json"]), "path": row["path"], "sha256": row["sha256"], "reused": True}
    if file_sha256(source) != sha256:
        raise StudioError(f"{label}: temiz WAV diskte değişmiş; efekt uygulanmadı.")
    target = folder / DERIVED_DIRNAME / f"{sha256[:16]}_{digest[:12]}.wav"
    try:
        report = render_device(source, target, chain, sha256)
    except ValueError as exc:
        raise StudioError(f"{label}: {exc}") from exc
    checksum = file_sha256(target)
    with project.store.transaction() as db:
        db.execute(
            "INSERT INTO derivative (source_sha256, chain_hash, path, sha256, report_json) VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT(source_sha256, chain_hash) DO UPDATE SET path = excluded.path, sha256 = excluded.sha256, report_json = excluded.report_json",
            (sha256, digest, str(target), checksum, json.dumps(report)),
        )
    return {**report, "path": str(target), "sha256": checksum, "reused": False}


class GameVoice:
    def __init__(self, service: StudioService) -> None:
        self.service = service

    def _project(self, slug: str) -> StudioProject:
        project = self.service.open(slug)
        if project.kind != "game":
            raise StudioError("Bu proje bir oyun repliği projesi değil.")
        return project

    def _call(self, function, *args, **kwargs) -> Any:
        try:
            return function(*args, **kwargs)
        except store.LineError as exc:
            raise StudioError(str(exc)) from exc

    # ---- project and import ------------------------------------------------------------------
    def create(self, name: str, *, engine_id: str | None = None, language: str = "tr", lexicon_text: str = "") -> str:
        return self.service.create_line_project(name, "game", engine_id=engine_id, language=language, lexicon_text=lexicon_text)

    def preview_import(self, slug: str, data: bytes, filename: str) -> dict[str, Any]:
        plan = self._call(store.plan_import, self._project(slug), data, Path(filename).suffix)
        plan.pop("_valid")
        return plan

    def apply_import(self, slug: str, data: bytes, filename: str, token: str) -> dict[str, int]:
        return self._call(store.apply_import, self._project(slug), data, Path(filename).suffix, token)

    # ---- view --------------------------------------------------------------------------------
    def lines(self, slug: str, **filters: str) -> list[dict[str, Any]]:
        return store.filter_lines(store.lines(self._project(slug)), **filters)

    def overview(self, slug: str) -> dict[str, Any]:
        project = self._project(slug)
        items = store.lines(project)
        characters: dict[str, dict[str, Any]] = {}
        for line in items:
            entry = characters.setdefault(line["character_id"], {
                "id": line["character_id"], "voice_key": line["voice_key"], "voice_name": line["voice_name"], "lines": 0, "done": 0,
            })
            entry["lines"] += 1
            entry["done"] += line["state"] == "done"
        counts: dict[str, int] = {}
        for line in items:
            counts[line["state"]] = counts.get(line["state"], 0) + 1
        worker = self.service._workers.get(slug)
        return {
            "name": project.name, "engine_id": project.settings.engine_id, "mock": project.settings.engine_id == "mock",
            "language": project.settings.language, "total": len(items), "counts": counts, "running": self.service.is_running(slug),
            "worker_error": worker.last_error if worker else None, "characters": list(characters.values()),
            "voices": list(project.voices().values()), "effects": list(store.effect_presets(project).values()),
            "review": sum(line["needs_review"] for line in items), "approved": sum(line["approved"] for line in items),
            "changed": sum(line["changed"] for line in items),
        }

    # ---- edits -------------------------------------------------------------------------------
    def assign_character(self, slug: str, character_id: str, voice_key: str | None) -> int:
        return self._call(store.assign_character, self._project(slug), character_id, voice_key)

    def update_notes(self, slug: str, segment_ids: list[int], changes: dict[str, Any]) -> int:
        return self._call(store.update_notes, self._project(slug), segment_ids, changes)

    def approve(self, slug: str, segment_ids: list[int], approved: bool = True) -> int:
        return self._call(store.approve, self._project(slug), segment_ids, approved)

    def save_effect(self, slug: str, key: str, label: str, chain: Any) -> None:
        self._call(store.save_effect_preset, self._project(slug), key, label, chain)

    # ---- batch -------------------------------------------------------------------------------
    def generate(self, slug: str, segment_ids: list[int] | None = None) -> int:
        """Queue missing or changed lines; finished and approved audio is left alone."""
        project = self._project(slug)
        items = store.lines(project)
        wanted = items if segment_ids is None else [line for line in items if line["segment_id"] in set(segment_ids)]
        silent = sorted({line["character_id"] for line in wanted if line["voice_key"] is None})
        if silent and self.service._engine_spec(project.settings.engine_id)["needs_reference"]:  # deneme sesi referans kullanmaz
            raise StudioError(f"Önce şu karakterlere ses seçin: {', '.join(silent[:8])}")
        return self.service.start_segments(slug, [line["segment_id"] for line in wanted])

    def retry_failed(self, slug: str) -> int:
        failed = [line["segment_id"] for line in self.lines(slug, state="failed")]
        return self.service.start_segments(slug, failed) if failed else 0

    # ---- derived sound -----------------------------------------------------------------------
    def derivative(self, slug: str, line: dict[str, Any], chain: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
        """Processed copy for the line's preset or ``chain`` (``None`` for clean); rebuilt only when needed."""
        project = self._project(slug)
        if chain is None:
            chain = store.effect_presets(project)[line["device_preset"]]["chain"]
        if not chain:
            return None
        if line["state"] != "done":
            raise StudioError(f"{line['line_id']}: önce temiz ses üretilmeli.")
        return render_cached(project, self.service.project_dir(slug), Path(line["audio_path"]), line["audio_sha256"], chain, line["line_id"])

    # ---- export ------------------------------------------------------------------------------
    def export_table(self, slug: str, suffix: str = ".csv") -> Path:
        """Lines in the import format, for editing elsewhere and importing again."""
        if suffix not in (".csv", ".json"):
            raise StudioError("Tablo CSV veya JSON olabilir.")
        project = self._project(slug)
        target = self.service.project_dir(slug) / EXPORTS_DIRNAME / f"replikler_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}{suffix}"
        store.write_table(target, store.export_rows(store.lines(project)), store.COLUMNS)
        return target

    def export(
        self, slug: str, segment_ids: list[int] | None = None, *, channels: int = 1, only_approved: bool = False, reel: bool = True,
    ) -> dict[str, Any]:
        """48 kHz PCM16 files with a CSV/JSON manifest and per-language subtitles, as one new folder."""
        if channels not in (1, 2):
            raise StudioError("Kanal sayısı 1 veya 2 olmalı.")
        project = self._project(slug)
        items = store.lines(project)
        if segment_ids is not None:
            items = [line for line in items if line["segment_id"] in set(segment_ids)]
        if only_approved:
            items = [line for line in items if line["approved"]]
        waiting = [store.file_stem(line) for line in items if line["state"] != "done"]
        if waiting:
            raise StudioError(f"Sesi hazır olmayan replikler var: {', '.join(waiting[:8])}{' …' if len(waiting) > 8 else ''}")
        if not items:
            raise StudioError("Dışa aktarılacak replik yok.")
        exports = self.service.project_dir(slug) / EXPORTS_DIRNAME
        exports.mkdir(exist_ok=True)
        target = exports / f"oyun_{datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:6]}"
        temporary = Path(tempfile.mkdtemp(prefix=".oyun-", dir=exports))
        try:
            rows = [self._export_line(slug, project, line, temporary, channels) for line in items]
            for language in sorted({row["language"] for row in rows}):
                self._write_reel(temporary, language, [row for row in rows if row["language"] == language], reel, channels)
            mock = any(row["mock"] for row in rows)
            manifest = {
                "schema_version": 1, "kind": "game_voice_export", "created_at": utc_now_iso(), "project": project.name,
                "mock": mock, "label": "TEST/MOCK: sentetik ton, konuşma değil" if mock else None,
                "sample_rate": RATE, "channels": channels, "format": "PCM16 WAV", "lines": rows,
                "needs_review": [store.file_stem(row) for row in rows if row["needs_review"]],
            }
            (temporary / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
            store.write_table(temporary / "manifest.csv", rows, MANIFEST_COLUMNS)
            os.replace(temporary, target)
        except BaseException:
            shutil.rmtree(temporary, ignore_errors=True)
            raise
        return {"folder": str(target), "lines": len(rows), "needs_review": manifest["needs_review"], "mock": mock}

    def _export_line(self, slug: str, project: StudioProject, line: dict[str, Any], folder: Path, channels: int) -> dict[str, Any]:
        stem = store.file_stem(line)
        master = Path(line["audio_path"])
        if file_sha256(master) != line["audio_sha256"]:
            raise StudioError(f"{stem}: temiz WAV diskte değişmiş; dışa aktarma durdu.")
        samples, rate, source_channels = read_mono(master)
        clean = folder / "clean" / f"{stem}.wav"
        clean.parent.mkdir(exist_ok=True)
        if (rate, source_channels, channels) == (RATE, 1, 1):
            shutil.copyfile(master, clean)  # örnekleme aynı: ham take ile bayt bayt aynı dosya
        else:
            write_pcm16(clean, to_rate(samples, rate), channels=channels)
        derived = self.derivative(slug, line)
        processed = None
        if derived:
            processed = folder / "processed" / f"{stem}__{line['device_preset']}.wav"
            processed.parent.mkdir(exist_ok=True)
            if channels == 1:
                shutil.copyfile(derived["path"], processed)
            else:
                write_pcm16(processed, read_mono(Path(derived["path"]))[0], channels=2)
        synthesis, quality = line["synthesis"], line["quality"] or {}
        duration = round(len(samples) / rate * 1000)
        spec_mock = project.settings.engine_id == "mock"
        return {
            **{name: line[name] for name in (
                "line_id", "language", "variant", "character_id", "source_text", "spoken_text", "emotion", "delivery_hint", "device_preset",
                "target_duration_ms", "voice_key", "voice_name", "voice_version", "approved",
            )},
            "duration_ms": duration,
            "duration_delta_ms": duration - line["target_duration_ms"] if line["target_duration_ms"] else None,
            "clean_path": clean.relative_to(folder).as_posix(), "clean_sha256": file_sha256(clean),
            "processed_path": processed.relative_to(folder).as_posix() if processed else None,
            "processed_sha256": file_sha256(processed) if processed else None,
            "effect": {"chain_hash": derived["chain_hash"], "version": derived["effects_version"], "speech_kept": derived["speech_kept"]} if derived else None,
            "master_sha256": line["audio_sha256"], "source_sample_rate": rate, "sample_rate": RATE, "channels": channels,
            "engine": project.settings.engine_id, "model": synthesis.get("model") or project.settings.model_id,
            "seed": synthesis.get("seed"), "take_id": line["selected_take"], "reference_sha256": synthesis.get("reference_sha256"),
            "quality_verdict": line["verdict"], "quality_scope": quality.get("scope"),
            "quality_codes": " ".join(sorted({finding["code"] for finding in quality.get("findings", [])})),
            "needs_review": line["needs_review"], "mock": spec_mock,
            "license": "TEST/MOCK" if spec_mock else self.license(project.settings.engine_id),
        }

    def license(self, engine_id: str) -> str:
        from voxforge.models import ModelError, default_registry

        try:
            info = (getattr(self.service.manager, "registry", None) or default_registry()).get(engine_id).get("license") or {}
        except ModelError:
            return "UNVERIFIED"
        return f"{info.get('weights') or 'UNVERIFIED'} · {info.get('commercial_status') or 'UNVERIFIED'}"

    @staticmethod
    def _write_reel(folder: Path, language: str, rows: list[dict[str, Any]], audio: bool, channels: int) -> None:
        """Lines one after another: subtitle times match ``reel_<dil>.wav`` exactly."""
        import numpy as np

        cues, parts, cursor = [], [], 0
        gap = RATE * REEL_GAP_MS // 1000
        for row in rows:
            samples, _, _ = read_mono(folder / (row["processed_path"] or row["clean_path"]))
            cues.append({
                "start_ms": round(cursor * 1000 / RATE), "end_ms": round((cursor + len(samples)) * 1000 / RATE),
                "speaker": row["character_id"], "text": row["source_text"],
            })
            cursor += len(samples) + gap
            if audio:
                parts += [samples, np.zeros(gap)]
        (folder / f"reel_{language}.srt").write_text(write_srt(cues), encoding="utf-8", newline="\n")
        (folder / f"reel_{language}.vtt").write_text(write_vtt(cues), encoding="utf-8", newline="\n")
        if audio:
            write_pcm16(folder / f"reel_{language}.wav", np.concatenate(parts[:-1]), channels=channels)
