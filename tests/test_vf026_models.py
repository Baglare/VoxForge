"""VF-026: manifest checks, offline refusal, identities, GPU lease, benchmark runner (fixtures only)."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(REPO_ROOT / "tests"), str(REPO_ROOT / "scripts" / "playground"), str(REPO_ROOT / "scripts" / "benchmark")]

from test_studio_takes import write_wav  # noqa: E402

from voxforge.benchmark import local_models as bench  # noqa: E402
from voxforge.studio.project import file_sha256  # noqa: E402
from voxforge.models import ModelError, ModelRegistry, validate_manifest  # noqa: E402
from voxforge.models.__main__ import main as models_main  # noqa: E402
from voxforge.playground.adapter import WorkerEngineAdapter, worker_engine_spec  # noqa: E402
from voxforge.playground.workers import EngineManager, WorkerError, worker_env  # noqa: E402
from voxforge.processes import GpuBusy, GpuLease  # noqa: E402
from voxforge.studio.service import StudioError, StudioService  # noqa: E402

WEIGHTS = b"TEST fixture, not a model"


def manifest(**changes) -> dict:
    data = {
        "schema_version": 1, "engine_variant": "fixture-gguf", "label": "Fikstür", "role": "candidate", "loader": "voxcpm2-gguf",
        "model_id": "fixture/model", "revision": "a" * 40, "quantization": "Q8_0", "source_url": None,
        "runtime": {"name": "fixture", "version": "1", "commit": None, "python_env": "main", "modules": [], "device_options": ["cuda", "cpu"]},
        "languages": ["tr"], "capabilities": {"clone": True, "clone_required": True, "style_control": True},
        "license": {"commercial_status": "UNVERIFIED"},
        "files": [{"role": "base_lm", "relative_path": "sub/base.gguf", "size_bytes": len(WEIGHTS), "sha256": hashlib.sha256(WEIGHTS).hexdigest()}],
    }
    return {**data, **changes}


class RegistryFixture(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.registry = ModelRegistry(
            state_path=self.root / "state" / "state.json", models_root=self.root / "models", runtimes_root=self.root / "runtimes",
            hf_hub=self.root / "hub", coqui_root=self.root / "coqui", envs_root=self.root / "envs",
        )

    def declare(self, **changes) -> str:
        data = manifest(**changes)
        folder = self.registry.state_path.parent / "manifests"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{data['engine_variant']}.json").write_text(json.dumps(data), encoding="utf-8")
        return data["engine_variant"]

    def place(self, content: bytes = WEIGHTS) -> Path:
        path = self.root / "models" / "fixture-gguf" / "sub" / "base.gguf"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path


class RegistryTests(RegistryFixture):
    def test_states_from_missing_to_verified(self) -> None:
        variant = self.declare()
        report = self.registry.check(variant)
        self.assertEqual((report["status"], report["installed"]), ("WAITING_MODEL", False))
        self.assertIn("sub/base.gguf", report["problems"][0])
        with self.assertRaisesRegex(ModelError, "Eksik model"):
            self.registry.launch(variant, "cuda")

        self.place(b"short")
        self.assertEqual(self.registry.check(variant)["status"], "INVALID")
        self.place(WEIGHTS[:-1] + b"X")  # aynı boyut, farklı içerik
        self.assertEqual(self.registry.check(variant)["hash_state"], "not_checked")
        self.assertEqual(self.registry.check(variant, hashes=True)["status"], "INVALID")
        self.assertFalse(self.registry.check(variant)["runnable"])

        time.sleep(0.01)
        path = self.place()
        found = self.registry.check(variant)
        self.assertEqual((found["status"], found["installed"]), ("READY_FOR_MODEL_TEST", False))  # bulundu, doğrulanmadı
        launch = self.registry.launch(variant, "cpu")
        self.assertEqual((launch.spec["files"]["base_lm"], launch.spec["hash_state"]), (str(path), "verified"))
        self.assertTrue(self.registry.check(variant)["installed"])

        self.registry.record_run(variant, "cuda", {"kind": "test"})
        self.assertEqual(self.registry.check(variant)["status"], "REAL_MODEL_PASS")
        time.sleep(0.01)
        path.write_bytes(WEIGHTS)  # dosya değişti: eski deneme artık kanıt değil
        self.assertEqual(self.registry.check(variant)["status"], "READY_FOR_MODEL_TEST")

    def test_runtime_and_bad_manifests(self) -> None:
        self.place()
        runtime = {**manifest()["runtime"], "python_env": "none", "repo_dir": "missing"}
        report = self.registry.check(self.declare(runtime=runtime))
        self.assertEqual((report["status"], len(report["problems"])), ("WAITING_RUNTIME", 2))
        outside = [{"role": "weights", "relative_path": "../secret.bin"}]
        self.assertTrue(validate_manifest(manifest(files=outside)))
        self.assertTrue(validate_manifest(manifest(loader="unknown")))
        self.assertTrue(validate_manifest(manifest(languages=["xx"])))
        broken = self.registry.state_path.parent / "manifests" / "broken.json"
        broken.write_text("{", encoding="utf-8")
        reports = {item["engine_variant"]: item for item in self.registry.list()}  # bozuk kayıt listeyi düşürmez
        self.assertEqual(reports["user-broken"]["status"], "INVALID")
        self.assertEqual(reports["fish-drama-3"]["status"], "BLOCKED")
        self.assertEqual(reports["voxcpm2"]["status"], "WAITING_MODEL")
        with self.assertRaises(ModelError):
            self.registry.engine_spec("fish-drama-3")

    def test_local_folder_choice(self) -> None:
        variant = self.declare()
        chosen = self.root / "başka klasör"
        (chosen / "sub").mkdir(parents=True)
        (chosen / "sub" / "base.gguf").write_bytes(WEIGHTS)
        self.assertEqual(self.registry.select_path(variant, chosen)["status"], "READY_FOR_MODEL_TEST")
        for bad in ("models", "\\\\sunucu\\paylasim", self.root / "yok"):
            with self.assertRaises(ModelError):
                self.registry.select_path(variant, bad)
        with self.assertRaises(ModelError):
            self.registry.select_path("voxcpm2", chosen)

    def test_download_text_names_every_file_revision_and_folder(self) -> None:
        wanted = self.registry.get("moss-nano-onnx")
        lines = self.registry.download_commands(wanted, [{"name": item["relative_path"]} for item in wanted["files"]])
        self.assertEqual(len(lines), 2)  # model ve ses çözücü ayrı depolardadır, her biri kendi alt klasörüne iner
        self.assertIn(f"--revision {wanted['revision']} --local-dir", lines[0])
        self.assertEqual(sum(line.split(" --revision ")[0].count(" ") - 2 for line in lines), len(wanted["files"]))

    def test_identity_separates_revision_quantization_and_device(self) -> None:
        base = manifest()
        ids = {
            self.registry.identity(base, "cuda"), self.registry.identity(base, "cpu"),
            self.registry.identity({**base, "quantization": "F16"}, "cuda"), self.registry.identity({**base, "revision": "b" * 40}, "cuda"),
            self.registry.identity({**base, "loader": "voxcpm2"}, "cuda"),
        }
        self.assertEqual(len(ids), 5)
        self.assertEqual(worker_engine_spec("voxcpm2")["model_id"], "openbmb/VoxCPM2@32279effe8c19989596f05d353d1447f51d9e915")

    def test_language_and_capability_refusals(self) -> None:
        reference = self.root / "reference.wav"
        write_wav(reference, 1000)
        manager = EngineManager(self.root / "logs", registry=self.registry)
        service = StudioService(self.root / "projects", manager=manager)
        with self.assertRaisesRegex(StudioError, "dili desteklemiyor"):
            service.create("Freya", "Hello there.", None, engine_id="freya-small", language="en")
        slug = service.create("Freya", "Merhaba.", None, engine_id="freya-small")
        self.assertTrue(service.open(slug).settings.model_id.endswith("#freya-small/cuda"))
        with self.assertRaisesRegex(StudioError, "tek sesli"):
            service.add_voice(slug, "Ela", reference)
        with self.assertRaisesRegex(WorkerError, "Eksik model"):  # sessizce başka modele geçmez
            manager.synthesize("freya-small", {"chunks": ["Merhaba."]}, "cuda")
        self.assertFalse(manager.gpu.held)


class WorkerSafetyTests(unittest.TestCase):
    def test_gguf_command_contract(self) -> None:
        from local_engines import gguf_command

        spec = {"executable": "voxcpm2-cli.exe", "device": "cpu", "files": {"base_lm": "b.gguf", "acoustic": "a.gguf"}}
        command = gguf_command(spec, "Şu ağaç.", Path("o.wav"), Path("r.wav"), {}, 7, style="sakin")
        self.assertEqual(command[:3], ["voxcpm2-cli.exe", "-t", "(sakin)Şu ağaç."])
        self.assertEqual(command[-4:], ["r.wav", "--cpu", "b.gguf", "a.gguf"])
        self.assertIn("2.0", command)
        with self.assertRaises(ValueError):
            gguf_command(spec, "x", Path("o.wav"), Path("r.wav"), {}, 7, reference_text="metin", style="sakin")
        with self.assertRaises(ValueError):
            gguf_command(spec, "x", Path("o.wav"), None, {"top_p": 1}, 7)

    def test_second_manager_waits_for_the_gpu(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            first, second = (GpuLease(Path(tmp) / "gpu.lock") for _ in range(2))
            first.acquire()
            with self.assertRaises(GpuBusy):
                second.acquire(0.2)
            threading.Timer(0.3, first.release).start()
            second.acquire(5)  # sıraya girer, ilk bırakınca alır
            self.assertTrue(second.held)
            second.release()

    def test_offline_flags_reach_every_worker(self) -> None:
        self.assertEqual({worker_env({}, device)["HF_HUB_OFFLINE"] for device in ("cuda", "cpu")}, {"1"})


class FakeManager:
    """TEST manager: answers like a worker, or fails with a scripted error."""

    env: dict = {}

    def __init__(self, registry, fail_at: int | None = None) -> None:
        self.registry, self.fail_at, self.calls, self.unloaded = registry, fail_at, 0, 0

    def synthesize(self, engine, request, device):
        self.calls += 1
        if self.calls == self.fail_at:
            raise WorkerError("OutOfMemoryError: CUDA out of memory")
        write_wav(Path(request["out"]), 1000)
        model = "mock-sine-v1" if engine == "mock" else self.registry.engine_spec(engine)["model_id"]
        return {"worker": {"model": model, "device": device}, "seed": request["seed"], "audio_seconds": 0.5, "rtf": 0.4, "loaded_now": self.calls == 1}

    def status(self):
        return {"load_seconds": 3.0, "pid": None}

    def unload(self):
        self.unloaded += 1


class BenchmarkTests(RegistryFixture):
    def test_benchmark_keeps_unmeasured_cells_empty(self) -> None:
        variant = self.declare()
        reference = self.root / "reference.wav"
        write_wav(reference, 1000)
        manager = FakeManager(self.registry)
        result = bench.run_benchmark(["mock", variant], reference, self.root / "out", manager=manager, registry=self.registry, lines=bench.PILOT_LINES[:2])
        mock, waiting = result["runs"]
        self.assertEqual((mock["status"], mock["lines"][0]["rtf"], mock["lines"][0]["warm"]), ("MOCK", 0.4, False))
        self.assertEqual((waiting["status"], waiting["summary"]["warm_rtf_median"], waiting["lines"][0]["rtf"]), ("NOT_RUN", None, None))
        self.assertIn("WAITING_MODEL", waiting["reason"])
        self.assertIn("| — |", (self.root / "out" / "benchmark.md").read_text(encoding="utf-8"))
        self.assertEqual(json.loads((self.root / "out" / "benchmark.json").read_text(encoding="utf-8"))["runs"][1]["status"], "NOT_RUN")

    def test_oom_stops_without_trying_another_model(self) -> None:
        variant = self.declare(languages=["tr", "en"])
        self.place()
        reference = self.root / "reference.wav"
        write_wav(reference, 1000)
        manager = FakeManager(self.registry, fail_at=2)
        with patch.object(self.registry, "record_run") as recorded:
            result = bench.run_benchmark([variant, "mock"], reference, self.root / "out", manager=manager, registry=self.registry, lines=bench.PILOT_LINES[:3])
        self.assertEqual([run["status"] for run in result["runs"]], ["STOPPED_OOM", "NOT_RUN"], result["runs"][0]["lines"][0]["reason"])
        self.assertEqual([line["status"] for line in result["runs"][0]["lines"]], ["REAL", "FAILED", "NOT_RUN"])
        self.assertEqual((manager.calls, manager.unloaded, recorded.call_count), (2, 1, 1))
        self.assertIn("Gerçek ölçüm yok (NOT_RUN).", bench.promotion_gaps(result["runs"][1], None))

    def test_identity_and_file_hash_are_kept_apart_from_text_accuracy(self) -> None:
        variant = self.declare(languages=["tr", "en"])
        self.place()
        reference = self.root / "reference.wav"
        write_wav(reference, 1000)
        quality = SimpleNamespace(check=lambda *a, **k: {"verdict": "ok", "metrics": {"cer": 0.0, "wer": 0.0, "similarity": 0.71}})
        with patch.object(self.registry, "record_run"):
            result = bench.run_benchmark([variant], reference, self.root / "out", manager=FakeManager(self.registry), registry=self.registry, quality=quality, lines=bench.PILOT_LINES[:2])
        run = result["runs"][0]
        self.assertEqual((run["lines"][0]["similarity"], run["summary"]["mean_similarity"]), (0.71, 0.71))
        self.assertEqual(run["lines"][0]["sha256"], file_sha256(self.root / "out" / run["lines"][0]["wav"]))
        self.assertIn("Ses benzerliği", (self.root / "out" / "benchmark.md").read_text(encoding="utf-8"))

    def test_benchmark_command_with_text_check_prints_its_table_and_closes_whisper(self) -> None:
        out = self.root / "out"

        def fake_run(variants, reference, folder, **kwargs) -> None:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "benchmark.md").write_text("TABLO", encoding="utf-8")

        with patch.object(bench, "run_benchmark", fake_run), patch("voxforge.quality.asr.AsrClient.close") as closed, patch("builtins.print") as printed:
            self.assertEqual(models_main(["benchmark", "--variants", "mock", "--asr", "--out", str(out)]), 0)
        closed.assert_called_once()
        printed.assert_called_with("TABLO")

    def test_adapter_uses_the_registry_device(self) -> None:
        variant = self.declare()
        self.registry.select_device(variant, "cpu")
        adapter = WorkerEngineAdapter(variant, FakeManager(self.registry))
        self.assertEqual((adapter.capabilities.device, adapter.capabilities.model_id[-4:]), ("cpu", "/cpu"))


if __name__ == "__main__":
    unittest.main()
