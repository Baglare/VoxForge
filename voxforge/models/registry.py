"""Local model registry (VF-026).

The registry never downloads and never guesses. A manifest says exactly which files of which
revision an engine variant needs; ``check`` compares that with the disk and with the runtime:

    WAITING_MODEL          a required file is not there (the missing names are listed)
    INVALID                a file is there but its size/hash is wrong, or the manifest is broken
    WAITING_RUNTIME        files are fine, the environment/program that runs them is not
    READY_FOR_MODEL_TEST   everything is in place, but no real synthesis has been recorded
    REAL_MODEL_PASS        a real synthesis succeeded with exactly these files
    BLOCKED                research only: no local adapter on purpose

Finding a file is not "installed": ``installed`` turns true only after the hashes match.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.text.languages import LANGUAGES

REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFESTS_PATH = Path(__file__).with_name("manifests.json")
STATE_PATH = REPO_ROOT / "outputs" / "models" / "state.json"

WAITING_MODEL, INVALID, WAITING_RUNTIME = "WAITING_MODEL", "INVALID", "WAITING_RUNTIME"
READY_FOR_MODEL_TEST, REAL_MODEL_PASS, BLOCKED = "READY_FOR_MODEL_TEST", "REAL_MODEL_PASS", "BLOCKED"
RUNNABLE = (READY_FOR_MODEL_TEST, REAL_MODEL_PASS)
STATUS_LABELS = {
    WAITING_MODEL: "Model dosyası bekleniyor",
    INVALID: "Dosya veya kayıt hatalı",
    WAITING_RUNTIME: "Çalışma ortamı bekleniyor",
    READY_FOR_MODEL_TEST: "Gerçek model denemesine hazır",
    REAL_MODEL_PASS: "Gerçek modelle çalıştı",
    BLOCKED: "Yalnız araştırma",
}
LOADERS = ("voxcpm2", "voxcpm2-gguf", "moss-nano-onnx", "moss-nano", "freya-small", "xtts", "chatterbox-v3")
CAPABILITIES = ("clone", "clone_required", "ultimate_clone", "voice_design", "style_control", "word_timestamps", "streaming")
ROLES = ("final", "preview", "candidate", "duplicate", "legacy", "research")
_VARIANT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
_HASHES = {"sha256": 64, "git_blob_sha1": 40}


class ModelError(RuntimeError):
    """User-facing registry problem."""


def _relative_problem(value: Any) -> bool:
    path = PurePosixPath(str(value or ""))
    return not value or path.is_absolute() or ".." in path.parts or "\\" in str(value) or ":" in str(value)


def validate_manifest(data: Any) -> list[str]:
    """Problems of one manifest entry; an empty list means the schema is usable."""
    if not isinstance(data, dict):
        return ["Kayıt bir JSON nesnesi olmalı."]
    problems = []
    if data.get("schema_version") != 1:
        problems.append("schema_version 1 olmalı.")
    if not _VARIANT_RE.match(str(data.get("engine_variant") or "")):
        problems.append("engine_variant küçük harf, rakam, nokta, tire veya alt çizgi içerebilir.")
    if not isinstance(data.get("model_id"), str) or not data.get("model_id"):
        problems.append("model_id gerekli.")
    if data.get("role") not in ROLES:
        problems.append(f"role şunlardan biri olmalı: {', '.join(ROLES)}.")
    if data.get("loader") not in LOADERS and not data.get("blocked_reason"):
        problems.append(f"Bilinmeyen yükleyici: {data.get('loader')}.")
    runtime = data.get("runtime")
    devices = runtime.get("device_options") if isinstance(runtime, dict) else None
    if not devices or not set(devices) <= {"cuda", "cpu"}:
        problems.append("runtime.device_options cuda ve/veya cpu içermeli.")
    if not isinstance(data.get("languages"), list) or not set(data["languages"]) <= set(LANGUAGES):
        problems.append("languages yalnız desteklenen dil kodlarını içerebilir.")
    capabilities = data.get("capabilities")
    if not isinstance(capabilities, dict) or any(capabilities.get(name) not in (True, False, None) for name in CAPABILITIES):
        problems.append("capabilities değerleri true, false veya null olmalı.")
    files = data.get("files")
    if not isinstance(files, list) or not files:
        problems.append("files listesi boş olamaz.")
        files = []
    for entry in files:
        if not isinstance(entry, dict) or not entry.get("role") or _relative_problem(entry.get("relative_path")):
            problems.append("Her dosyada role ve klasör dışına çıkmayan relative_path gerekir.")
            continue
        name = entry["relative_path"]
        size = entry.get("size_bytes")
        if size is not None and (not isinstance(size, int) or isinstance(size, bool) or size < 0):
            problems.append(f"{name}: size_bytes tam sayı veya null olmalı.")
        for key, length in _HASHES.items():
            value = entry.get(key)
            if value is not None and not re.fullmatch(rf"[0-9a-f]{{{length}}}", str(value)):
                problems.append(f"{name}: {key} geçersiz.")
    return problems


@dataclass(frozen=True)
class Launch:
    """How the worker manager starts a registry engine."""

    python: Path
    spec: dict[str, Any]


@dataclass
class ModelRegistry:
    state_path: Path = STATE_PATH
    models_root: Path | None = None
    runtimes_root: Path | None = None
    hf_hub: Path | None = None
    coqui_root: Path | None = None
    envs_root: Path | None = None
    manifests_path: Path = MANIFESTS_PATH
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    def __post_init__(self) -> None:
        from voxforge.playground.workers import data_root, worker_env

        root = data_root()
        env = worker_env()
        self.state_path = Path(self.state_path)
        self.models_root = Path(self.models_root or root / "Models" / "VoxForge")
        self.runtimes_root = Path(self.runtimes_root or root / "Runtimes" / "VoxForge")
        self.hf_hub = Path(self.hf_hub or Path(env["HF_HOME"]) / "hub")
        self.coqui_root = Path(self.coqui_root or env.get("TTS_HOME") or root / "Models" / "Coqui")
        self.envs_root = Path(self.envs_root or root / "Environments")

    # ---- manifests and state ----------------------------------------------------------------
    def manifests(self) -> dict[str, dict[str, Any]]:
        """Built-in manifests plus ``<state klasörü>/manifests/*.json`` added by the user."""
        entries = json.loads(self.manifests_path.read_text(encoding="utf-8"))["variants"]
        for path in sorted((self.state_path.parent / "manifests").glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                data = {"error": f"JSON okunamadı: {exc}"}
            data = data if isinstance(data, dict) else {}
            data = {**data, "user_file": path.name}
            if not _VARIANT_RE.match(str(data.get("engine_variant") or "")) or any(
                data["engine_variant"] == entry["engine_variant"] for entry in entries
            ):
                data["engine_variant"] = "user-" + re.sub(r"[^a-z0-9._-]+", "-", path.stem.lower())[:50]
                data.setdefault("error", "engine_variant eksik, geçersiz veya zaten kullanılıyor.")
            entries.append(data)
        return {entry["engine_variant"]: entry for entry in entries}

    def get(self, variant: str) -> dict[str, Any]:
        manifest = self.manifests().get(variant)
        if manifest is None:
            raise ModelError(f"Bilinmeyen model: {variant}")
        return manifest

    def _state(self) -> dict[str, Any]:
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            state = {}
        state = state if isinstance(state, dict) else {}
        for key in ("paths", "devices", "hashes", "runs"):
            if not isinstance(state.get(key), dict):
                state[key] = {}
        return state

    def _update(self, section: str, key: str, value: Any) -> None:
        with self._lock:
            state = self._state()
            if value is None:
                state[section].pop(key, None)
            else:
                state[section][key] = value
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            write_json_atomic(self.state_path, state)

    # ---- where things are -------------------------------------------------------------------
    def _expand(self, template: str) -> str:
        for key, value in {
            "{hf}": self.hf_hub, "{coqui}": self.coqui_root, "{models}": self.models_root,
            "{runtimes}": self.runtimes_root, "{envs}": self.envs_root, "{repo}": REPO_ROOT,
        }.items():
            template = template.replace(key, str(value))
        return template

    def folder(self, manifest: dict[str, Any]) -> Path:
        chosen = self._state()["paths"].get(manifest["engine_variant"])
        return Path(chosen or self._expand(manifest.get("default_dir") or "{models}/" + manifest["engine_variant"]))

    def select_path(self, variant: str, folder: str | Path | None) -> dict[str, Any]:
        """Use a local folder for ``variant`` (``None`` returns to the default folder)."""
        manifest = self.get(variant)
        if folder is not None:
            if manifest.get("builtin"):
                raise ModelError(f"{manifest['label']} sabitlenmiş yerel önbellekten yüklenir; klasörü değiştirilemez.")
            path = Path(str(folder).strip().strip('"'))
            if not path.is_absolute() or str(path).startswith(("\\\\", "//")):
                raise ModelError("Bu bilgisayardaki bir klasörün tam yolunu verin (ağ paylaşımı olmaz).")
            if not path.is_dir():
                raise ModelError(f"Klasör bulunamadı: {path}")
            folder = str(path.resolve())
        self._update("paths", variant, folder)
        return self.check(variant)

    def device(self, variant: str) -> str:
        options = self.get(variant)["runtime"]["device_options"]
        chosen = self._state()["devices"].get(variant)
        return chosen if chosen in options else options[0]

    def select_device(self, variant: str, device: str) -> None:
        if device not in self.get(variant)["runtime"]["device_options"]:
            raise ModelError(f"{variant} bu cihazda çalışmaz: {device}")
        self._update("devices", variant, device)

    # ---- verification -----------------------------------------------------------------------
    def _file(self, manifest: dict[str, Any], entry: dict[str, Any]) -> Path:
        path = self.folder(manifest) / entry["relative_path"]
        fallback = entry.get("fallback")
        if not path.is_file() and fallback:  # aynı özetli dosya başka bir modelle zaten var
            other = self.get(fallback)
            for candidate in other["files"]:
                if candidate.get("sha256") and candidate["sha256"] == entry.get("sha256"):
                    return self.folder(other) / candidate["relative_path"]
        return path

    @staticmethod
    def _digest(path: Path, kind: str) -> str:
        digest = hashlib.sha256() if kind == "sha256" else hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
        with path.open("rb") as handle:
            while block := handle.read(8 * 1024 * 1024):
                digest.update(block)
        return digest.hexdigest()

    def _file_report(self, manifest: dict[str, Any], entry: dict[str, Any], hashes: bool, known: dict[str, Any]) -> dict[str, Any]:
        path = self._file(manifest, entry)
        report = {
            "role": entry["role"], "name": entry["relative_path"], "path": str(path), "expected_size": entry.get("size_bytes"),
            "size": None, "state": "missing", "hash": "unknown",
        }
        if not path.is_file():
            return report
        stat = path.stat()
        report["size"] = stat.st_size
        if entry.get("size_bytes") is not None and stat.st_size != entry["size_bytes"]:
            return {**report, "state": "wrong_size"}
        report["state"] = "present"
        kind = next((name for name in _HASHES if entry.get(name)), None)
        if kind is None:
            return report
        key = f"{path}|{stat.st_size}|{stat.st_mtime_ns}|{kind}"
        digest = known.get(key)
        if digest is None and hashes:
            digest = self._digest(path, kind)
            self._update("hashes", key, digest)
        if digest is None:
            report["hash"] = "not_checked"
        elif digest == entry[kind]:
            report["hash"] = "verified"
        else:
            report.update(hash="mismatch", state="wrong_hash")
        return report

    def _python(self, manifest: dict[str, Any]) -> Path:
        from voxforge.playground.workers import main_python

        name = manifest["runtime"].get("python_env") or "main"
        if name == "main":
            return main_python()
        return self.envs_root / f"VoxForge-bench-{name}" / "Scripts" / "python.exe"

    def _repo_dir(self, manifest: dict[str, Any]) -> Path | None:
        name = manifest["runtime"].get("repo_dir")
        return self.runtimes_root / name if name else None

    def executable(self, manifest: dict[str, Any]) -> Path | None:
        name, root = manifest["runtime"].get("executable"), self._repo_dir(manifest)
        if not name or root is None:
            return None
        for folder in ("build/bin/Release", "build/bin", "bin", "."):
            for suffix in (".exe", ""):
                candidate = root / folder / f"{name}{suffix}"
                if candidate.is_file():
                    return candidate
        return None

    def runtime_problems(self, manifest: dict[str, Any]) -> tuple[list[str], list[str]]:
        """(what is missing, what is only unverified). Nothing is imported or started here."""
        runtime = manifest["runtime"]
        missing, notes = [], []
        python = self._python(manifest)
        if not python.is_file():
            missing.append(f"Python ortamı yok: {python}")
        else:
            home = python.parent if (python.parent / "Lib").is_dir() else python.parent.parent  # taşınabilir Python'da Lib yanındadır
            packages = home / "Lib" / "site-packages"
            absent = [name for name in runtime.get("modules") or [] if not any(
                (packages / candidate).exists() for candidate in (name, f"{name}.py")
            )]
            if absent:
                missing.append(f"{home.name} ortamında eksik paket: {', '.join(absent)}")
        root = self._repo_dir(manifest)
        if root is not None:
            absent = [name for name in runtime.get("repo_files") or [] if not (root / name).is_file()]
            if not root.is_dir() or absent:
                missing.append(f"Çalışma kodu yok: {root}" + (f" ({', '.join(absent)})" if root.is_dir() else ""))
            elif runtime.get("commit"):
                actual = git_head(root)
                if actual is None:
                    notes.append("Çalışma kodunun commit'i okunamadı.")
                elif actual != runtime["commit"]:
                    missing.append(f"Çalışma kodu beklenen commit'te değil: {actual[:8]}, beklenen {runtime['commit'][:8]}")
        if runtime.get("executable"):
            program = self.executable(manifest)
            if program is None:
                missing.append(f"Derlenmiş program yok: {runtime['executable']}")
            elif sys.platform == "win32" and b"activeCodePage" not in program.read_bytes():
                missing.append(
                    f"{program.name} UTF-8 kod sayfasıyla derlenmemiş; Türkçe harfler bozulur. "
                    "runtime/utf8-codepage.manifest ile yeniden derleyin."
                )
        return missing, notes

    def fingerprint(self, manifest: dict[str, Any], device: str) -> str:
        """Changes whenever a model file, the quantization, the runtime pin or the device changes."""
        parts = [self.identity(manifest, device), str(manifest["runtime"].get("commit") or manifest["runtime"].get("version"))]
        for entry in manifest["files"]:
            path = self._file(manifest, entry)
            stat = path.stat() if path.is_file() else None
            parts.append(f"{entry['relative_path']}:{stat.st_size if stat else '-'}:{stat.st_mtime_ns if stat else '-'}")
        program = self.executable(manifest)
        if program is not None:
            parts.append(f"{program.stat().st_size}:{program.stat().st_mtime_ns}")
        return hashlib.sha256("\n".join(parts).encode()).hexdigest()

    def check(self, variant: str, *, hashes: bool = False) -> dict[str, Any]:
        """Status report; ``hashes=True`` reads the files once (the result is remembered)."""
        manifest = self.get(variant)
        problems = ([manifest["error"]] if manifest.get("error") else []) + validate_manifest(manifest)
        if problems:
            return {
                "engine_variant": variant, "label": manifest.get("label") or variant, "status": INVALID,
                "status_label": STATUS_LABELS[INVALID], "installed": False, "runnable": False, "problems": problems,
                "files": [], "user_file": manifest.get("user_file"),
            }
        state = self._state()
        files = [self._file_report(manifest, entry, hashes, state["hashes"]) for entry in manifest["files"]]
        missing = [f for f in files if f["state"] == "missing"]
        wrong = [f for f in files if f["state"] in ("wrong_size", "wrong_hash")]
        hashable = [f for f in files if f["hash"] != "unknown"]
        verified = not missing and not wrong and bool(hashable) and all(f["hash"] == "verified" for f in hashable)
        runtime_missing, notes = self.runtime_problems(manifest)
        device = self.device(variant)
        run = state["runs"].get(f"{variant}|{device}")
        if manifest.get("blocked_reason"):
            status, problems = BLOCKED, [manifest["blocked_reason"]]
        elif wrong:
            status = INVALID
            problems = [
                f"{f['name']}: boyut {f['size']}, beklenen {f['expected_size']}" if f["state"] == "wrong_size"
                else f"{f['name']}: SHA özeti beklenenle aynı değil" for f in wrong
            ]
        elif missing:
            status, problems = WAITING_MODEL, [f"Eksik: {f['name']}" for f in missing]
        elif runtime_missing:
            status, problems = WAITING_RUNTIME, []
        elif run and run.get("fingerprint") == self.fingerprint(manifest, device):
            status = REAL_MODEL_PASS
        else:
            status = READY_FOR_MODEL_TEST
        sizes = [entry.get("size_bytes") for entry in manifest["files"]]
        return {
            "engine_variant": variant, "label": manifest["label"], "role": manifest["role"], "model_id": manifest["model_id"],
            "revision": manifest.get("revision"), "quantization": manifest.get("quantization"),
            "source_url": manifest.get("source_url"), "languages": manifest["languages"],
            "capabilities": manifest["capabilities"], "license": manifest.get("license") or {},
            "device": device, "device_options": manifest["runtime"]["device_options"],
            "runtime": {k: manifest["runtime"].get(k) for k in ("name", "version", "commit", "repo_url")},
            "status": status,
            "status_label": "Varsayılanla aynı dosyalar" if manifest.get("equivalent_to") else STATUS_LABELS[status],
            "installed": verified, "runnable": status in RUNNABLE, "builtin": bool(manifest.get("builtin")),
            "equivalent_to": manifest.get("equivalent_to"), "folder": str(self.folder(manifest)),
            "hash_state": "verified" if verified else "mismatch" if any(f["state"] == "wrong_hash" for f in files)
            else "unknown" if not hashable else "not_checked",
            "disk_bytes": sum(sizes) if all(size is not None for size in sizes) else None,
            "missing_bytes": sum(f["expected_size"] or 0 for f in missing),
            "vram_estimate_mb": manifest.get("vram_estimate_mb"),
            "problems": problems + ([] if status == BLOCKED else runtime_missing), "notes": [*(manifest.get("notes") or []), *notes],
            "files": files, "setup": [*self.download_commands(manifest, missing), *(self._expand(line) for line in manifest.get("setup") or [])],
            "last_run": run if status == REAL_MODEL_PASS else None, "user_file": manifest.get("user_file"),
        }

    def download_commands(self, manifest: dict[str, Any], missing: list[dict[str, Any]]) -> list[str]:
        """Text for the user to run by hand. VoxForge itself never runs these."""
        absent, groups = {item["name"] for item in missing}, {}
        for entry in manifest.get("files") or []:
            if entry["relative_path"] in absent and entry.get("repo"):
                groups.setdefault((entry["repo"], entry["revision"]), []).append(entry["relative_path"])
        lines, repos = [], {entry.get("repo") for entry in manifest.get("files") or [] if not entry.get("fallback")}
        for (repo, revision), names in groups.items():
            folder, inner = self.folder(manifest), repo.rsplit("/", 1)[1]
            if len(repos) > 1 and all(name.startswith(f"{inner}/") for name in names):  # iki depolu model: her depo kendi alt klasöründe
                folder, names = folder / inner, [name[len(inner) + 1:] for name in names]
            lines.append(f".\\.venv\\Scripts\\hf.exe download {repo} {' '.join(names)} --revision {revision} --local-dir {folder}")
        return lines

    def list(self) -> list[dict[str, Any]]:
        return [self.check(variant) for variant in self.manifests()]

    # ---- using a model ----------------------------------------------------------------------
    @staticmethod
    def identity(manifest: dict[str, Any], device: str) -> str:
        """Goes into cache keys: revision, quantization, backend and device are never mixed."""
        quantization = f"+{manifest['quantization']}" if manifest.get("quantization") else ""
        return f"{manifest['model_id']}@{manifest.get('revision') or 'UNVERIFIED'}{quantization}#{manifest['loader']}/{device}"

    def engine_spec(self, variant: str) -> dict[str, Any]:
        manifest = self.get(variant)
        problems = validate_manifest(manifest)
        if problems or manifest.get("blocked_reason"):
            raise ModelError(f"{variant} kullanılamaz: {(problems or [manifest['blocked_reason']])[0]}")
        return {
            "engine_id": variant,
            "model_id": self.identity(manifest, self.device(variant)),
            "languages": tuple(manifest["languages"]),
            "needs_reference": bool(manifest["capabilities"].get("clone_required")),
            "supports_presets": bool(manifest["capabilities"].get("style_control")),
        }

    def launch(self, variant: str, device: str) -> Launch:
        """Verified files and runtime for the worker, or a clear reason why it cannot start."""
        manifest = self.get(variant)
        report = self.check(variant, hashes=True)
        if not report["runnable"]:
            raise ModelError(f"{report['label']}: {report['status_label']}. " + " · ".join(report["problems"][:3]))
        if device not in manifest["runtime"]["device_options"]:
            raise ModelError(f"{report['label']} bu cihazda çalışmaz: {device}")
        files: dict[str, str] = {}
        for entry in manifest["files"]:
            files.setdefault(entry["role"], str(self._file(manifest, entry)))
        repo = self._repo_dir(manifest)
        program = self.executable(manifest)
        return Launch(self._python(manifest), {
            "engine_variant": variant, "loader": manifest["loader"], "identity": self.identity(manifest, device),
            "model_id": manifest["model_id"], "revision": manifest.get("revision"), "quantization": manifest.get("quantization"),
            "device": device, "model_dir": str(self.folder(manifest)), "files": files, "sample_rate": manifest.get("sample_rate"),
            "repo_dir": str(repo) if repo else None, "executable": str(program) if program else None,
            "runtime_commit": manifest["runtime"].get("commit"), "hash_state": report["hash_state"],
        })

    def record_run(self, variant: str, device: str, details: dict[str, Any]) -> None:
        """Remember a successful REAL synthesis; mock output can never set this."""
        manifest = self.get(variant)
        self._update("runs", f"{variant}|{device}", {
            "at": utc_now_iso(), "fingerprint": self.fingerprint(manifest, device), **details,
        })


def git_head(folder: Path) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(folder), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # Klasör git kopyası değilse üstteki başka bir depoyu okumayalım.
    return result.stdout.strip() if result.returncode == 0 and (folder / ".git").exists() else None


_default: ModelRegistry | None = None


def default_registry() -> ModelRegistry:
    global _default
    if _default is None:
        _default = ModelRegistry()
    return _default
