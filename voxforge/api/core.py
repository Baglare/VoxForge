"""Services, background tasks and file tickets shared by the API routes."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from voxforge.director.service import Director
from voxforge.playground.quality import PlaygroundQuality
from voxforge.playground.service import PlaygroundService
from voxforge.studio import studio_root
from voxforge.studio.builds import Builds
from voxforge.studio.dubbing import Dubbing
from voxforge.studio.editor import Editor
from voxforge.studio.game import GameVoice
from voxforge.studio.lexicon import PronunciationLab
from voxforge.studio.localization import Localization
from voxforge.studio.service import StudioError, StudioService
from voxforge.speech_to_speech import SpeechToSpeech
from voxforge.voices import VoiceLibrary
from voxforge.voices.blind import ListeningRooms
from voxforge.voices.characters import CharacterLibrary
from voxforge.voices.recording import RecordingStudio

MAX_TICKETS = 20_000


class Tickets:
    """Opaque names for files VoxForge itself found; a client can never send a path to read."""

    def __init__(self, roots: list[Path]) -> None:
        self._secret = secrets.token_bytes(32)
        self._paths: dict[str, Path] = {}
        self._granted: set[Path] = set()
        self.roots = [Path(root).resolve() for root in roots]

    def _inside(self, path: Path) -> bool:
        return any(path.is_relative_to(root) for root in self.roots)

    def issue(self, path: str | Path | None) -> str | None:
        if not path:
            return None
        resolved = Path(path).resolve()
        if not self._inside(resolved) or not resolved.is_file():
            return None
        info = resolved.stat()
        name = hmac.new(self._secret, f"{resolved}|{info.st_mtime_ns}|{info.st_size}".encode(), hashlib.sha256).hexdigest()[:40]
        if name not in self._paths and len(self._paths) >= MAX_TICKETS:
            self._paths.pop(next(iter(self._paths)))
        self._paths[name] = resolved
        return name

    def grant(self, path: Path) -> str:
        """Ticket for one file VoxForge wrote into a folder the user picked (outside its own data)."""
        resolved = Path(path).resolve()
        name = hmac.new(self._secret, f"grant|{resolved}".encode(), hashlib.sha256).hexdigest()[:40]
        self._granted.add(resolved)
        self._paths[name] = resolved
        return name

    def path(self, ticket: str) -> Path:
        path = self._paths.get(ticket)
        if path is None or not path.is_file() or not (self._inside(path.resolve()) or path in self._granted):
            raise StudioError("Dosya bulunamadı. Ekranı yenileyin.")
        return path


class TaskStopped(Exception):
    """The user stopped a task; raised between two steps, so finished steps stay."""


class Task:
    def __init__(self, lane: str, label: str, project: str = "", steps: bool = False) -> None:
        self.id, self.lane, self.label, self.project = uuid.uuid4().hex, lane, label, project
        self.state, self.error, self.result = "running", None, None
        self.progress: float | None = 0.0 if steps else None
        self.stopping, self.at = False, time.time()

    def step(self, value: float) -> None:
        self.progress = round(value, 4)
        if self.stopping and value < 1:
            raise TaskStopped

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id, "lane": self.lane, "label": self.label, "state": self.state, "error": self.error, "result": self.result, "progress": self.progress, "project": self.project,
            "can_stop": self.state == "running" and self.progress is not None and not self.stopping, "stopping": self.stopping and self.state == "running", "at": self.at,
        }


class Tasks:
    """One background task per lane, so the GPU and the recogniser never get two jobs from the UI."""

    def __init__(self, describe: Callable[[Exception], str]) -> None:
        self._describe = describe
        self._tasks: dict[str, Task] = {}
        self._lock = threading.Lock()

    def start(self, lane: str, label: str, work: Callable[..., Any], *, project: str = "", steps: bool = False) -> dict[str, Any]:
        """``steps``: ``work`` gets a function it calls with 0–1 after each step; there the user can stop it."""
        with self._lock:
            busy = next((task for task in self._tasks.values() if task.lane == lane and task.state == "running"), None)
            if busy:
                raise StudioError(f"Şu iş sürüyor: {busy.label}. Bitince yeniden deneyin.")
            task = Task(lane, label, project, steps)
            self._tasks = {**dict(list(self._tasks.items())[-50:]), task.id: task}

        def run() -> None:
            try:
                task.result = work(task.step) if steps else work()
                task.state = "done"
            except TaskStopped:
                task.state = "cancelled"
            except Exception as exc:  # noqa: BLE001 - kullanıcıya görevin sonucu olarak gösterilir
                task.error, task.state = self._describe(exc), "failed"

        threading.Thread(target=run, name=f"voxforge-{lane}", daemon=True).start()
        return task.view()

    def view(self, task_id: str) -> dict[str, Any]:
        if task_id not in self._tasks:
            raise StudioError("Görev bulunamadı.")
        return self._tasks[task_id].view()

    def stop(self, task_id: str) -> dict[str, Any]:
        view = self.view(task_id)
        if not view["can_stop"]:
            raise StudioError("Bu iş ortasında durdurulamaz; bitmesini bekleyin.")
        self._tasks[task_id].stopping = True
        return self.view(task_id)

    def recent(self, limit: int = 20) -> list[dict[str, Any]]:
        """Newest first, without results (they can be large)."""
        return [{key: value for key, value in task.view().items() if key != "result"} for task in list(self._tasks.values())[::-1][:limit]]

    def running(self) -> list[dict[str, Any]]:
        return [task.view() for task in list(self._tasks.values()) if task.state == "running"]


class Core:
    """Same composition as the Gradio Playground: one manager, so one engine on the GPU."""

    def __init__(self, *, playground: PlaygroundService | None = None, quality: PlaygroundQuality | None = None, root: Path | None = None, trash: Path | None = None) -> None:
        from voxforge.models import default_registry

        self.playground = playground or PlaygroundService()
        self.quality = quality or PlaygroundQuality(self.playground)
        self.manager = self.playground.manager
        self.registry = getattr(self.manager, "registry", None) or default_registry()
        self.studio = StudioService(root or studio_root(), manager=self.manager, quality=self.quality.director)
        self.studio.confirm_upgrades = True
        self.game, self.editor = GameVoice(self.studio), Editor(self.studio)
        self.dub = Dubbing(self.editor)
        self.localization, self.builds = Localization(self.studio), Builds(self.game)
        self.characters = CharacterLibrary(self.studio.root)
        self.director = Director(self.studio, self.characters)
        self.lab, self.recordings = PronunciationLab(self.studio), RecordingStudio(self.studio.root)
        self.rooms, self.s2s = ListeningRooms(self.studio.root), SpeechToSpeech(self.studio.root, self.characters)
        self.settings_path = self.playground.root.parent / "desktop_settings.json"
        self.library = VoiceLibrary(designs=self.studio.designs, playground_root=self.playground.root, trash_root=trash)

    def settings(self, change: dict | None = None) -> dict:
        """Look of the screens. Kept with the data, because the port (and browser storage) changes every start."""
        try:
            saved = json.loads(self.settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        merged = {**(saved if isinstance(saved, dict) else {}), **(change or {})}
        view = {
            "pro": merged.get("pro") is True, "theme": "light" if merged.get("theme") == "light" else "dark",
            "scale": merged["scale"] if merged.get("scale") in (100, 110, 125, 150) else 100, "language": "en" if merged.get("language") == "en" else "tr", "guide_seen": merged.get("guide_seen") is True,
        }
        if change is not None:
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            partial = self.settings_path.with_suffix(".tmp")
            partial.write_text(json.dumps(view), encoding="utf-8")
            partial.replace(self.settings_path)
        return view

    def close(self) -> None:
        """Stop queues, exports and engine processes that this app started."""
        self.editor.close()
        for _, slug in self.studio.list_projects():
            if self.studio.is_running(slug):
                self.studio.pause(slug)
        self.manager.close()
        self.quality.close()
        for _, slug in self.studio.list_projects():
            self.studio.wait(slug, 10)
