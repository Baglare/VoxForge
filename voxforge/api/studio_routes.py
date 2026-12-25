"""Routes for localization, builds, quality map, dictionary, recording, listening rooms and local access.

Same boundary as ``app.py``: the page sends identifiers and texts; every file it gets back is a
ticket for something VoxForge wrote. Work that touches the GPU or the recogniser runs on the one
background lane it belongs to. Each change is a separate request the user made.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import Body, FastAPI, File, Form, UploadFile

from voxforge import mcp_server, speech_to_speech
from voxforge.audio.mastering import MASTERS, chain_for
from voxforge.automation import MODES, Automation
from voxforge.api.core import Core, Tasks, Tickets
from voxforge.director.llm import OllamaModel, installed_models
from voxforge.playground.prosody import VoxControls
from voxforge.quality import reference
from voxforge.studio import adaptive, builds, heatmap, production, resegment, visemes
from voxforge.studio.lexicon import PronunciationLab
from voxforge.studio.service import EXPORTS_DIRNAME, StudioError
from voxforge.text.semantic import MODES as SEGMENTATIONS, compare
from voxforge.voices import blind, calibration
from voxforge.voices.recording import SCOPES

J = Body(default_factory=dict)


def add_routes(app: FastAPI, core: Core, tickets: Tickets, tasks: Tasks, tools: SimpleNamespace) -> None:
    studio, game, received, ids, file_result = core.studio, core.game, tools.received, tools.ids, tools.file_result

    def unknown_action() -> StudioError:
        return StudioError("Bilinmeyen işlem.")

    # ---- localization ----------------------------------------------------------------------------
    loc = core.localization

    @app.get("/api/loc/{slug}")
    def loc_board(slug: str) -> dict:
        return {**loc.board(slug), "models": [item["name"] for item in installed_models()]}

    @app.post("/api/loc/{slug}/import")
    def loc_import(
        slug: str, table: UploadFile = File(...), token: str = Form(""), source_language: str = Form("tr"), language: str = Form(""), namespace: str = Form(""), mark_removed: bool = Form(False),
    ) -> dict:
        with received(table) as path:
            data = path.read_bytes()
        where = {"source_language": source_language, "language": language, "namespace": namespace}
        return loc.apply(slug, data, path.name, token, mark_removed=mark_removed, **where) if token else loc.preview(slug, data, path.name, **where)

    @app.post("/api/loc/{slug}")
    def loc_action(slug: str, body: dict = J) -> Any:
        action, languages = body.get("action"), [str(code) for code in body.get("languages") or []]
        chosen = ids(body, "entries") if body.get("entries") else None
        if action == "adopt":
            return {"count": loc.adopt(slug, str(body.get("source_language") or "tr"))}
        if action == "edit":
            loc.edit(slug, int(body["entry"]), str(body["language"]), str(body.get("text") or ""), str(body.get("spoken") or ""), origin="model" if body.get("origin") == "model" else "manual")
            return {"ok": True}
        if action == "fields":
            return {"changed": loc.set_fields(slug, ids(body, "entries"), body["changes"])}
        if action == "plan":
            return loc.lines_plan(slug, languages, chosen)
        if action == "lines":
            return loc.lines_apply(slug, languages, str(body["token"]), chosen)
        if action == "export":
            return file_result(loc.export(slug, str(body.get("format") or "voxforge"), suffix=str(body.get("suffix") or ".csv"), language=str(body.get("language") or "")))
        if action == "suggest":
            name = str(body.get("model") or "")
            if name not in {item["name"] for item in installed_models()}:
                raise StudioError("Bu model bilgisayarda kurulu değil.")
            return tasks.start("llm", "Yerel çeviri önerisi", lambda: loc.suggest(slug, OllamaModel(name), str(body["language"]), ids(body, "entries")))
        raise unknown_action()

    # ---- voice builds ----------------------------------------------------------------------------
    def build_view(slug: str, options: dict[str, Any] | None) -> dict[str, Any]:
        return {
            "plan": core.builds.plan(slug, options), "builds": core.builds.list(slug), "published": core.builds.published(slug), "mappings": builds.MAPPINGS,
            "masters": [{"key": key, "label": item["label"], "note": item["note"]} for key, item in MASTERS.items()],
        }

    @app.post("/api/builds/{slug}")
    def build_action(slug: str, body: dict = J) -> Any:
        action, number = body.get("action"), int(body.get("number") or 0)
        if action == "view":
            return build_view(slug, body.get("options"))
        if action == "create":
            kind = "trial" if body.get("kind") == "trial" else "final"
            return tasks.start(
                "export", "Ses paketi", lambda step: core.builds.create(slug, body.get("options"), kind=kind, label=str(body.get("label") or ""), progress=step), project=slug, steps=True,
            )
        if action == "diff":
            return core.builds.diff(slug, int(body["old"]), int(body["new"]))
        if action == "verify":
            return tasks.start("disk", "Paket denetimi", lambda: core.builds.verify(slug, number), project=slug)
        if action == "target":
            return {"folder": core.builds.set_target(slug, str(body.get("folder") or ""))}
        if action == "publish":
            def work() -> dict[str, Any]:
                result = core.builds.publish(slug, number, overwrite_edited=bool(body.get("overwrite_edited")))
                return {**result, "ticket": tickets.grant(Path(result["folder"]) / builds.MANIFEST)}

            return tasks.start("export", "Klasöre aktarma", work, project=slug)
        raise unknown_action()

    @app.get("/api/plan/{slug}")
    def production_plan(slug: str) -> dict:
        return production.plan(game, core.builds, slug)

    # ---- quality map, acceptance, alternatives -----------------------------------------------------
    @app.get("/api/quality/{slug}")
    def quality_board(slug: str) -> dict:
        board = heatmap.board(studio, slug)
        for line in board["lines"]:
            line["audio"] = tickets.issue(line.pop("audio_path"))
        return board

    @app.get("/api/quality/{slug}/{segment_id}")
    def quality_line(slug: str, segment_id: int) -> dict:
        view = adaptive.scored_takes(studio, slug, segment_id)
        return {**view, "takes": [{**{key: value for key, value in take.items() if key != "path"}, "audio": tickets.issue(take["path"])} for take in view["takes"]]}

    @app.post("/api/quality/{slug}")
    def quality_action(slug: str, body: dict = J) -> Any:
        action = body.get("action")
        if action == "measure":
            return tasks.start("quality", "Süreklilik ölçümü", lambda step: heatmap.measure(studio, slug, step), project=slug, steps=True)
        if action == "accept":
            return {"changed": heatmap.accept(studio, slug, ids(body), bool(body.get("accepted", True)))}
        limits = {"limit": body.get("limit", 2), "minutes": float(body.get("minutes", 10)), "segments": ids(body) if body.get("segments") else None}
        if action == "plan":
            return adaptive.plan(studio, slug, **limits)
        if action == "improve":
            return tasks.start("voice", "Şüpheli satırlara alternatif", lambda step: adaptive.run(studio, slug, str(body["token"]), progress=step, **limits), project=slug, steps=True)
        raise unknown_action()

    # ---- dictionary and segmentation ---------------------------------------------------------------
    def entries(items: Any) -> list[Any]:
        return [core.lab.entry(str(item["word"]), str(item["spoken"]), language=str(item.get("language") or ""), voice=str(item.get("voice") or ""), exact=bool(item.get("case_sensitive"))) for item in items or []]

    @app.get("/api/lexicon/{slug}")
    def lexicon_view(slug: str) -> dict:
        return core.lab.view(slug)

    @app.post("/api/lexicon/{slug}")
    def lexicon_action(slug: str, body: dict = J) -> dict:
        action, put, drop = body.get("action"), entries(body.get("put")), entries(body.get("drop"))
        if action == "candidates":
            return {"candidates": PronunciationLab.candidates(str(body.get("word") or ""), str(body.get("language") or "tr"))}
        if action == "preview":
            return core.lab.preview(slug, put, drop)
        if action == "apply":
            return {"changed": core.lab.apply(slug, put, drop, str(body.get("token") or ""))}
        if action == "share":
            core.lab.share(put)
        elif action == "unshare":
            core.lab.unshare(drop)
        else:
            raise unknown_action()
        return {"ok": True}

    @app.post("/api/segmentation")
    def segmentation(body: dict = J) -> dict:
        text = str(body.get("text") or "")
        if not text.strip() or len(text) > 20_000:
            raise StudioError("Karşılaştırma için 1–20.000 karakterlik metin yazın.")
        return {**compare(text, language=str(body.get("language") or "tr")), "modes": SEGMENTATIONS}

    @app.post("/api/projects/{slug}/segmentation")
    def resegmentation(slug: str, body: dict = J) -> dict:
        mode = str(body.get("mode") or "semantic")
        if body.get("name"):
            return {"slug": resegment.make_copy(studio, slug, mode, str(body["name"]))}
        return resegment.plan(studio, slug, mode)

    # ---- finishing: hear a line clean and processed ------------------------------------------------
    @app.post("/api/game/{slug}/master")
    def master_line(slug: str, body: dict = J) -> dict:
        line = next((item for item in game.lines(slug) if item["segment_id"] == int(body["segment"])), None)
        if line is None:
            raise StudioError("Satır bulunamadı.")
        effect = next(item["chain"] for item in game.overview(slug)["effects"] if item["key"] == line["device_preset"])
        chain = chain_for(str(body.get("master") or ""), effect, denoise=bool(body.get("denoise")))
        made = game.derivative(slug, line, chain) if chain else None
        report = {key: made.get(key) for key in ("lufs_source", "true_peak_source", "lufs", "true_peak_dbtp", "steps", "speech_kept", "duration_s")} if made else None
        return {"clean": tickets.issue(line["audio_path"]), "processed": tickets.issue(made["path"]) if made else None, "report": report}

    # ---- recordings and reference inspector ----------------------------------------------------------
    recordings = core.recordings

    def recording_view(card: dict[str, Any]) -> dict[str, Any]:
        return {**{key: value for key, value in card.items() if key != "wav"}, "audio": tickets.issue(card["wav"]), "versions": [{**{key: value for key, value in version.items() if key not in ("wav", "order")}, "audio": tickets.issue(version["wav"])} for version in card["versions"]]}

    @app.get("/api/recordings")
    def recording_list() -> dict:
        return {"items": [recording_view(card) for card in recordings.list()], "plan": recordings.plan(), "scopes": SCOPES, "steps": reference.CLEAN_STEPS}

    @app.post("/api/recordings")
    def recording_add(
        audio: UploadFile = File(...), name: str = Form(""), source_kind: str = Form("file"), permission: str = Form(""), source: str = Form(""), scope: str = Form("trial"), language: str = Form("tr"),
        style: str = Form("neutral"), script: str = Form(""), transcript: str = Form(""), notes: str = Form(""),
    ) -> dict:
        with received(audio, 512 * 1024**2) as path:
            return recording_view(recordings.add(
                path, name=name, source_kind=source_kind, permission=permission, source=source, scope=scope, language=language, style=style, script=script, transcript=transcript, notes=notes,
            ))

    @app.post("/api/recordings/{recording_id}")
    def recording_action(recording_id: str, body: dict = J) -> dict:
        action, version = body.get("action"), body.get("version") or None
        if action == "note":
            recordings.note(recording_id, **{key: str(body[key]) for key in ("name", "notes", "transcript") if key in body})
        elif action == "cut":
            recordings.cut(recording_id, int(body["start_ms"]), int(body["end_ms"]))
        elif action == "clean":
            recordings.clean(recording_id, [str(step) for step in body.get("steps") or []])
        elif action == "identity":
            raw, _ = recordings.audio(recording_id)
            done, card = recordings.audio(recording_id, version)
            return tasks.start("quality", "Kimlik karşılaştırması", lambda: {"similarity": core.quality.asr.transcribe(done, raw, card["language"]).get("similarity")})
        elif action == "library":
            path, card = recordings.audio(recording_id, version)
            return {"key": core.library.create_profile(str(body.get("name") or card["name"]), str(path), True)}
        elif action == "character":
            path, card = recordings.audio(recording_id, version)
            return {"id": core.characters.add_version(
                str(body["card"]), path, language=card["language"], style=card["style"], transcript="" if version else card["transcript"], permission=card["permission"], source=card["source"] or f"Kayıt: {card['name']}",
            )["id"]}
        elif action == "archive":
            recordings.archive(recording_id)
            return {"ok": True}
        else:
            raise unknown_action()
        return recording_view(recordings.get(recording_id))

    def voice_file(key: str) -> Path:
        """A library voice or ``version:<card>:<version>`` of a character."""
        if key.startswith("version:"):
            _, card, version = key.split(":", 2)
            return Path(core.characters.version(card, version)["wav"])
        return tools.reference_of(key)

    @app.get("/api/characters/{card}/usage")
    def character_usage(card: str) -> list:
        """Projects that hold a copy of one of this character's voice versions."""
        versions = {version["id"]: version for version in core.characters.get(card)["versions"]}
        found = []
        for name, slug in studio.list_projects():
            try:
                for voice in studio.open(slug).voices().values():
                    if voice["design_version"] in versions:
                        found.append({"project": name, "slug": slug, "voice": voice["name"], "version": voice["design_version"]})
            except Exception:  # noqa: BLE001 - açılamayan proje kullanım listesini gizlemez
                found.append({"project": name, "slug": slug, "voice": None, "version": None})
        return found

    @app.post("/api/inspect")
    def inspect(body: dict = J) -> dict:
        return reference.inspect(voice_file(str(body["voice"])))

    # ---- listening rooms -----------------------------------------------------------------------------
    rooms = core.rooms

    def room_view(view: dict[str, Any]) -> dict[str, Any]:
        for text in view["texts"]:
            for clip in text["clips"]:
                clip["audio"] = tickets.issue(clip.pop("wav"))
        return view

    def candidate(item: dict[str, Any]) -> dict[str, Any]:
        engine, voice = str(item.get("engine") or "voxcpm2"), str(item.get("voice") or "") or None
        if not next((spec["runnable"] for spec in tools.engines() if spec["id"] == engine), False):
            raise StudioError("Seçilen motor bu bilgisayarda hazır değil.")
        if voice and engine != "mock":
            voice_file(voice)
        controls = {}
        if engine == "voxcpm2":
            controls = asdict(VoxControls.from_dict({**asdict(core.playground.presets.get(item.get("preset") or "normal").controls), **(item.get("controls") or {})}))
        return {
            "name": item.get("name"), "engine": engine, "voice": voice, "controls": controls, "seed": item.get("seed"), "device": "cpu" if engine == "mock" else "cuda" if engine == "voxcpm2" else core.registry.device(engine),
            **({"text": str(item["text"])[:400]} if item.get("text") else {}), **({"about": item["about"]} if item.get("about") else {}),
        }

    @app.get("/api/rooms")
    def room_list() -> dict:
        return {"items": rooms.list(), "kinds": blind.KINDS, "steps": {key: item["name"] for key, item in calibration.STEPS.items()}, "limit": blind.MAX_CLIPS}

    @app.get("/api/rooms/{room_id}")
    def room(room_id: str) -> dict:
        return room_view(rooms.view(room_id))

    def scene_maker(about: dict[str, Any]) -> blind.Maker:
        """The same stretch of a project in one of its finishes; no speech is generated."""
        slug = about["project"]
        project = studio.open(slug)

        def maker(_text: str, _language: str, item: dict[str, Any], folder: Path) -> dict[str, Any]:
            made = core.editor.preview(slug, about["start_ms"], about["end_ms"], variant=item["about"])
            shutil.move(made["path"], folder / "scene.wav")
            return {"wav": folder / "scene.wav", "record": {"variant": item["about"], "lufs": made["lufs"], "true_peak_dbtp": made["true_peak_dbtp"], "missing": len(made["missing"]), "mock": project.settings.engine_id == "mock"}}

        return maker

    def make_room(room_id: str, *, new: bool = False) -> dict[str, Any]:
        view = rooms.view(room_id)
        scene = view["kind"] == "scene"
        maker = scene_maker(view["about"]) if scene else blind.playground_maker(core.playground, voice_file, lambda item: VoxControls.from_dict(item["controls"]) if item.get("controls") else None)
        lane, label = ("export", "Sahne karşılaştırması") if scene else ("voice", "Kör dinleme sesleri")
        try:
            return {**tasks.start(lane, label, lambda step: {"made": rooms.make(room_id, maker, step)}, project=f"dinleme/{room_id}", steps=True), "room": room_id}
        except StudioError:
            if new:
                rooms.discard(room_id)
            raise

    @app.post("/api/rooms")
    def room_create(body: dict = J) -> dict:
        """Casting, calibration and pronunciation rooms: the clips are produced right away, one by one."""
        kind = body.get("kind")
        if kind == "calibration":
            plan = calibration.calibration(str(body["engine"]), body.get("voice") or None, body.get("controls") or {}, int(body.get("seed") or 1234), body.get("choices") or [], body.get("languages") or [])
            texts, found = plan["texts"], [candidate(item) for item in plan["candidates"]]
        elif kind in ("casting", "pronunciation"):
            texts, found = body.get("texts") or [], [candidate(item) for item in body.get("candidates") or []]
        else:
            raise StudioError("Oda türü geçersiz.")
        return make_room(rooms.create(kind, str(body.get("title") or ""), texts, found, about=body.get("about")), new=True)

    @app.post("/api/rooms/{room_id}")
    def room_action(room_id: str, body: dict = J) -> Any:
        action = body.get("action")
        if action == "make":
            return make_room(room_id)
        if action == "rate":
            rooms.rate(room_id, str(body["clip"]), body.get("scores") or {}, str(body.get("note") or ""))
            return {"ok": True}
        if action == "close":
            return room_view(rooms.close(room_id))
        if action == "decide":
            choice = body.get("candidate")
            return rooms.decide(room_id, None if choice is None else int(choice), str(body.get("note") or ""))
        if action == "sheet":
            return file_result(rooms.sheet(room_id))
        raise unknown_action()

    @app.post("/api/scene")
    def scene_import(scene: UploadFile = File(...), engine: str = Form("mock")) -> dict:
        """The scene contract as an ordinary game project: lines, roles, moods and pauses."""
        with received(scene) as path:
            data = calibration.read_scene(path)
        slug = game.create(data["title"], engine_id=engine, language=data["language"])
        table = json.dumps({"lines": [{"line_id": line["line_id"], "language": data["language"], "character_id": line["role"], "source_text": line["text"], "emotion": line.get("emotion", "")} for line in data["lines"]]}, ensure_ascii=False).encode()
        game.apply_import(slug, table, "scene.json", game.preview_import(slug, table, "scene.json")["token"])
        keys = {line["line_id"]: line["segment_id"] for line in game.lines(slug)}
        for line in data["lines"]:
            studio.change_mix(slug, keys[line["line_id"]], (0.0, line.get("pause_after_ms", 350) / 1000))
        return {"slug": slug, "seconds": data["estimated_seconds"]}

    @app.post("/api/scene/{slug}/room")
    def scene_room(slug: str, body: dict = J) -> dict:
        """Raw, current and proposed finish of the same takes, compared blind."""
        project = studio.open(slug)
        start, end = int(body["start_ms"]), int(body["end_ms"])
        variants = [("Ham kayıtlar", "raw"), ("Şimdiki düzenleme", "current")] + ([("Önerilen mastering", "proposed")] if core.editor.view(slug)["master"] else [])
        room_id = rooms.create("scene", str(body.get("title") or project.name), [{"text": f"{project.name}, {start // 1000}–{end // 1000}. saniye", "language": project.settings.language}], [{"name": name, "about": key} for name, key in variants], about={"project": slug, "start_ms": start, "end_ms": end})
        return make_room(room_id, new=True)

    # ---- lip timing and speech-to-speech: contracts ----------------------------------------------------
    @app.get("/api/experimental")
    def experimental() -> dict:
        return {"aligner": visemes.aligner_status(), "s2s": speech_to_speech.status(core.registry.list()), "requests": core.s2s.list(), "methods": {key: {"label": item[0], "confidence": item[1], "note": item[2]} for key, item in visemes.METHODS.items()}}

    @app.post("/api/visemes/{slug}")
    def viseme_export(slug: str, body: dict = J) -> dict:
        """``words``: measure word times with the local recogniser (slower, CPU)."""
        project, words = studio.open(slug), bool(body.get("words"))
        chosen = set(ids(body)) if body.get("segments") else None
        items = [item for item in heatmap.rows(project) if item["state"] == "done" and (chosen is None or item["id"] in chosen)]
        if not items:
            raise StudioError("Sesi hazır satır yok.")
        mock = project.settings.engine_id == "mock"

        def work(step: Any) -> dict[str, Any]:
            result = []
            for index, item in enumerate(items):
                heard = core.quality.asr.transcribe(Path(item["audio_path"]), None, item["language"]).get("words") if words and not mock else None
                result.append({"name": item["name"], "text": item["source_text"], "track": visemes.track(Path(item["audio_path"]), item["spoken_text"], item["language"], words=heard, mock=mock, sha256=item["audio_sha256"])})
                step((index + 1) / len(items))
            folder = studio.project_dir(slug) / EXPORTS_DIRNAME
            folder.mkdir(exist_ok=True)
            paths = visemes.export(Path(tempfile.mkdtemp(prefix="agiz_", dir=folder)), result)
            return {"files": [file_result(path) for path in paths], "lines": len(result), "method": result[0]["track"]["method_label"], "note": result[0]["track"]["note"]}

        return tasks.start("quality", "Ağız zamanlaması", work, project=slug, steps=True)

    # ---- local access ----------------------------------------------------------------------------------
    automation = Automation(core, source="cli")

    @app.get("/api/access")
    def access() -> dict:
        return {**automation.access.read(), "modes": MODES, "mcp": mcp_server.status(), "log": automation.log(20)}

    @app.post("/api/access")
    def access_change(body: dict = J) -> dict:
        known = {slug for _, slug in studio.list_projects()}
        projects = body.get("projects")
        if projects is not None and not set(projects) <= known:
            raise StudioError("Bu proje bulunamadı.")
        return automation.access.write(mode=body.get("mode"), projects=projects, folders=body.get("folders"))
