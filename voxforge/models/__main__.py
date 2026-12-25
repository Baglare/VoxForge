"""Command line of the local model registry.

    python -m voxforge.models list
    python -m voxforge.models check voxcpm2-gguf-q8 --hash
    python -m voxforge.models path moss-nano-onnx D:\\Modeller\\MOSS-TTS-Nano-ONNX
    python -m voxforge.models plan
    python -m voxforge.models benchmark --variants voxcpm2,moss-nano-onnx --reference referans.wav --asr
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from voxforge.models.registry import REPO_ROOT, STATUS_LABELS, ModelError, default_registry


def _gb(value: int | None) -> str:
    return "bilinmiyor" if value is None else f"{value / 1e9:.2f} GB"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m voxforge.models", description="Yerel model kaydı. Hiçbir komut indirme yapmaz.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Bütün modellerin durumu")
    check = commands.add_parser("check", help="Bir modelin dosyalarını ve ortamını denetle")
    check.add_argument("variant")
    check.add_argument("--hash", action="store_true", help="SHA özetlerini de hesapla")
    check.add_argument("--json", action="store_true")
    path = commands.add_parser("path", help="Yerel klasör seç; klasör verilmezse varsayılana dön")
    path.add_argument("variant")
    path.add_argument("folder", nargs="?")
    device = commands.add_parser("device", help="Cihaz seç")
    device.add_argument("variant")
    device.add_argument("device", choices=("cuda", "cpu"))
    commands.add_parser("plan", help="Eksik dosyaları kaynak, sürüm ve boyutla göster")
    bench = commands.add_parser("benchmark", help="Ortak cümlelerle karşılaştır")
    bench.add_argument("--variants", required=True, help="Virgülle ayrılmış kimlikler")
    bench.add_argument("--reference", type=Path, help="İzinli referans WAV")
    bench.add_argument("--lines", type=int, default=0, help="Yalnız ilk N cümle")
    bench.add_argument("--asr", action="store_true", help="Whisper ile metin denetimi (CPU)")
    bench.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    registry = default_registry()
    try:
        if args.command == "list":
            for item in registry.list():
                print(f"{item['engine_variant']:<22} {item['status']:<21} {item['label']}")
                for problem in item["problems"][:3]:
                    print(f"{'':<22} - {problem}")
        elif args.command in ("check", "path"):
            if args.command == "path":
                registry.select_path(args.variant, args.folder)
            report = registry.check(args.variant, hashes=getattr(args, "hash", False))
            if getattr(args, "json", False):
                print(json.dumps(report, ensure_ascii=False, indent=1))
            else:
                print(f"{report['label']}: {report['status']} ({STATUS_LABELS[report['status']]})")
                print(f"Klasör: {report.get('folder')}\nÖzetler: {report.get('hash_state')}")
                for problem in report["problems"]:
                    print(f"- {problem}")
            return 0 if report["runnable"] else 1
        elif args.command == "device":
            registry.select_device(args.variant, args.device)
        elif args.command == "plan":
            for item in registry.list():
                if item["runnable"] or item["status"] == "BLOCKED" or item.get("equivalent_to"):
                    continue
                print(f"\n{item['label']} — {item['status']} — eksik {_gb(item.get('missing_bytes'))}\n  Klasör: {item.get('folder')}")
                for line in item["problems"] + item.get("setup", []):
                    print(f"  {line}")
        else:
            from voxforge.benchmark.local_models import PILOT_LINES, default_output, run_benchmark
            from voxforge.playground.workers import EngineManager
            from voxforge.quality.asr import AsrClient
            from voxforge.quality.director import QualityDirector

            out = args.out or default_output(REPO_ROOT / "outputs" / "models")
            manager = EngineManager(out / "logs")
            asr = AsrClient(out / "logs") if args.asr else None
            try:
                run_benchmark(
                    [v.strip() for v in args.variants.split(",") if v.strip()], args.reference, out, manager=manager, registry=registry,
                    quality=QualityDirector(asr) if asr else None, lines=PILOT_LINES[: args.lines or None], progress=print,
                )
            finally:
                manager.close()
                if asr:
                    asr.close()
            print((out / "benchmark.md").read_text(encoding="utf-8"))
    except ModelError as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
