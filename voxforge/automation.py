"""The one contract behind the command line and the MCP adapter (VF-032 A).

Every command is a method of ``Automation``: typed arguments, JSON result. Read commands never
change anything. Write commands are a dry run unless ``execute`` is set, and those that produce or
import something also need the ``token`` of that dry run, which is only valid for the state the
caller saw. Work goes through the ordinary project queue and the one GPU lease.

There is no command for shell access, model downloads, deleting voices or models, or reading an
arbitrary file. Texts from projects and tables are returned as data and are never executed.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from pathlib import Path
from typing import Any, Callable

from voxforge.api.core import Core
from voxforge.playground.workers import WorkerError
from voxforge.processes import GpuBusy, GpuLease
from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.studio import lines as line_store
from voxforge.studio.builds import checked_options
from voxforge.studio.service import StudioError, UpgradeNeeded

READ = ("projects", "project", "models", "voices", "lines", "jobs", "quality", "takes", "localization", "builds", "check_table", "plan", "build_plan")
WRITE = ("create_project", "import_table", "voice_lines", "generate", "pause", "resume", "cancel", "choose_take", "build")
USER_ONLY = ("publish",)  # seçilen klasöre yazar; yalnız komut satırı ve masaüstü
MODES = {"off": "Kapalı", "read": "Yalnız sorgu", "write": "Sorgu ve onaylı işlem"}
MAX_LIMIT = 200
_KEY = re.compile(r"[A-Za-z0-9._-]{8,80}")


class AutomationError(StudioError):
    """User-facing automation problem."""


class Access:
    """What an outside agent may do. Off until the user turns it on; the agent cannot change it."""

    def __init__(self, folder: Path) -> None:
        self.path = folder / "access.json"

    def read(self) -> dict[str, Any]:
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        return {
            "mode": saved.get("mode") if saved.get("mode") in MODES else "off", "projects": [str(slug) for slug in saved.get("projects") or []], "folders": [str(folder) for folder in saved.get("folders") or []],
        }

    def write(self, *, mode: str | None = None, projects: list[str] | None = None, folders: list[str] | None = None) -> dict[str, Any]:
        current = self.read()
        if mode is not None:
            if mode not in MODES:
                raise AutomationError("Erişim düzeyi off, read veya write olmalı.")
            current["mode"] = mode
        if projects is not None:
            current["projects"] = sorted(set(projects))
        if folders is not None:
            checked = [Path(folder) for folder in folders]
            if not all(folder.is_absolute() and folder.is_dir() and folder.resolve().parent != folder.resolve() for folder in checked):
                raise AutomationError("İzinli klasör var olan bir klasörün tam yolu olmalı; sürücü kökü olamaz.")
            current["folders"] = sorted({str(folder.resolve()) for folder in checked})
        write_json_atomic(self.path, current)
        return current


class Automation:
    def __init__(self, core: Core, *, source: str = "cli") -> None:
        """``source`` is ``cli`` (the user's own terminal) or ``mcp`` (limited by ``Access``)."""
        self.core, self.source = core, source
        self.folder = core.studio.root / ".automation"
        self.access = Access(self.folder)
        self._lock = threading.Lock()

    # ---- gate, log and repeat protection -----------------------------------------------------------
    def call(self, name: str, arguments: dict[str, Any] | None = None, *, request: str = "") -> dict[str, Any]:
        """Run a command. The same ``request`` with the same arguments returns the first result again."""
        arguments = dict(arguments or {})
        if name not in (*READ, *WRITE, *(() if self.source == "mcp" else USER_ONLY)):
            raise AutomationError(f"Bilinmeyen komut: {name}")
        self._gate(name, arguments)
        writes = name not in READ and bool(arguments.get("execute"))
        if not writes or not request:
            return self._run(name, arguments, writes)
        if not _KEY.fullmatch(request):
            raise AutomationError("İstek kimliği 8–80 karakter; harf, rakam, nokta, tire ve alt çizgi olabilir.")
        digest = hashlib.sha256(json.dumps([name, arguments], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        path = self.folder / "requests" / f"{hashlib.sha256(request.encode()).hexdigest()}.json"
        with self._lock:
            if path.is_file():
                saved = json.loads(path.read_text(encoding="utf-8"))
                if saved["digest"] != digest:
                    raise AutomationError("Bu istek kimliği başka bir işlem için kullanılmış.")
                return {**saved["result"], "repeated": True}
            result = self._run(name, arguments, True)
            write_json_atomic(path, {"digest": digest, "at": utc_now_iso(), "result": result})
        return result

    def _gate(self, name: str, arguments: dict[str, Any]) -> None:
        if self.source != "mcp":
            return
        access = self.access.read()
        if access["mode"] == "off" or (name in WRITE and access["mode"] != "write"):
            raise AutomationError("Bu erişim VoxForge ayarlarında kapalı. Ayarlar → Yerel erişim bölümünden kullanıcı açabilir.")
        slug = arguments.get("project")
        if slug is not None and slug not in access["projects"]:
            raise AutomationError("Bu proje dış erişime açılmamış.")

    def _run(self, name: str, arguments: dict[str, Any], writes: bool) -> dict[str, Any]:
        outcome = "error"
        try:
            result = getattr(self, name)(**arguments)
            outcome = "ok"
            return result
        except TypeError as exc:
            if "argument" in str(exc):
                raise AutomationError(f"{name}: eksik veya bilinmeyen seçenek.") from exc
            raise
        finally:
            if writes or outcome == "error":
                self._log(name, arguments, outcome)

    def _log(self, name: str, arguments: dict[str, Any], outcome: str) -> None:
        """Who did what and when. No texts and no file paths."""
        self.folder.mkdir(parents=True, exist_ok=True)
        entry = {"at": utc_now_iso(), "source": self.source, "command": name, "project": arguments.get("project"), "execute": bool(arguments.get("execute")), "outcome": outcome}
        with (self.folder / "log.jsonl").open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def log(self, limit: int = 50) -> list[dict[str, Any]]:
        try:
            rows = (self.folder / "log.jsonl").read_text(encoding="utf-8").splitlines()[-limit:]
        except OSError:
            return []
        return [json.loads(row) for row in reversed(rows)]

    # ---- helpers -------------------------------------------------------------------------------------
    @staticmethod
    def _token(value: Any) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:24]

    def _file(self, file: str) -> Path:
        path = Path(file)
        if path.suffix.lower() not in (".csv", ".json"):
            raise AutomationError("Yalnız CSV veya JSON tablo okunur.")
        resolved = path.resolve()
        if self.source == "mcp" and not any(resolved.is_relative_to(Path(folder)) for folder in self.access.read()["folders"]):
            raise AutomationError("Dosya, kullanıcının izin verdiği klasörlerin dışında.")
        if not resolved.is_file() or resolved.stat().st_size > line_store.MAX_IMPORT_BYTES:
            raise AutomationError("Tablo bulunamadı veya 8 MB'tan büyük.")
        return resolved

    def _game(self, project: str) -> list[dict[str, Any]]:
        return self.core.game.lines(project)

    @staticmethod
    def _limit(value: int) -> int:
        if isinstance(value, bool) or not 1 <= int(value) <= MAX_LIMIT:
            raise AutomationError(f"limit 1 ile {MAX_LIMIT} arasında olmalı.")
        return int(value)

    # ---- read ------------------------------------------------------------------------------------------
    def projects(self) -> dict[str, Any]:
        """Projeler: tür, motor, dil ve satır sayıları."""
        allowed = set(self.access.read()["projects"]) if self.source == "mcp" else None
        found = []
        for name, slug in self.core.studio.list_projects():
            if allowed is not None and slug not in allowed:
                continue
            try:
                project, info = self.core.studio.open(slug), self.core.studio.progress(slug)
                found.append({
                    "project": slug, "name": name, "kind": project.kind, "engine": project.settings.engine_id, "language": project.settings.language, "lines": info["total"], "counts": info["counts"], "running": info["running"],
                })
            except UpgradeNeeded:
                found.append({"project": slug, "name": name, "kind": "upgrade", "note": "Kullanıcının masaüstünde yükseltme onayı gerekiyor."})
            except Exception as exc:  # noqa: BLE001 - bozuk bir proje listeyi gizlemez
                found.append({"project": slug, "name": name, "kind": "broken", "note": type(exc).__name__})
        return {"projects": found}

    def project(self, project: str) -> dict[str, Any]:
        """Tek proje: motor, karakterler ve sesleri, sayılar, kuyruğun durumu."""
        opened, info = self.core.studio.open(project), self.core.studio.progress(project)
        view = {
            "project": project, "name": opened.name, "kind": opened.kind, "engine": opened.settings.engine_id, "model": opened.settings.model_id, "language": opened.settings.language, "lines": info["total"], "counts": info["counts"],
            "running": info["running"], "voices": [{"key": voice["key"], "name": voice["name"], "version": voice["design_version"]} for voice in opened.voices().values()],
        }
        if opened.kind == "game":
            overview = self.core.game.overview(project)
            view |= {"characters": overview["characters"], "review": overview["review"], "approved": overview["approved"], "changed": overview["changed"]}
        return view

    def models(self) -> dict[str, Any]:
        """Yerel modeller: durum, dil ve yetenek. Hiçbir şey indirilmez veya yüklenmez."""
        keys = ("engine_variant", "label", "role", "status", "status_label", "runnable", "installed", "languages", "capabilities", "device", "problems")
        return {"models": [{key: item.get(key) for key in keys} for item in self.core.registry.list()], "test_voice": "mock"}

    def voices(self) -> dict[str, Any]:
        """Kayıtlı sesler ve karakter kartları; ses veya dosya yolu verilmez."""
        return {
            "voices": [{key: item.get(key) for key in ("key", "kind", "name", "seconds", "quality")} for item in self.core.library.entries()],
            "characters": [{
                "id": card["id"], "name": card["name"], "preferred": card["preferred"],
                "versions": [{key: version.get(key) for key in ("id", "language", "style", "seconds", "permission", "rating")} for version in card["versions"]],
            } for card in self.core.characters.list()],
        }

    def lines(self, project: str, language: str = "", character: str = "", state: str = "", search: str = "", limit: int = 100, offset: int = 0) -> dict[str, Any]:
        """Oyun satırları: durum, denetim sonucu, onay. ``state``: done, failed, pending, changed, review, approved, no_voice."""
        found = line_store.filter_lines(self._game(project), language=language, character=character, state=state, search=search)
        keys = ("segment_id", "line_id", "language", "variant", "character_id", "source_text", "spoken_text", "state", "error", "changed", "verdict", "approved", "needs_review", "duration_ms", "target_duration_ms", "voice_name", "selected_take")
        start = max(0, int(offset))
        return {"total": len(found), "offset": start, "lines": [{key: line[key] for key in keys} for line in found[start : start + self._limit(limit)]]}

    def jobs(self, project: str) -> dict[str, Any]:
        """Projenin kuyruğu: sayılar, bu süreç çalışıyor mu, hatalar."""
        info = self.core.studio.progress(project)
        failed = [{"segment_id": item["id"], "error": (item["error"] or "")[:300]} for item in self.core.studio.segments(project) if item["state"] == "failed"][:50]
        return {"project": project, "running_here": info["running"], "counts": info["counts"], "failed": failed}

    def quality(self, project: str, limit: int = 100) -> dict[str, Any]:
        """Biten satırların otomatik denetimi. Temiz sonuç, dinleyici onayı değildir."""
        from voxforge.studio.heatmap import board

        view = board(self.core.studio, project)
        rows = [row for row in view["lines"] if row["state"] in ("suspect", "problem", "stale", "failed", "missing")]
        return {"project": project, "counts": view["counts"], "note": view["note"], "attention": [{key: row[key] for key in ("id", "name", "character", "language", "state", "reasons", "confidence")} for row in rows[: self._limit(limit)]]}

    def takes(self, project: str, line: int) -> dict[str, Any]:
        """Bir satırın kayıtları (``segment_id``): tohum ve denetim; ``selected`` kullanılan kayıttır."""
        view = self.core.studio.take_view(project, int(line))
        return {
            "segment_id": view["id"], "selected": view["selected_take"], "can_undo": view["can_undo"],
            "takes": [{"id": take["id"], "seed": take["synthesis"].get("seed"), "verdict": (take["quality"] or {}).get("verdict"), "available": bool(take["path"])} for take in view["takes"]],
        }

    def localization(self, project: str) -> dict[str, Any]:
        """Çeviri anahtarlarının her dildeki durumu."""
        view = self.core.localization.board(project)
        return {key: view[key] for key in ("source_language", "languages", "counts", "without_entry", "same_voice_other_language")} | {"keys": len(view["entries"])}

    def builds(self, project: str) -> dict[str, Any]:
        """Numaralı ses sürümleri ve kullanıcının klasöründe duran sürüm."""
        published = self.core.builds.published(project)
        return {"builds": self.core.builds.list(project), "published": {key: published.get(key) for key in ("number", "ok", "interrupted")}}

    def check_table(self, project: str, file: str, source_language: str = "", language: str = "", namespace: str = "") -> dict[str, Any]:
        """Replik veya çeviri tablosunu projeyle karşılaştır. Hiçbir şey yazmaz, içe alma anahtarını verir."""
        path = self._file(file)
        data = path.read_bytes()
        if source_language:
            plan = self.core.localization.preview(project, data, path.name, source_language=source_language, language=language, namespace=namespace)
            return {"kind": "localization", "format": plan["format"], **{key: plan[key] for key in ("token", "counts", "warnings")}, "removed": len(plan["removed"]), "errors": [{"row": row["row"], "errors": row["errors"]} for row in plan["rows"] if row["errors"]][:50]}
        plan = self.core.game.preview_import(project, data, path.name)
        return {"kind": "lines", **{key: plan[key] for key in ("token", "counts", "warnings", "absent", "characters")}, "errors": [{"row": row["row"], "errors": row["errors"]} for row in plan["rows"] if row["errors"]][:50]}

    def plan(self, project: str, language: str = "", character: str = "", limit: int = 0) -> dict[str, Any]:
        """Üretimin denemesi: hangi satırlar ses ister, engeller, tahmini süre."""
        lines = [line for line in line_store.filter_lines(self._game(project), language=language, character=character) if line["state"] not in ("done", "queued", "running")]
        chosen = lines[:limit] if limit else lines
        view = self.core.builds.plan(project, {"languages": [language]} if language else None)
        missing = sorted({line["character_id"] for line in chosen if line["voice_key"] is None}) if view["engine"] != "mock" else []
        problems = [f"Sesi seçilmemiş karakter: {', '.join(missing)}"] if missing else []
        if view["model"].get("runnable") is False:
            problems.append(f"Model çalışmaya hazır değil: {view['model']['label']}")
        return {
            "project": project, "engine": view["engine"], "model": view["model"], "license": view["license"], "lines": len(chosen), "characters": sum(len(line["spoken_text"]) for line in chosen), "estimate": view["estimate"], "problems": problems,
            "segments": [line["segment_id"] for line in chosen], "token": self._token([project, view["engine"], [[line["segment_id"], line["cache_key"], line["state"]] for line in chosen]]),
        }

    def build_plan(self, project: str, master: str = "", denoise: bool = False, channels: int = 1, mapping: str = "none", languages: list[str] | None = None, kind: str = "final") -> dict[str, Any]:
        """Sıradaki ses sürümünün denemesi. ``kind``: final veya trial; belirteç yalnız bu tür ve bu sesler için geçerlidir."""
        options = checked_options({"master": master, "denoise": denoise, "channels": channels, "mapping": mapping, "languages": languages or []})
        view = self.core.builds.plan(project, options)
        rows = [row for row in view["rows"] if row["status"] != "same" or row["need"] != "none"]
        return {
            "kind": kind, **{key: view[key] for key in ("options", "base", "base_problem", "next", "counts", "needs", "removed", "estimate", "mock", "license", "model", "final_ready", "final_blockers")},
            "rows": [{key: row[key] for key in ("stem", "status", "reasons", "need")} for row in rows[:MAX_LIMIT]], "token": self._token([project, kind, options, view["next"], [[row["stem"], row["status"], row["need"], row["content"]] for row in view["rows"]]]),
        }

    # ---- write -----------------------------------------------------------------------------------------
    @staticmethod
    def _dry(**would: Any) -> dict[str, Any]:
        return {"dry_run": True, "executed": False, "next": "Aynı komutu execute ve buradaki token ile yeniden çağırın." if would.get("token") else "Aynı komutu execute ile yeniden çağırın.", **would}

    @staticmethod
    def _same(token: str, expected: str) -> None:
        if not token or token != expected:
            raise AutomationError("Plan belirteci yok veya proje plandan sonra değişti. Önce planı yeniden alın.")

    def create_project(self, name: str, engine: str, language: str = "tr", execute: bool = False) -> dict[str, Any]:
        """Yeni, boş oyun projesi. Motor kurulu olmalıdır (deneme sesi için ``mock``)."""
        name = " ".join((name or "").split())
        spec = self.core.studio._engine_spec(engine)
        self.core.studio._validate_language(spec, language)
        same = [slug for title, slug in self.core.studio.list_projects() if title.casefold() == name.casefold()]
        if not execute:
            return self._dry(would_create=name, engine=engine, language=language, same_name=same)
        if same:
            raise AutomationError(f"Bu adla proje var: {same[0]}")
        slug = self.core.game.create(name, engine_id=engine, language=language)
        if self.source == "mcp":  # aracın açtığı proje, aracın görebildiği projedir
            access = self.access.read()
            self.access.write(projects=[*access["projects"], slug])
        return {"executed": True, "project": slug}

    def import_table(self, project: str, file: str, token: str = "", source_language: str = "", language: str = "", namespace: str = "", execute: bool = False) -> dict[str, Any]:
        """Denetlenmiş tablonun geçerli satırlarını al. Dosyada olmayan satırlar kalır."""
        plan = self.check_table(project, file, source_language, language, namespace)
        if not execute:
            return self._dry(**plan)
        self._same(token, plan["token"])
        path = self._file(file)
        if source_language:
            return {"executed": True, "counts": self.core.localization.apply(project, path.read_bytes(), path.name, token, source_language=source_language, language=language, namespace=namespace)}
        return {"executed": True, "counts": self.core.game.apply_import(project, path.read_bytes(), path.name, token)}

    def voice_lines(self, project: str, token: str = "", languages: list[str] | None = None, execute: bool = False) -> dict[str, Any]:
        """Alınmış çeviri tablosundan ses satırlarını ekle veya güncelle. Yalnız değişen satırlar yeniden ses ister."""
        chosen = languages or self.core.localization.board(project)["languages"]
        plan = self.core.localization.lines_plan(project, chosen)
        if not execute:
            return self._dry(languages=chosen, **{key: plan[key] for key in ("token", "counts", "skipped", "resynthesis")})
        self._same(token, plan["token"])
        return {"executed": True, "counts": self.core.localization.lines_apply(project, chosen, token)}

    def generate(self, project: str, token: str = "", language: str = "", character: str = "", limit: int = 0, queue_only: bool = False, execute: bool = False) -> dict[str, Any]:
        """Planlanan satırları kuyruğa al ve tek motoru başlat. ``queue_only`` işi masaüstüne bırakır."""
        plan = self.plan(project, language, character, limit)
        if not execute:
            return self._dry(**{key: value for key, value in plan.items() if key != "segments"})
        self._same(token, plan["token"])
        if plan["problems"]:
            raise AutomationError("; ".join(plan["problems"]))
        if not plan["segments"]:
            return {"executed": True, "queued": 0, "running_here": self.core.studio.is_running(project)}
        if queue_only:
            return {"executed": True, "queued": self.core.studio.open(project).enqueue_missing(plan["segments"]), "running_here": False}
        if plan["engine"] != "mock":
            self._gpu_free()
        return {"executed": True, "queued": self.core.game.generate(project, plan["segments"]), "running_here": True}

    def _gpu_free(self) -> None:
        lease = GpuLease(self.core.manager.gpu.path)
        if self.core.manager.gpu.held:
            return
        try:
            lease.acquire()
        except GpuBusy as exc:
            raise AutomationError(str(exc)) from exc
        lease.release()

    def pause(self, project: str, execute: bool = False) -> dict[str, Any]:
        """Şu anki satırı bitir, kalanı kuyrukta beklet."""
        return {"executed": True, "waiting": self.core.studio.pause(project)} if execute else self._dry(counts=self.jobs(project)["counts"])

    def resume(self, project: str, execute: bool = False) -> dict[str, Any]:
        """Bekleyen kuyruğu sürdür."""
        if not execute:
            return self._dry(counts=self.jobs(project)["counts"])
        if self.core.studio.open(project).settings.engine_id != "mock":
            self._gpu_free()
        return {"executed": True, "waiting": self.core.studio.resume(project)}

    def cancel(self, project: str, execute: bool = False) -> dict[str, Any]:
        """Şu anki satırdan sonra dur ve kuyruğu boşalt. Biten sesler kalır."""
        return {"executed": True, "cancelled": self.core.studio.stop(project)} if execute else self._dry(counts=self.jobs(project)["counts"])

    def choose_take(self, project: str, line: int, take: int = 0, undo: bool = False, execute: bool = False) -> dict[str, Any]:
        """Bir kaydı kullanılan yap (0 = ilk üretim) veya son seçimi geri al. Kayıt silinmez."""
        view = self.takes(project, line)
        if not execute:
            return self._dry(**view)
        self.core.studio.change_take(project, int(line), self.core.studio.segment(project, int(line))["cache_key"], None if undo else int(take))
        return {"executed": True, **self.takes(project, line)}

    def build(self, project: str, token: str = "", kind: str = "final", label: str = "", master: str = "", denoise: bool = False, channels: int = 1, mapping: str = "none", languages: list[str] | None = None, execute: bool = False) -> dict[str, Any]:
        """Proje içinde sıradaki numaralı ses sürümünü oluştur. Proje klasöründen çıkmaz."""
        plan = self.build_plan(project, master, denoise, channels, mapping, languages, kind)
        if not execute:
            return self._dry(**{key: value for key, value in plan.items() if key != "rows"})
        self._same(token, plan["token"])
        return {"executed": True, **self.core.builds.create(project, plan["options"], kind=kind, label=label)}

    def publish(self, project: str, number: int, execute: bool = False) -> dict[str, Any]:
        """Bir sürümü kullanıcının önceden seçtiği klasöre yaz (eski sürüme dönüş de budur)."""
        state, target = self.core.builds.published(project), self.core.builds.target(project)
        if target is None:
            raise AutomationError("Bu proje için dışa aktarma klasörü seçilmemiş.")
        if not execute:
            return self._dry(folder=str(target), now=state.get("number"), number=int(number), check=self.core.builds.verify(project, int(number)))
        return {"executed": True, **self.core.builds.publish(project, int(number))}


def user_errors() -> tuple[type[Exception], ...]:
    from voxforge.models import ModelError

    return (StudioError, ModelError, WorkerError, GpuBusy, ValueError, KeyError)


def commands(source: str) -> dict[str, Callable[..., Any]]:
    """Name -> method, for the adapters that build their interface from the signatures."""
    names = (*READ, *WRITE, *(() if source == "mcp" else USER_ONLY))
    return {name: getattr(Automation, name) for name in names}
