"""Voice Build System (VF-032): numbered, repeatable sets of finished files for one game project.

A build is a small manifest over content-addressed WAVs (``builds/objects/<sha>.wav``), so a line
that did not change keeps the same file and hash, and an old build costs nothing to bring back.
``plan`` only compares. ``create`` refuses gaps, failed lines and test audio in a final build.
``publish`` writes one build into a folder the user chose: changed files only, each one replaced
in a single step, the manifest last. Files VoxForge did not write there (Unity ``.meta``) stay.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Callable, Iterable

from voxforge.audio.effects import EFFECTS_VERSION, RATE, chain_hash, read_mono, to_rate, write_pcm16
from voxforge.audio.mastering import MASTER_VERSION, MASTERS, chain_for
from voxforge.audio.subtitles import write_srt, write_vtt
from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.studio import lines as store
from voxforge.studio.game import MANIFEST_COLUMNS, REEL_GAP_MS, GameVoice
from voxforge.studio.project import StudioProject, file_sha256
from voxforge.studio.service import StudioError

SCHEMA_VERSION = 1
BUILDS, OBJECTS = "builds", "objects"
MANIFEST, JOURNAL = "voxforge-build.json", ".voxforge-yaziliyor.json"
MAPPINGS = {"none": "Yok", "unity": "Unity eşleme tablosu", "unreal": "Unreal eşleme tablosu"}
OPTIONS = {"master": "", "denoise": False, "channels": 1, "mapping": "none", "languages": []}
STATUS = {
    "new": "Yeni", "changed": "Değişmiş", "same": "Aynı", "removed": "Bu sürümde yok",
}
NEEDS = {"synthesis": "Ses üretilecek", "failed": "Üretim hatalı", "voice": "Karakterin sesi yok", "review": "Sorunlu ses onay bekliyor", "render": "Yalnız efekt/mastering işlenecek", "none": "İş yok"}
REASONS = {
    "text": "metin", "spoken": "okunuş", "voice": "ses", "model": "model", "settings": "üretim ayarı", "take": "seçili take", "effect": "efekt veya mastering", "format": "dosya biçimi", "character": "karakter",
}


def checked_options(value: dict[str, Any] | None) -> dict[str, Any]:
    options = {**OPTIONS, **(value or {})}
    if set(options) != set(OPTIONS) or options["master"] not in ("", *MASTERS) or options["mapping"] not in MAPPINGS or options["channels"] not in (1, 2) or not isinstance(options["denoise"], bool):
        raise StudioError("Paket ayarları geçersiz.")
    if not isinstance(options["languages"], list) or not all(isinstance(code, str) for code in options["languages"]):
        raise StudioError("Paket dilleri geçersiz.")
    return options


def _digest(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Builds:
    def __init__(self, game: GameVoice) -> None:
        self.game, self.service = game, game.service

    def folder(self, slug: str) -> Path:
        return self.service.project_dir(slug) / BUILDS

    # ---- fingerprints --------------------------------------------------------------------------
    @staticmethod
    def fingerprint(project: StudioProject, line: dict[str, Any], chain: list[dict[str, Any]], options: dict[str, Any], voices: dict[str, Any]) -> dict[str, Any]:
        """Everything a file depends on, field by field, so a difference can be named."""
        settings = project.settings
        voice = voices.get(line["voice_key"]) or {}
        reference, preset = project.synthesis_voice(line["voice_key"], voices, settings, line["style"])
        return {
            "text": _digest(line["source_text"]), "spoken": _digest(line["spoken_text"]), "character": line["character_id"],
            "voice": _digest([line["voice_key"], voice.get("design_version"), project.reference_hash(reference, use_project_default=False)]),
            "model": f"{settings.engine_id}|{settings.model_id}", "settings": _digest([preset, settings.max_chars, line["language"]]), "cache_key": line["cache_key"],
            "take": line["audio_sha256"], "effect": chain_hash(chain) if chain else "", "format": f"pcm16/{RATE}/{options['channels']}",
        }

    def _lines(self, project: StudioProject, options: dict[str, Any]) -> list[dict[str, Any]]:
        return [line for line in store.lines(project) if not options["languages"] or line["language"] in options["languages"]]

    # ---- plan ----------------------------------------------------------------------------------
    def plan(self, slug: str, options: dict[str, Any] | None = None, *, base: int | None = None) -> dict[str, Any]:
        """What the next build would contain and what is still to be done. Nothing is written."""
        options = checked_options(options)
        project = self.game._project(slug)
        lines, voices, effects = self._lines(project, options), project.voices(), store.effect_presets(project)
        history = self.list(slug)
        previous = problem = None
        if history:
            try:
                previous = self.manifest(slug, base or history[0]["id"])
            except StudioError as exc:  # bozuk eski kayıt yeni sürümü engellemez, yalnız karşılaştırma yapılamaz
                problem = f"{exc} Karşılaştırma yapılamadı; bütün replikler yeni sayıldı."
        old = {store.file_stem(item): item for item in previous["lines"]} if previous else {}
        needs_voice = self.service._engine_spec(project.settings.engine_id)["needs_reference"]
        rows = []
        for line in lines:
            stem = store.file_stem(line)
            chain = chain_for(options["master"], effects[line["device_preset"]]["chain"], denoise=options["denoise"])
            now, before = self.fingerprint(project, line, chain, options, voices), old.pop(stem, None)
            reasons = [label for name, label in REASONS.items() if before and before["fingerprint"].get(name) != now[name] and not (name == "take" and line["state"] != "done")]
            if line["state"] != "done":
                need = "voice" if needs_voice and line["voice_key"] is None else "failed" if line["state"] == "failed" else "synthesis"
            elif line["verdict"] == "problem" and not line["approved"]:
                need = "review"
            else:
                need = "render" if chain and not self._rendered(project, line["audio_sha256"], chain_hash(chain)) else "none"
            rows.append({
                "stem": stem, "segment_id": line["segment_id"], "line_id": line["line_id"], "language": line["language"], "variant": line["variant"], "character_id": line["character_id"],
                "text": line["source_text"], "status": "new" if before is None else "changed" if reasons else "same", "reasons": reasons, "need": need, "characters": len(line["spoken_text"]), "duration_ms": line["duration_ms"],
                "content": hashlib.sha256(json.dumps([now, line["audio_sha256"]], sort_keys=True, default=str).encode()).hexdigest()[:16],
            })
        engine = project.settings.engine_id
        counts = {name: sum(row["status"] == name for row in rows) for name in ("new", "changed", "same")} | {"removed": len(old)}
        needs = {name: sum(row["need"] == name for row in rows) for name in NEEDS}
        blocked = needs["voice"] + needs["failed"] + needs["review"] + needs["synthesis"]
        return {
            "options": options, "base": previous["number"] if previous else None, "base_problem": problem, "next": (history[0]["id"] if history else 0) + 1, "rows": rows, "counts": counts, "needs": needs,
            "removed": sorted(old), "status_labels": STATUS, "need_labels": NEEDS, "estimate": self._estimate(project, lines, rows, options), "mock": engine == "mock", "engine": engine,
            "license": "TEST/MOCK" if engine == "mock" else self.game.license(engine), "model": self._model_state(engine),
            "final_ready": bool(rows) and not blocked and engine != "mock",
            "final_blockers": [text for count, text in (
                (needs["synthesis"], f"{needs['synthesis']} repliğin sesi üretilmemiş"), (needs["failed"], f"{needs['failed']} repliğin üretimi hatalı"), (needs["voice"], f"{needs['voice']} repliğin karakterine ses seçilmemiş"),
                (needs["review"], f"{needs['review']} sorunlu ses dinlenip onaylanmamış"), (engine == "mock", "Proje deneme sesi kullanıyor; son paket için gerçek motor gerekir"), (not rows, "Projede replik yok"),
            ) if count],
        }

    @staticmethod
    def _rendered(project: StudioProject, sha256: str, digest: str) -> bool:
        with project.store.connect() as db:
            row = db.execute("SELECT path FROM derivative WHERE source_sha256 = ? AND chain_hash = ?", (sha256, digest)).fetchone()
        return bool(row and Path(row[0]).is_file())

    def _model_state(self, engine: str) -> dict[str, Any]:
        if engine == "mock":
            return {"status": "MOCK", "label": "TEST: gerçek ses değil"}
        registry = getattr(self.service.manager, "registry", None)
        found = registry.check(engine) if registry else {}
        return {"status": found.get("status"), "label": found.get("status_label"), "runnable": found.get("runnable")}

    @staticmethod
    def _estimate(project: StudioProject, lines: list[dict[str, Any]], rows: list[dict[str, Any]], options: dict[str, Any]) -> dict[str, Any]:
        """Time and disk from this project's own finished lines; without them there is no number."""
        waiting = sum(row["characters"] for row in rows if row["need"] == "synthesis")
        done = [line for line in lines if line["state"] == "done" and line["duration_ms"]]
        spoken = sum(len(line["spoken_text"]) for line in done)
        rate = sum(line["duration_ms"] for line in done) / 1000 / spoken if spoken else None  # sn/karakter
        speeds = sorted(line["synthesis"]["rtf"] for line in done if isinstance(line["synthesis"].get("rtf"), (int, float)))
        seconds = sum(row["duration_ms"] or 0 for row in rows) / 1000 + (waiting * rate if rate else 0)
        return {
            "waiting_characters": waiting, "speech_seconds": round(waiting * rate, 1) if rate else None,
            "work_seconds": round(waiting * rate * speeds[len(speeds) // 2], 1) if rate and speeds else None, "measured_lines": len(speeds),
            "bytes": round(seconds * RATE * 2 * options["channels"] * 2) if rate or not waiting else None,
            "note": f"Bu projede ölçülen {len(speeds)} satırdan tahmin." if speeds else "Bu projede ölçülmüş üretim yok; süre tahmini verilmiyor.",
        }

    # ---- create ----------------------------------------------------------------------------------
    def list(self, slug: str) -> list[dict[str, Any]]:
        with self.game._project(slug).store.connect() as db:
            return [{**dict(row), "summary": json.loads(row["summary_json"])} for row in db.execute("SELECT * FROM build ORDER BY id DESC")]

    def manifest(self, slug: str, number: int) -> dict[str, Any]:
        """The manifest exactly as it was written; a changed file is refused."""
        found = next((item for item in self.list(slug) if item["id"] == number), None)
        path = self.folder(slug) / f"{int(number):04d}.json"
        if found is None or not path.is_file():
            raise StudioError("Sürüm bulunamadı.")
        if file_sha256(path) != found["manifest_sha256"]:
            raise StudioError(f"Sürüm {number}: kayıt dosyası değişmiş.")
        return json.loads(path.read_text(encoding="utf-8"))

    def _store(self, slug: str, source: Path, sha256: str) -> str:
        target = self.folder(slug) / OBJECTS / f"{sha256}.wav"
        if not target.is_file() or file_sha256(target) != sha256:
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f"{sha256}.{uuid.uuid4().hex[:8]}.partial")
            shutil.copyfile(source, temporary)
            if file_sha256(temporary) != sha256:
                temporary.unlink()
                raise StudioError(f"{source.name}: dosya kopyalanırken değişti.")
            os.replace(temporary, target)
        return sha256

    def _formatted(self, slug: str, source: Path, sha256: str, channels: int) -> str:
        """48 kHz PCM16 in the build's channel count; already matching files are stored byte for byte."""
        samples, rate, count = read_mono(source)
        if (rate, count) == (RATE, channels):
            return self._store(slug, source, sha256)
        temporary = self.folder(slug) / OBJECTS / f"{uuid.uuid4().hex}.partial.wav"
        try:
            write_pcm16(temporary, to_rate(samples, rate), channels=channels)
            return self._store(slug, temporary, file_sha256(temporary))
        finally:
            temporary.unlink(missing_ok=True)

    def create(self, slug: str, options: dict[str, Any] | None = None, *, kind: str = "final", label: str = "", progress: Callable[[float], None] | None = None) -> dict[str, Any]:
        """Write the next numbered build. A trial build may hold gaps and test audio, and says so."""
        options, label = checked_options(options), " ".join((label or "").split())[:80]
        if kind not in ("final", "trial"):
            raise StudioError("Paket türü final veya trial olmalı.")
        project = self.game._project(slug)
        if self.service.is_running(slug):
            raise StudioError("Üretim sürüyor. Bitince paketleyin.")
        plan = self.plan(slug, options)
        if kind == "final" and not plan["final_ready"]:
            raise StudioError("Son paket hazırlanamadı: " + "; ".join(plan["final_blockers"]) + ".")
        lines, voices, effects = self._lines(project, options), project.voices(), store.effect_presets(project)
        ready = [line for line in lines if line["state"] == "done"]
        if not ready:
            raise StudioError("Pakete girecek hazır ses yok.")
        rows = []
        for index, line in enumerate(ready):
            stem, master = store.file_stem(line), Path(line["audio_path"])
            if file_sha256(master) != line["audio_sha256"]:
                raise StudioError(f"{stem}: temiz WAV diskte değişmiş; paket hazırlanmadı.")
            chain = chain_for(options["master"], effects[line["device_preset"]]["chain"], denoise=options["denoise"])
            derived = self.game.derivative(slug, line, chain) if chain else None
            name = "__".join(part for part in (stem, line["device_preset"] if line["device_preset"] != "clean" else "", options["master"]) if part)
            synthesis, quality = line["synthesis"], line["quality"] or {}
            clean = self._formatted(slug, master, line["audio_sha256"], options["channels"])
            processed = self._formatted(slug, Path(derived["path"]), derived["sha256"], options["channels"]) if derived else None
            mock = project.settings.engine_id == "mock"
            rows.append({
                **{key: line[key] for key in (
                    "line_id", "language", "variant", "character_id", "source_text", "spoken_text", "emotion", "delivery_hint", "device_preset", "target_duration_ms", "duration_ms", "voice_key", "voice_name",
                    "voice_version", "approved", "needs_review",
                )},
                "duration_delta_ms": line["duration_ms"] - line["target_duration_ms"] if line["target_duration_ms"] else None,
                "clean_path": f"clean/{stem}.wav", "clean_sha256": clean, "processed_path": f"processed/{name}.wav" if processed else None, "processed_sha256": processed,
                "master_sha256": line["audio_sha256"], "effect": {key: derived[key] for key in ("chain_hash", "effects_version", "speech_kept", "lufs", "true_peak_dbtp")} if derived else None,
                "sample_rate": RATE, "channels": options["channels"], "engine": project.settings.engine_id, "model": synthesis.get("model") or project.settings.model_id, "seed": synthesis.get("seed"), "take_id": line["selected_take"],
                "reference_sha256": synthesis.get("reference_sha256"), "quality_verdict": line["verdict"], "quality_scope": quality.get("scope"),
                "quality_codes": " ".join(sorted({finding["code"] for finding in quality.get("findings", [])})), "mock": mock, "license": plan["license"],
                "fingerprint": self.fingerprint(project, line, chain, options, voices),
            })
            if progress:
                progress((index + 1) / len(ready))
        with project.store.transaction() as db:
            number = db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM build").fetchone()[0]
            mock = any(row["mock"] for row in rows)
            manifest = {
                "schema_version": SCHEMA_VERSION, "kind": "voxforge_voice_build", "number": number, "build_kind": kind, "label": label, "created_at": utc_now_iso(), "project": project.name, "slug": slug,
                "mock": mock, "notice": "TEST/MOCK: sentetik ton, oyunda kullanılamaz" if mock else None, "complete": len(rows) == len(lines), "missing": [store.file_stem(line) for line in lines if line["state"] != "done"],
                "options": options, "versions": {"effects": EFFECTS_VERSION, "mastering": MASTER_VERSION}, "format": "PCM16 WAV", "sample_rate": RATE, "channels": options["channels"], "lines": rows,
            }
            target = self.folder(slug) / f"{number:04d}.json"
            target.unlink(missing_ok=True)  # yarım kalmış, kaydı olmayan deneme
            write_json_atomic(target, manifest)
            summary = {"lines": len(rows), "missing": len(manifest["missing"]), "mock": mock, "needs_review": sum(row["needs_review"] for row in rows), "counts": plan["counts"], "options": options}
            db.execute(
                "INSERT INTO build (id, kind, label, manifest_sha256, summary_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (number, kind, label, file_sha256(target), json.dumps(summary, ensure_ascii=False), manifest["created_at"]),
            )
        return {"number": number, "kind": kind, **summary}

    def diff(self, slug: str, old: int, new: int) -> dict[str, Any]:
        before, after = ({store.file_stem(row): row for row in self.manifest(slug, number)["lines"]} for number in (old, new))
        changed = {
            stem: [label for name, label in REASONS.items() if before[stem]["fingerprint"].get(name) != after[stem]["fingerprint"].get(name)]
            for stem in before.keys() & after.keys() if before[stem]["fingerprint"] != after[stem]["fingerprint"]
        }
        same_audio = sum(before[stem]["clean_sha256"] == after[stem]["clean_sha256"] for stem in before.keys() & after.keys())
        return {"old": old, "new": new, "added": sorted(after.keys() - before.keys()), "removed": sorted(before.keys() - after.keys()), "changed": dict(sorted(changed.items())), "same_clean_audio": same_audio}

    def verify(self, slug: str, number: int) -> dict[str, Any]:
        """Every stored WAV of a build against its hash."""
        broken = []
        rows = self.manifest(slug, number)["lines"]
        for row in rows:
            for sha256 in filter(None, (row["clean_sha256"], row["processed_sha256"])):
                path = self.folder(slug) / OBJECTS / f"{sha256}.wav"
                if not path.is_file() or file_sha256(path) != sha256:
                    broken.append(store.file_stem(row))
        return {"number": number, "files": len(rows), "ok": not broken, "broken": sorted(set(broken))}

    # ---- publish ---------------------------------------------------------------------------------
    def set_target(self, slug: str, folder: str | Path) -> str:
        """Remember the folder the user picked. VoxForge writes only inside its own subfolder there."""
        path = Path(folder)
        if not path.is_absolute() or not path.is_dir():
            raise StudioError("Var olan bir klasör seçin.")
        path = path.resolve()
        if path.parent == path or path.is_relative_to(self.service.root) or self.service.root.is_relative_to(path):
            raise StudioError("Sürücü kökü veya VoxForge proje klasörü dışa aktarma yeri olamaz.")
        project = self.game._project(slug)
        with project.store.transaction() as db:
            db.execute("UPDATE project SET export_dir = ?", (str(path),))
        return str(path)

    def target(self, slug: str) -> Path | None:
        with self.game._project(slug).store.connect() as db:
            value = db.execute("SELECT export_dir FROM project").fetchone()[0]
        return Path(value) / f"{slug}-ses" if value else None

    def published(self, slug: str) -> dict[str, Any]:
        """Which build is in the chosen folder and whether its files are intact."""
        target = self.target(slug)
        if target is None or not target.is_dir():
            return {"folder": str(target) if target else None, "number": None}
        if (target / JOURNAL).is_file():
            return {"folder": str(target), "number": None, "interrupted": True}
        try:
            manifest = json.loads((target / MANIFEST).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"folder": str(target), "number": None}
        broken = [name for name, sha256 in manifest.get("files", {}).items() if not self._inside(target, name).is_file() or file_sha256(self._inside(target, name)) != sha256]
        return {"folder": str(target), "number": manifest.get("number"), "build_kind": manifest.get("build_kind"), "files": len(manifest.get("files", {})), "ok": not broken, "broken": broken[:20]}

    @staticmethod
    def _inside(folder: Path, name: str) -> Path:
        path = (folder / name).resolve()
        if not path.is_relative_to(folder.resolve()) or path == folder.resolve():
            raise StudioError("Paket kaydında geçersiz dosya yolu var.")
        return path

    def publish(self, slug: str, number: int, *, overwrite_edited: bool = False) -> dict[str, Any]:
        """Make the chosen folder hold exactly this build. Publishing an older number is the way back."""
        manifest, target = self.manifest(slug, number), self.target(slug)
        if target is None:
            raise StudioError("Önce dışa aktarma klasörünü seçin.")
        if not target.parent.is_dir():
            raise StudioError(f"Seçilen klasör yok: {target.parent}")
        check = self.verify(slug, number)
        if not check["ok"]:
            raise StudioError(f"Sürüm {number} bozuk dosya içeriyor: {', '.join(check['broken'][:5])}")
        if target.exists() and not (target / MANIFEST).is_file() and not (target / JOURNAL).is_file() and any(target.iterdir()):
            raise StudioError(f"{target} VoxForge'un hazırlamadığı dosyalar içeriyor. Başka klasör seçin.")
        target.mkdir(exist_ok=True)
        owned, wanted = self._owned(target), self._files(slug, manifest)
        found = {name: file_sha256(self._inside(target, name)) for name in wanted if self._inside(target, name).is_file()}
        foreign = [name for name, sha256 in found.items() if name not in owned and sha256 != wanted[name][0]]
        if foreign:
            raise StudioError(f"Klasörde VoxForge'a ait olmayan dosyalar var, hiçbir şey yazılmadı: {', '.join(foreign[:5])}")
        edited = [name for name, sha256 in found.items() if name in owned and sha256 not in owned[name] and sha256 != wanted[name][0]]
        if edited and not overwrite_edited:
            raise StudioError(f"Bu dosyalar dışarıda değiştirilmiş, hiçbir şey yazılmadı: {', '.join(edited[:5])}. Üzerine yazmak için onaylayın.")
        write_json_atomic(target / JOURNAL, {
            "number": number, "owned": {name: sorted({*owned.get(name, ()), *([wanted[name][0]] if name in wanted else [])}) for name in {*owned, *wanted}},
        })
        written = 0
        for name, (sha256, content) in wanted.items():
            path = self._inside(target, name)
            if found.get(name) == sha256:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_name(f".{path.name}.partial")
            if isinstance(content, Path):
                shutil.copyfile(content, temporary)
            else:
                temporary.write_bytes(content)
            if file_sha256(temporary) != sha256:
                temporary.unlink()
                raise StudioError(f"{name}: yazılan dosya doğrulanamadı.")
            os.replace(temporary, path)
            written += 1
        left = []
        for name in sorted(set(owned) - set(wanted)):
            path = self._inside(target, name)
            if path.is_file() and file_sha256(path) in owned[name]:
                path.unlink()  # yalnız VoxForge'un yazdığı ve değişmemiş dosya
            elif path.is_file():
                left.append(name)
        write_json_atomic(target / MANIFEST, {**manifest, "published_at": utc_now_iso(), "files": {name: sha256 for name, (sha256, _) in wanted.items()}})
        (target / JOURNAL).unlink()
        return {"folder": str(target), "number": number, "written": written, "unchanged": len(wanted) - written, "left_alone": left, "mock": manifest["mock"], "build_kind": manifest["build_kind"]}

    @staticmethod
    def _owned(target: Path) -> dict[str, set[str]]:
        """Files earlier publishes wrote here and the hashes they may have, also after an interrupted one."""
        owned: dict[str, set[str]] = {}
        for name, key in ((MANIFEST, "files"), (JOURNAL, "owned")):
            try:
                for path, value in json.loads((target / name).read_text(encoding="utf-8"))[key].items():
                    owned.setdefault(path, set()).update([value] if isinstance(value, str) else value)
            except (OSError, ValueError, KeyError, AttributeError):
                continue
        return owned

    def _files(self, slug: str, manifest: dict[str, Any]) -> dict[str, tuple[str, Path | bytes]]:
        objects, files = self.folder(slug) / OBJECTS, {}
        for row in manifest["lines"]:
            files[row["clean_path"]] = (row["clean_sha256"], objects / f"{row['clean_sha256']}.wav")
            if row["processed_path"]:
                files[row["processed_path"]] = (row["processed_sha256"], objects / f"{row['processed_sha256']}.wav")
        texts: dict[str, str] = {}
        for language in sorted({row["language"] for row in manifest["lines"]}):
            cues, cursor = [], 0
            for row in (row for row in manifest["lines"] if row["language"] == language):
                cues.append({"start_ms": cursor, "end_ms": cursor + row["duration_ms"], "speaker": row["character_id"], "text": row["source_text"]})
                cursor += row["duration_ms"] + REEL_GAP_MS
            texts[f"subtitles/{language}.srt"], texts[f"subtitles/{language}.vtt"] = write_srt(cues), write_vtt(cues)
        texts["lines.csv"] = self._table(manifest["lines"], MANIFEST_COLUMNS)
        if manifest["options"]["mapping"] != "none":
            texts[f"{manifest['options']['mapping']}.csv"] = self._mapping(slug, manifest)
        for name, text in texts.items():
            data = text.encode("utf-8")
            files[name] = (hashlib.sha256(data).hexdigest(), data)
        return files

    @staticmethod
    def _table(rows: Iterable[dict[str, Any]], columns: Iterable[str]) -> str:
        import csv
        import io

        handle = io.StringIO(newline="")
        writer = csv.DictWriter(handle, fieldnames=list(columns), extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows({name: store.sheet_cell(value) for name, value in row.items()} for row in rows)
        return handle.getvalue()

    def _mapping(self, slug: str, manifest: dict[str, Any]) -> str:
        """Which file belongs to which string key. A table to import by hand; no engine project is touched."""
        with self.game._project(slug).store.connect() as db:
            keys = {(row["line_id"].casefold(), row["variant"].casefold()): row for row in db.execute("SELECT line_id, variant, namespace, string_key FROM loc_entry")}
        rows = []
        for row in manifest["lines"]:
            entry = keys.get((row["line_id"].casefold(), row["variant"].casefold()))
            key, path = entry["string_key"] if entry else row["line_id"], row["processed_path"] or row["clean_path"]
            if manifest["options"]["mapping"] == "unity":
                rows.append({"Key": key, "Locale": row["language"], "Variant": row["variant"], "Character": row["character_id"], "File": path, "DurationMs": row["duration_ms"]})
            else:  # DataTable satır adı benzersiz olmalı
                rows.append({"---": store.file_stem(row), "StringKey": key, "Culture": row["language"], "Speaker": row["character_id"], "SourceFile": path, "Duration": round(row["duration_ms"] / 1000, 3)})
        return self._table(rows, rows[0])
