"""HTTP routes for the desktop app. Loopback only, token on every call, no paths from the page.

``/api/*`` needs ``X-VoxForge-Token``; a web page cannot send that header to us without CORS,
which is never granted. The Host header is checked against DNS rebinding. ``/media/<ticket>``
serves only files VoxForge listed itself. Nothing here runs a command chosen by the client.
"""

from __future__ import annotations

import hmac
import logging
import platform
import re
import shutil
import tempfile
import uuid
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Iterator

from fastapi import Body, FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse

from voxforge.api.core import Core, Tasks, Tickets
from voxforge.api.studio_routes import add_routes
from voxforge.director import schema
from voxforge.director.llm import OllamaModel, installed_models
from voxforge.director.service import controls
from voxforge.models import ModelError
from voxforge.playground.prosody import VoxControls
from voxforge.playground.workers import BUILTIN_ENGINES, WorkerError
from voxforge.processes import GpuBusy
from voxforge.runs import RunRecordError
from voxforge.studio import timeline
from voxforge.studio.editor import MEDIA_PERMISSIONS
from voxforge.studio.service import StudioError, UpgradeNeeded
from voxforge.text import LANGUAGES
from voxforge.voices import is_design_key
from voxforge.voices.characters import PERMISSIONS, STYLES

VERSION = "1.0.0-rc.1"
TOKEN_HEADER = "x-voxforge-token"
MAX_UPLOAD = 8 * 1024**3
MAX_TEXT_UPLOAD = 200 * 1024**2
USER_ERRORS = (StudioError, ModelError, WorkerError, GpuBusy, RunRecordError, ValueError, KeyError)
CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; media-src 'self'; connect-src 'self'; font-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
log = logging.getLogger("voxforge.api")

J = Body(default_factory=dict)


def describe(exc: Exception) -> str:
    if isinstance(exc, KeyError):
        return f"Eksik veya bilinmeyen alan: {exc.args[0] if exc.args else exc}"
    if isinstance(exc, USER_ERRORS):
        return str(exc)
    log.exception("Beklenmeyen hata", exc_info=exc)
    return f"Beklenmeyen hata: {type(exc).__name__}. Ayrıntı Geliştirici sayfasındaki günlükte."


def quality_view(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """Verdict, findings in words and the places on the recording they belong to."""
    if not report:
        return None
    marks = [
        {"start_ms": round(p["start"] * 1000), "end_ms": round(p["end"] * 1000), "kind": p["boundary"], "word": p.get("word")}
        for p in report.get("pauses") or [] if p["boundary"] == "mid_word" or (p["boundary"] == "word" and p.get("planned") is None and p["end"] - p["start"] > 0.6)
    ]
    return {
        "verdict": report.get("verdict"), "label": report.get("verdict_label") or report.get("verdict"), "asr_checked": bool(report.get("asr_checked")),
        "findings": [{key: item.get(key) for key in ("code", "label", "severity", "confidence", "message")} for item in report.get("findings") or []],
        "marks": marks, "heard": (report.get("asr") or {}).get("text"),
        "metrics": {key: (report.get("metrics") or {}).get(key) for key in ("cer", "wer", "lufs", "true_peak_dbtp", "similarity")},
    }


def create_app(core: Core, token: str, *, port: int | None = None, static: Path | None = None, login_code: str | None = None) -> FastAPI:
    from voxforge.ui_paths import gradio_allowed_paths

    app = FastAPI(title="VoxForge", docs_url=None, redoc_url=None, openapi_url=None)
    tickets = Tickets([Path(p) for p in gradio_allowed_paths(core.studio.root, core.playground.root)])
    tasks = Tasks(describe)
    login = {"code": login_code}
    studio, game, director, editor, dub = core.studio, core.game, core.director, core.editor, core.dub

    # ---- boundary --------------------------------------------------------------------------------
    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        allowed = {f"{name}:{port}" for name in ("127.0.0.1", "localhost")} if port else {"127.0.0.1", "localhost", "testserver"}
        path = request.url.path
        if host not in allowed:
            return JSONResponse({"error": "Bu adres kabul edilmiyor."}, status_code=403)
        if path.startswith("/api/") and path != "/api/session":
            if not hmac.compare_digest(request.headers.get(TOKEN_HEADER, "").encode(), token.encode()):
                return JSONResponse({"error": "Oturum geçersiz. VoxForge'u yeniden açın."}, status_code=401)
        length = request.headers.get("content-length", "0")
        if not length.isdigit() or int(length) > MAX_UPLOAD:
            return JSONResponse({"error": "Dosya çok büyük."}, status_code=413)
        response = await call_next(request)
        response.headers.update({
            "Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Resource-Policy": "same-origin",
        })
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    async def failed(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"error": describe(exc)}, status_code=400 if isinstance(exc, USER_ERRORS) else 500)

    for kind in (*USER_ERRORS, Exception):
        app.add_exception_handler(kind, failed)

    @contextmanager
    def received(upload: UploadFile, limit: int = MAX_TEXT_UPLOAD) -> Iterator[Path]:
        """The upload as a scratch file with a safe name; removed afterwards."""
        suffix = Path(upload.filename or "").suffix.lower()
        if not re.fullmatch(r"\.[a-z0-9]{1,8}", suffix):
            raise StudioError("Dosya uzantısı tanınmadı.")
        with tempfile.TemporaryDirectory(prefix="voxforge-upload-") as folder:
            stem = re.sub(r"[^\w\- ]", "_", Path((upload.filename or "dosya").replace("\\", "/")).stem)[:80] or "dosya"
            target, size = Path(folder) / f"{stem}{suffix}", 0
            with target.open("wb") as handle:
                while block := upload.file.read(1024 * 1024):
                    size += len(block)
                    if size > limit:
                        raise StudioError("Dosya çok büyük.")
                    handle.write(block)
            yield target

    @app.post("/api/session")
    def session(body: dict = J) -> dict:
        """Browser fallback: the one-time code in the opened address becomes the token."""
        if not login["code"] or not hmac.compare_digest(str(body.get("code", "")).encode(), login["code"].encode()):
            raise StudioError("Bu bağlantı kullanılmış veya geçersiz. VoxForge'u yeniden başlatın.")
        login["code"] = None
        return {"token": token}

    @app.get("/media/{ticket}")
    def media(ticket: str, download: int = 0) -> FileResponse:
        path = tickets.path(ticket)
        return FileResponse(path, filename=path.name if download else None, headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/reveal/{ticket}")
    def reveal(ticket: str) -> dict:
        """Used by the desktop shell to show a finished export in Explorer."""
        return {"path": str(tickets.path(ticket))}

    # ---- views -----------------------------------------------------------------------------------
    def engines() -> list[dict[str, Any]]:
        items = []
        for model in core.registry.list():
            if model["status"] == "INVALID" and "capabilities" not in model:
                continue
            caps = model["capabilities"]
            items.append({
                "id": model["engine_variant"], "label": model["label"], "role": model["role"], "languages": model["languages"], "capabilities": caps,
                "status": model["status"], "status_label": model["status_label"], "runnable": model["runnable"], "device": model["device"],
                "presets": model["engine_variant"] == "voxcpm2", "needs_reference": bool(caps.get("clone_required")),
            })
        items.append({
            "id": "mock", "label": "Deneme sesi (TEST)", "role": "test", "languages": list(LANGUAGES), "capabilities": {}, "status": "MOCK", "status_label": "TEST: gerçek ses değil",
            "runnable": True, "device": "cpu", "presets": False, "needs_reference": False,
        })
        return items

    def segment_view(item: dict[str, Any]) -> dict[str, Any]:
        keys = (
            "id", "ord", "paragraph", "chapter_id", "source_text", "spoken_text", "language", "voice_id", "style", "state", "error", "duration_s", "gain_db", "pause_s",
            "selected_take", "cache_key", "audio_sha256", "split_from", "timeline_start_s",
        )
        return {**{key: item.get(key) for key in keys}, "audio": tickets.issue(item.get("audio_path"))}

    def voice_view(item: dict[str, Any]) -> dict[str, Any]:
        return {"key": item["key"], "name": item["name"], "design_version": item["design_version"], "preset": item["preset"], "audio": tickets.issue(item["reference_path"])}

    def line_view(item: dict[str, Any]) -> dict[str, Any]:
        view = {key: value for key, value in item.items() if key not in ("audio_path", "quality", "synthesis")}
        return {**view, "audio": tickets.issue(item["audio_path"]), "quality": quality_view(item["quality"])}

    def reference_of(key: str | None) -> Path | None:
        return core.library.reference(key) if key else None

    def ids(body: dict[str, Any], name: str = "segments") -> list[int]:
        value = body.get(name)
        if not isinstance(value, list) or not value or any(isinstance(n, bool) or not isinstance(n, int) for n in value):
            raise StudioError("Önce satır seçin.")
        return value

    def preset_of(engine_id: str | None, key: str | None) -> dict[str, Any]:
        if (engine_id or "voxcpm2") != "voxcpm2" or not key:
            return {}
        return core.playground.presets.get(key).controls.engine_settings()

    # ---- general ---------------------------------------------------------------------------------
    @app.get("/api/state")
    def state() -> dict:
        disk = shutil.disk_usage(core.studio.root if core.studio.root.is_dir() else core.studio.root.parent)
        return {
            "version": VERSION, "languages": LANGUAGES, "engines": engines(), "default_engine": "voxcpm2",
            "worker": core.manager.status(), "tasks": tasks.running(), "queues": queues(), "disk_free": disk.free, "settings": core.settings(),
            "presets": [{"key": key, "name": preset.name} for key, preset in core.playground.presets.all().items()],
            "permissions": {"media": MEDIA_PERMISSIONS, "voice": PERMISSIONS}, "styles": STYLES,
            "director": {"kinds": schema.KINDS, "emotions": schema.EMOTIONS, "deliveries": schema.DELIVERIES, "tempos": schema.TEMPOS, "narrator": schema.NARRATOR},
        }

    def queues(everything: bool = False) -> list[dict[str, Any]]:
        """Projects with work in the one production queue; ``everything`` adds paused and failed ones."""
        result = []
        for name, slug in studio.list_projects():
            running = studio.is_running(slug)
            if not running and not everything:
                continue
            try:
                info, kind = studio.progress(slug), studio.open(slug).kind
            except Exception:  # noqa: BLE001 - açılamayan proje proje listesinde açıklanır
                continue
            counts = info["counts"]
            if running or counts.get("queued") or counts.get("failed"):
                result.append({"slug": slug, "name": name, "kind": kind, "running": running, "counts": counts, "total": info["total"], "error": info.get("worker_error")})
        return result

    @app.get("/api/jobs")
    def jobs() -> dict:
        return {"tasks": tasks.recent(), "queues": queues(True), "exports": [{key: value for key, value in job.view().items() if key != "result"} for job in reversed(list(editor._jobs.values())[-6:])]}

    @app.get("/api/tasks/{task_id}")
    def task(task_id: str) -> dict:
        return tasks.view(task_id)

    @app.post("/api/tasks/{task_id}/stop")
    def task_stop(task_id: str) -> dict:
        return tasks.stop(task_id)

    @app.post("/api/settings")
    def settings(change: dict = J) -> dict:
        return core.settings(change)

    @app.post("/api/engine/unload")
    def unload() -> dict:
        return {"engine": core.manager.unload()}

    @app.get("/api/developer")
    def developer() -> dict:
        logs = sorted((core.playground.root / "logs").glob("*.log"), key=lambda path: path.stat().st_mtime, reverse=True)[:6]
        tails = []
        for path in logs:
            with path.open("rb") as handle:
                handle.seek(max(0, path.stat().st_size - 6000))
                tails.append({"name": path.name, "tail": handle.read().decode("utf-8", "replace")})
        tools = {name: bool(shutil.which(name)) for name in ("ffmpeg", "ffprobe", "ollama")}
        return {
            "version": VERSION, "python": platform.python_version(), "worker": core.manager.status(), "tasks": tasks.running(), "tools": tools, "logs": tails,
            "folders": {
                "Projeler": str(core.studio.root), "Hızlı ses": str(core.playground.root), "Modeller": str(core.registry.models_root), "Çalışma ortamları": str(core.registry.runtimes_root),
            },
        }

    # ---- projects --------------------------------------------------------------------------------
    @app.get("/api/projects")
    def projects() -> list:
        result = []
        for name, slug in studio.list_projects():
            try:
                project = studio.open(slug)
                info = studio.progress(slug)
                result.append({
                    "slug": slug, "name": name, "kind": project.kind, "engine": project.settings.engine_id, "language": project.settings.language, "total": info["total"],
                    "counts": info["counts"], "running": info["running"], "duration_s": info["duration_s"], "changed_at": (studio.project_dir(slug) / "project.sqlite").stat().st_mtime,
                })
            except UpgradeNeeded:
                info = studio.upgrade_info(slug)
                result.append({
                    "slug": slug, "name": name, "kind": "upgrade", "upgrade": {key: value for key, value in info.items() if key != "folder"}, "total": 0, "counts": {}, "running": False,
                    "duration_s": 0, "changed_at": (studio.project_dir(slug) / "project.sqlite").stat().st_mtime,
                })
            except Exception as exc:  # noqa: BLE001 - bozuk bir proje listeyi gizlemez
                result.append({"slug": slug, "name": name, "kind": "broken", "error": describe(exc), "total": 0, "counts": {}, "running": False, "duration_s": 0, "changed_at": 0})
        return sorted(result, key=lambda item: item["changed_at"], reverse=True)

    @app.post("/api/projects")
    def create_project(
        name: str = Form(""), text: str = Form(""), engine: str = Form("voxcpm2"), language: str = Form("tr"), voice: str = Form(""), preset: str = Form(""),
        lexicon: str = Form(""), segmentation: str = Form("classic"), document: UploadFile | None = File(None),
    ) -> dict:
        def make(path: Path | None) -> str:
            reference = reference_of(voice) if engine != "mock" else None
            return studio.create(name, text, reference, preset_of(engine, preset), lexicon, engine_id=engine, document=path, language=language, segmentation=segmentation)

        if document is None:
            return {"slug": make(None), "warnings": []}
        with received(document) as path:
            slug = make(path)
        warnings = ["PDF düzeni metne çevrildi; sütun ve dipnot sırası karışabilir. Üretimden önce metni okuyun."] if path.suffix == ".pdf" else []
        return {"slug": slug, "warnings": warnings}

    @app.get("/api/projects/{slug}/upgrade")
    def upgrade_info(slug: str) -> dict:
        return studio.upgrade_info(slug)

    @app.post("/api/projects/{slug}/upgrade")
    def upgrade(slug: str, body: dict = J) -> dict:
        action = body.get("action")
        if action == "upgrade":
            return studio.upgrade(slug)
        if action == "rollback":
            return studio.roll_back(slug, int(body["version"]))
        raise StudioError("Bilinmeyen işlem.")

    @app.post("/api/restore")
    def restore(name: str = Form(""), bundle: UploadFile = File(...)) -> dict:
        with received(bundle, MAX_UPLOAD) as path:
            return {"slug": studio.restore(path, name or path.stem)}

    @app.post("/api/projects/{slug}/backup")
    def backup(slug: str) -> dict:
        return tasks.start("disk", "Yedekleme", lambda: file_result(studio.backup(slug)))

    def file_result(path: Path) -> dict[str, Any]:
        return {"name": Path(path).name, "ticket": tickets.issue(path), "bytes": Path(path).stat().st_size}

    @app.get("/api/projects/{slug}")
    def project_view(slug: str) -> dict:
        project, snapshot = studio.open(slug), studio.snapshot(slug)
        settings = project.settings
        return {
            **{key: value for key, value in snapshot.items() if key != "segments"}, "slug": slug, "name": project.name, "kind": project.kind, "engine": settings.engine_id, "language": settings.language,
            "segments": [segment_view(item) for item in snapshot["segments"]], "voices": [voice_view(item) for item in studio.voices(slug)],
            "chapters": [{"id": key, "title": title} for key, title in studio.chapters(slug)], "lexicon": studio.lexicon_text(slug),
        }

    @app.post("/api/projects/{slug}/run")
    def run(slug: str, body: dict = J) -> dict:
        action = body.get("action")
        if action == "start":
            return {"count": studio.start_segments(slug, ids(body)) if body.get("segments") else studio.start(slug, chapter_id=body.get("chapter"))}
        if action not in ("stop", "pause", "resume"):
            raise StudioError("Bilinmeyen işlem.")
        return {"count": getattr(studio, action)(slug)}

    @app.post("/api/projects/{slug}/segments")
    def change_segments(slug: str, body: dict = J) -> dict:
        chosen, changes = ids(body), body.get("changes") or {}
        unknown = set(changes) - {"source", "spoken", "language", "voice", "mix"}
        if unknown or not changes:
            raise StudioError("Bilinmeyen değişiklik.")
        if len(chosen) > 1 and {"source", "spoken"} & set(changes):
            raise StudioError("Metin tek satırda değiştirilir.")
        if "source" in changes:
            studio.update_source(slug, chosen[0], str(changes["source"]))
        if "spoken" in changes:
            studio.set_spoken(slug, chosen[0], str(changes["spoken"]))
        if "language" in changes:
            studio.set_language(slug, chosen, changes["language"] or None)
        if "voice" in changes:
            studio.assign_voice(slug, chosen, changes["voice"] or None)
        if "mix" in changes:
            mix = changes["mix"]
            for key in chosen:
                studio.change_mix(slug, key, None if mix is None else (float(mix["gain_db"]), None if mix.get("pause_s") is None else float(mix["pause_s"])))
        return {"changed": len(chosen)}

    @app.get("/api/projects/{slug}/segments/{segment_id}/takes")
    def takes(slug: str, segment_id: int) -> dict:
        item = studio.take_view(slug, segment_id)
        return {
            **segment_view(item), "job": item["job"], "can_undo": item["can_undo"],
            "takes": [
                {"id": take["id"], "audio": tickets.issue(take["path"]), "quality": quality_view(take["quality"]), "seed": take["synthesis"].get("seed"), "audio_seconds": take["synthesis"].get("audio_seconds"), "rtf": take["synthesis"].get("rtf")}
                for take in item["takes"]
            ],
        }

    @app.post("/api/projects/{slug}/segments/{segment_id}/takes")
    def take_action(slug: str, segment_id: int, body: dict = J) -> dict:
        action, key = body.get("action"), str(body.get("cache_key") or "")
        if action == "new":
            studio.start_take(slug, segment_id, key)
        elif action == "choose":
            studio.change_take(slug, segment_id, key, int(body["take"]))
        elif action == "undo":
            studio.change_take(slug, segment_id, key, None)
        elif action == "check":
            return tasks.start("quality", "Ses denetimi", lambda: studio.check_take(slug, segment_id, key, int(body["take"])))
        else:
            raise StudioError("Bilinmeyen işlem.")
        return {"ok": True}

    @app.post("/api/projects/{slug}/voices")
    def add_voice(slug: str, body: dict = J) -> dict:
        project, key = studio.open(slug), str(body.get("voice") or "")
        preset = preset_of(project.settings.engine_id, body.get("preset"))
        name = str(body.get("name") or "")
        if body.get("card"):
            return {"key": director.link_version(slug, str(body["card"]), key, preset)}
        if is_design_key(key):
            return {"key": studio.add_designed_voice(slug, name, key.split(":", 1)[1], preset)}
        return {"key": studio.add_voice(slug, name, reference_of(key), preset)}

    @app.put("/api/projects/{slug}/lexicon")
    def lexicon(slug: str, body: dict = J) -> dict:
        return {"changed": studio.update_lexicon(slug, str(body.get("text") or ""))}

    # ---- game voice ------------------------------------------------------------------------------
    @app.post("/api/game")
    def create_game(body: dict = J) -> dict:
        return {"slug": game.create(str(body.get("name") or ""), engine_id=body.get("engine"), language=body.get("language") or "tr")}

    @app.get("/api/game/{slug}")
    def game_view(slug: str, language: str = "", character: str = "", state: str = "", search: str = "") -> dict:
        overview = game.overview(slug)
        overview["voices"] = [voice_view(item) for item in overview["voices"]]
        return {**overview, "slug": slug, "lines": [line_view(item) for item in game.lines(slug, language=language, character=character, state=state, search=search)]}

    @app.post("/api/game/{slug}/import")
    def game_import(slug: str, table: UploadFile = File(...), token: str = Form("")) -> dict:
        with received(table) as path:
            data = path.read_bytes()
        return game.apply_import(slug, data, path.name, token) if token else game.preview_import(slug, data, path.name)

    @app.post("/api/game/{slug}/action")
    def game_action(slug: str, body: dict = J) -> dict:
        action = body.get("action")
        if action == "assign":
            return {"changed": game.assign_character(slug, str(body["character"]), body.get("voice") or None)}
        if action == "notes":
            return {"changed": game.update_notes(slug, ids(body), body["changes"])}
        if action == "approve":
            return {"changed": game.approve(slug, ids(body), bool(body.get("approved", True)))}
        if action == "generate":
            return {"count": game.generate(slug, ids(body) if body.get("segments") else None)}
        if action == "retry":
            return {"count": game.retry_failed(slug)}
        if action == "effect":
            game.save_effect(slug, str(body["key"]), str(body["label"]), body["chain"])
            return {"ok": True}
        if action == "table":
            return file_result(game.export_table(slug, ".json" if body.get("format") == "json" else ".csv"))
        if action == "export":
            chosen = ids(body) if body.get("segments") else None

            def work() -> dict[str, Any]:
                report = game.export(slug, chosen, channels=int(body.get("channels", 1)), only_approved=bool(body.get("only_approved")), reel=bool(body.get("reel", True)))
                folder = Path(report["folder"])
                return {"name": folder.name, "lines": report["lines"], "needs_review": report["needs_review"], "mock": report["mock"], "ticket": tickets.issue(folder / "manifest.json")}

            return tasks.start("export", "Oyun paketi", work)
        raise StudioError("Bilinmeyen işlem.")

    @app.get("/api/game/{slug}/derivative/{segment_id}")
    def game_derivative(slug: str, segment_id: int) -> dict:
        line = next((item for item in game.lines(slug) if item["segment_id"] == segment_id), None)
        if line is None:
            raise StudioError("Satır bulunamadı.")
        found = game.derivative(slug, line)
        return {"audio": tickets.issue(found["path"] if found else line["audio_path"]), "effect": line["device_preset"]}

    # ---- director --------------------------------------------------------------------------------
    @app.get("/api/director/{slug}")
    def director_view(slug: str) -> dict:
        project = studio.open(slug)
        audio = {item["id"]: tickets.issue(item["audio_path"]) for item in project.segments()}
        return {
            "lines": [{**line, "audio": audio.get(line["segment_id"])} for line in director.plan(slug)], "history": director.history(slug), "controls": controls(project.settings.engine_id), "voices": [voice_view(item) for item in studio.voices(slug)],
            "models": installed_models(), "characters": sorted(core.characters.names()),
        }

    @app.post("/api/director/{slug}")
    def director_action(slug: str, body: dict = J) -> Any:
        action = body.get("action")
        if action == "analyse":
            return director.analyse(slug)
        if action == "model":
            name = str(body.get("model") or "")
            if name not in {item["name"] for item in installed_models()}:
                raise StudioError("Bu model bilgisayarda kurulu değil.")
            return tasks.start("llm", "Yerel model önerisi", lambda: director.suggest_with_model(slug, OllamaModel(name), body.get("segments") or None))
        if action == "edit":
            return director.edit(slug, int(body["segment"]), body["changes"])
        if action == "approve":
            return director.approve(slug, ids(body), use_style=bool(body.get("use_style")), use_variants=bool(body.get("use_variants")))
        if action == "status":
            return {"changed": director.set_status(slug, ids(body), str(body["status"]))}
        if action == "split":
            return {"segments": director.split(slug, int(body["segment"]), body.get("cuts"))}
        if action == "join":
            return {"segment": director.join(slug, int(body["segment"]))}
        if action in ("undo", "redo"):
            return getattr(director, action)(slug)
        raise StudioError("Bilinmeyen işlem.")

    # ---- editor ----------------------------------------------------------------------------------
    @app.get("/api/editor/{slug}")
    def editor_view(slug: str, chapter: int | None = None) -> dict:
        return editor.view(slug, chapter)

    @app.post("/api/editor/{slug}")
    def editor_action(slug: str, body: dict = J) -> Any:
        action = body.get("action")
        if action == "edit":
            editor.edit(slug, body["changes"], str(body.get("label") or "Düzenleme")[:80])
            return {"ok": True}
        if action in ("undo", "redo"):
            return getattr(editor, action)(slug)
        if action == "snap":
            return {"ms": editor.snap(slug, int(body["segment"]), int(body["ms"]))}
        if action == "preview":
            result = editor.preview(slug, int(body["start_ms"]), int(body["end_ms"]), chapter_id=body.get("chapter"), variant=str(body.get("variant") or "proposed"))
            return {**{key: value for key, value in result.items() if key != "path"}, "audio": tickets.issue(result["path"])}
        if action == "export":
            return editor.start_export(
                slug, chapter_id=body.get("chapter"), audio_format=str(body.get("format") or "wav"), channels=int(body.get("channels", 2)), each_chapter=bool(body.get("each_chapter")),
            )
        raise StudioError("Bilinmeyen işlem.")

    @app.get("/api/editor/{slug}/peaks")
    def editor_peaks(slug: str, segment: int | None = None, media: int | None = None) -> dict:
        return editor.peaks(slug, segment, media)

    @app.post("/api/editor/{slug}/media")
    def editor_media(slug: str, permission: str = Form(""), sound: UploadFile = File(...)) -> dict:
        with received(sound, MAX_UPLOAD) as path:
            return editor.add_media(slug, path, permission)

    def export_view(job: Any) -> dict[str, Any]:
        view = job.view()
        if view["result"]:
            view["result"] = [
                {**{key: item.get(key) for key in ("format", "duration_s", "reused", "limited", "over_samples", "warnings")}, "name": Path(item["path"]).name, "ticket": tickets.issue(item["path"])}
                for item in view["result"]
            ]
        return view

    @app.get("/api/exports/{job_id}")
    def export_state(job_id: str) -> dict:
        return export_view(editor.job(job_id))

    @app.post("/api/exports/{job_id}/cancel")
    def export_cancel(job_id: str) -> dict:
        job = editor.job(job_id)
        job.cancel()
        job.wait(30)
        return export_view(job)

    # ---- dubbing ---------------------------------------------------------------------------------
    @app.post("/api/dub")
    def dub_create(
        name: str = Form(""), original: str = Form("en"), language: str = Form("tr"), engine: str = Form("voxcpm2"), source: UploadFile = File(...),
    ) -> dict:
        suffix = Path(source.filename or "").suffix.lower()
        if suffix in (".srt", ".vtt"):
            with received(source) as path:
                cues, warnings = dub.read_cues(path.read_bytes())
            return {"slug": dub.create(name, cues, original_language=original, language=language, engine_id=engine), "warnings": warnings}
        if core.quality.asr is None:
            raise StudioError("Konuşma tanıma hazır değil. SRT veya VTT dosyası verin.")
        folder = Path(tempfile.mkdtemp(prefix="voxforge-dub-"))
        with received(source, MAX_UPLOAD) as path:
            kept = folder / path.name
            shutil.move(path, kept)

        def work() -> dict[str, Any]:
            try:
                found = dub.transcribe(kept, original, core.quality.asr)
                return {"slug": dub.create(name, found, original_language=original, language=language, engine_id=engine), "warnings": ["Metin konuşma tanımadan geldi. Çeviriden önce okuyup düzeltin."]}
            finally:
                shutil.rmtree(folder, ignore_errors=True)

        return {"task": tasks.start("quality", "Konuşma tanıma", work)}

    @app.get("/api/dub/{slug}")
    def dub_view(slug: str) -> dict:
        project = studio.open(slug)
        segments = {item["id"]: segment_view(item) for item in project.segments()}
        return {
            "name": project.name, "engine": project.settings.engine_id, "language": project.settings.language, "running": studio.is_running(slug), "voices": [voice_view(item) for item in studio.voices(slug)],
            "tempo_range": timeline.TEMPO_RANGE, "slots": [{**slot, "audio": segments[slot["segment_id"]]["audio"], "error": segments[slot["segment_id"]]["error"]} for slot in dub.slots(slug)],
        }

    @app.post("/api/dub/{slug}")
    def dub_action(slug: str, body: dict = J) -> dict:
        action = body.get("action")
        if action == "translate":
            return {"changed": dub.translate(slug, {int(key): str(value) for key, value in body["texts"].items()})}
        if action == "fit":
            return dub.fit(slug, ids(body))
        if action == "generate":
            return {"count": dub.generate(slug, ids(body) if body.get("segments") else None)}
        raise StudioError("Bilinmeyen işlem.")

    @app.post("/api/dub/{slug}/translation")
    def dub_translation(slug: str, subtitles: UploadFile = File(...)) -> dict:
        with received(subtitles) as path:
            return dub.import_translation(slug, path.read_bytes())

    # ---- voices ----------------------------------------------------------------------------------
    @app.get("/api/voices")
    def voices() -> dict:
        items = [
            {**{key: item.get(key) for key in ("key", "kind", "name", "created_at", "seconds", "quality", "warning", "description", "text")}, "audio": tickets.issue(item["reference"])}
            for item in core.library.entries()
        ]
        cards = [
            {**card, "versions": [{**{key: value for key, value in version.items() if key != "wav"}, "audio": tickets.issue(version["wav"])} for version in card["versions"]]}
            for card in core.characters.list()
        ]
        return {"voices": items, "broken": len(core.library.broken_profiles()), "characters": cards}

    @app.post("/api/voices")
    def voice_create(name: str = Form(""), permission: bool = Form(False), audio: UploadFile = File(...)) -> dict:
        with received(audio) as path:
            return {"key": core.library.create_profile(name, str(path), permission)}

    @app.post("/api/voices/rename")
    def voice_rename(body: dict = J) -> dict:
        core.library.rename(str(body["key"]), str(body.get("name") or ""))
        return {"ok": True}

    @app.post("/api/voices/usages")
    def voice_usages(body: dict = J) -> dict:
        return {"text": core.library.describe_usages(core.library.usages(str(body["key"]))), "token": core.library.confirm_token(str(body["key"]))}

    @app.post("/api/voices/delete")
    def voice_delete(body: dict = J) -> dict:
        """Moves the voice to VoxForge's own trash; the user types the shown name to confirm."""
        core.library.delete(str(body["key"]), str(body.get("confirmation") or ""), force=bool(body.get("force")))
        return {"ok": True}

    @app.post("/api/design")
    def design(body: dict = J) -> dict:
        def work() -> dict[str, Any]:
            result = studio.preview_design(str(body.get("description") or ""), str(body.get("text") or ""), int(body.get("seed", 42)))
            return {"id": result["id"], "audio": tickets.issue(result["wav"]), "seed": result["seed"]}

        return tasks.start("voice", "Ses tasarımı", work)

    @app.post("/api/design/{preview_id}")
    def design_save(preview_id: str, body: dict = J) -> dict:
        saved = studio.save_design(preview_id, str(body.get("name") or ""))
        return {"key": f"design:{saved['id']}"}

    @app.post("/api/characters")
    def character_action(body: dict = J) -> dict:
        action, card = body.get("action"), str(body.get("card") or "")
        library = core.characters
        if action == "create":
            return {"id": library.create(str(body.get("name") or ""), aliases=body.get("aliases") or [], description=str(body.get("description") or ""))["id"]}
        if action == "update":
            return {"revision": library.update(card, int(body["revision"]), **{key: body[key] for key in ("name", "aliases", "description") if key in body})["revision"]}
        if action == "version":
            source = reference_of(str(body["voice"]))
            return {"id": library.add_version(card, source, language=str(body["language"]), style=str(body.get("style") or "neutral"), transcript=str(body.get("transcript") or ""), permission=str(body.get("permission") or ""), source=str(body.get("source") or ""))["id"]}
        if action == "prefer":
            library.prefer(card, str(body["language"]), str(body["version"]))
        elif action == "rate":
            library.rate(card, str(body["version"]), identity=body.get("identity"), emotion=body.get("emotion"))
        elif action == "archive":
            library.archive(card)
        else:
            raise StudioError("Bilinmeyen işlem.")
        return {"ok": True}

    # ---- quick voice -----------------------------------------------------------------------------
    def record_view(record: dict[str, Any]) -> dict[str, Any]:
        settings = record.get("settings") or {}
        return {
            **{key: record.get(key) for key in ("id", "created_at", "label", "engine", "variant", "text", "language", "timing", "device")}, "profile": record.get("profile"),
            "seed": settings.get("seed"), "audio": tickets.issue(record.get("wav")), "quality": quality_view(core.quality.report(record["id"])), "mock": record.get("engine") == "mock",
        }

    @app.get("/api/quick")
    def quick_history() -> list:
        return [record_view(record) for record in core.playground.history()]

    @app.post("/api/quick")
    def quick(body: dict = J) -> dict:
        engine = str(body.get("engine") or "voxcpm2")
        variant = "chatterbox-default" if engine == "chatterbox-v3" else engine
        vox = body.get("controls") if engine == "voxcpm2" else None
        preset = body.get("preset") if engine == "voxcpm2" else None
        settings = VoxControls.from_dict(vox) if vox else core.playground.presets.get(preset).controls if preset else None
        device = "cpu" if engine == "mock" else "cuda" if engine in BUILTIN_ENGINES else core.registry.device(engine)
        seed = body.get("seed")

        def work() -> dict[str, Any]:
            extra = {} if seed in (None, "") else {"seed": int(seed)}
            return record_view(core.playground.generate(
                str(body.get("text") or ""), variant, str(body.get("voice") or "") or None, device=device, controls=settings, preset_key=preset if not vox else None,
                language=str(body.get("language") or "tr"), **extra,
            ))

        return tasks.start("voice", "Hızlı ses", work)

    @app.post("/api/quick/{record_id}/check")
    def quick_check(record_id: str) -> dict:
        return tasks.start("quality", "Ses denetimi", lambda: quality_view(core.quality.check(record_id, force=True)))

    @app.get("/api/peaks/{ticket}")
    def ticket_peaks(ticket: str) -> dict:
        path = tickets.path(ticket)
        if path.suffix.lower() != ".wav":
            raise StudioError("Dalga biçimi yalnız WAV için çizilir.")
        info = path.stat()
        name = uuid.uuid5(uuid.NAMESPACE_URL, f"{path}|{info.st_mtime_ns}|{info.st_size}").hex
        try:
            return timeline.peaks(path, name, core.playground.root / "peaks")
        except Exception as exc:
            raise StudioError("Dalga biçimi çıkarılamadı.") from exc

    # ---- models ----------------------------------------------------------------------------------
    @app.get("/api/models")
    def models() -> dict:
        free = shutil.disk_usage(core.registry.models_root if core.registry.models_root.is_dir() else Path(core.registry.models_root.anchor)).free
        return {"models": core.registry.list(), "folder": str(core.registry.models_root), "disk_free": free}

    @app.post("/api/models/{variant}")
    def model_action(variant: str, body: dict = J) -> dict:
        action = body.get("action")
        if action == "check":
            return tasks.start("disk", "Model denetimi", lambda: core.registry.check(variant, hashes=True))
        if action == "folder":
            return core.registry.select_path(variant, body.get("folder") or None)
        if action == "device":
            core.registry.select_device(variant, str(body["device"]))
            return core.registry.check(variant)
        raise StudioError("Bilinmeyen işlem.")

    add_routes(app, core, tickets, tasks, SimpleNamespace(received=received, ids=ids, file_result=file_result, reference_of=reference_of, preset_of=preset_of, engines=engines))

    # ---- page ------------------------------------------------------------------------------------
    @app.get("/api/{rest:path}")
    def unknown(rest: str) -> JSONResponse:
        return JSONResponse({"error": "Bilinmeyen adres."}, status_code=404)

    root = Path(static).resolve() if static else None

    @app.get("/{name:path}")
    def page(name: str):
        if root is None or not (root / "index.html").is_file():
            return JSONResponse({"error": "Arayüz derlenmemiş. desktop klasöründe 'npm run build' çalıştırın."}, status_code=404)
        target = (root / (name or "index.html")).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            target = root / "index.html"
        return FileResponse(target, headers={"Cache-Control": "no-cache"})

    app.state.core, app.state.tasks, app.state.tickets = core, tasks, tickets
    return app
