"""Pilot comparison of local engines (VF-026).

Same lines, same permitted reference, same seed for every engine, one engine at a time.
A cell that was not measured stays ``None`` and its row says ``NOT_RUN`` with the reason; a
missing model never becomes 0 or an estimate. Mock runs carry ``MOCK`` and take no part in
comparisons. The runner never changes the default engine: ``promotion_gaps`` only lists what
is still missing before a person may decide that.

    RTF = synthesis seconds / audio seconds   (model loading is reported separately)
"""

from __future__ import annotations

import statistics
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

from voxforge.engines import SynthesisRequest
from voxforge.models import ModelError, ModelRegistry
from voxforge.playground.adapter import WorkerEngineAdapter
from voxforge.playground.workers import EngineManager, WorkerError
from voxforge.runs import utc_now_iso, write_json_atomic
from voxforge.studio.project import file_sha256
from voxforge.text import normalize_text

NOT_RUN, REAL, MOCK, FAILED, STOPPED = "NOT_RUN", "REAL", "MOCK", "FAILED", "STOPPED_OOM"
MAX_CER_LOSS = 0.01


@dataclass(frozen=True)
class PilotLine:
    id: str
    language: str
    category: str
    text: str


PILOT_LINES = (
    PilotLine("tr-short", "tr", "kısa", "Kapıyı yavaşça kapat."),
    PilotLine("tr-long", "tr", "uzun", "Yağmur dindiğinde sokak lambaları tek tek yandı, ama kimse evinden çıkmadı; herkes tepedeki çanın bir kez daha çalmasını bekliyordu."),
    PilotLine("tr-number", "tr", "sayı ve tarih", "Toplantı 14 Mart 2027 günü saat 09:30'da, 3. katta yapılacak."),
    PilotLine("tr-name", "tr", "özel isim", "Çağla ile Oğuzhan, Iğdır'dan Şile'ye doğru yola çıktı."),
    PilotLine("tr-fear", "tr", "duygu: korku", "Sesini çıkarma. Merdivende biri var."),
    PilotLine("tr-joy", "tr", "duygu: sevinç", "Başardık! Köprü ayakta, herkes sağ salim karşıya geçti!"),
    PilotLine("tr-narration", "tr", "anlatım", "Eski fener yıllardır yanmıyordu. O gece, hiç kimse dokunmadan yandı. Balıkçılar kıyıya koştu. Işığın altında ıslak bir mektup duruyordu."),
    PilotLine("en-short", "en", "short", "Close the door quietly."),
    PilotLine("en-long", "en", "long", "When the rain stopped, the street lamps lit up one by one, yet nobody left their homes, because everyone was waiting for the bell on the hill to ring once more."),
    PilotLine("en-number", "en", "number and date", "The train leaves at 7:45 on platform 12, and the ticket costs $18."),
    PilotLine("en-anger", "en", "emotion: anger", "You promised me the map, and you sold it to them!"),
    PilotLine("en-narration", "en", "narration", "The old lighthouse had been dark for years. That night it lit itself. The fishermen ran to the shore. A wet letter lay under the light."),
)


def _process_usage(pid: int | None) -> dict[str, float | None]:
    try:
        import psutil

        process = psutil.Process(pid)
        times = process.cpu_times()
        return {"ram_mb": round(process.memory_info().rss / 2**20, 1), "cpu_seconds": round(times.user + times.system, 2)}
    except Exception:  # noqa: BLE001 - psutil yoksa veya süreç kapandıysa ölçüm boş kalır
        return {"ram_mb": None, "cpu_seconds": None}


def is_oom(error: str) -> bool:
    text = error.lower()
    return "out of memory" in text or "outofmemory" in text or "bad allocation" in text


def _empty_line(line: PilotLine, reason: str) -> dict[str, Any]:
    return {
        "id": line.id, "status": NOT_RUN, "reason": reason, "seconds": None, "audio_seconds": None, "rtf": None, "warm": None,
        "vram": None, "ram_mb": None, "cpu_seconds": None, "cer": None, "wer": None, "similarity": None, "verdict": None, "wav": None, "sha256": None,
    }


def _summary(lines: list[dict[str, Any]]) -> dict[str, Any]:
    done = [line for line in lines if line["status"] in (REAL, MOCK)]
    warm = [line["rtf"] for line in done if line["warm"] and line["rtf"] is not None]
    cers = [line["cer"] for line in done if line["cer"] is not None]
    same = [line["similarity"] for line in done if line["similarity"] is not None]
    peaks = [line["vram"]["peak_mb"] for line in done if line["vram"] and line["vram"].get("peak_mb") is not None]
    return {
        "completed": len(done), "planned": len(lines),
        "warm_rtf_median": round(statistics.median(warm), 3) if warm else None,
        "mean_cer": round(statistics.fmean(cers), 4) if cers else None,
        "mean_similarity": round(statistics.fmean(same), 3) if same else None,
        "problem_lines": sum(line["verdict"] == "problem" for line in done) if cers else None,
        "vram_peak_mb": max(peaks) if peaks else None,
    }


def run_benchmark(
    variants: Sequence[str], reference: Path | None, out_dir: Path, *, manager: EngineManager, registry: ModelRegistry,
    quality: Any = None, lines: Sequence[PilotLine] = PILOT_LINES, seed: int = 1234,
    progress: Callable[[str], None] = lambda _message: None,
) -> dict[str, Any]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {
        "schema_version": 1, "kind": "local_model_benchmark", "created_at": utc_now_iso(), "seed": seed,
        "reference_sha256": file_sha256(reference) if reference else None,
        "rtf_definition": "sentez süresi / ses süresi; model yükü ayrı", "asr": quality is not None,
        "lines": [asdict(line) for line in lines], "runs": [],
    }
    stopped: str | None = None
    for variant in variants:
        run = _run_variant(variant, reference, out_dir, manager, registry, quality, lines, seed, stopped, progress)
        result["runs"].append(run)
        if run["status"] == STOPPED:
            stopped = f"{variant} bellek yetmediği için durdu; kalan modeller otomatik denenmedi."
        write_json_atomic(out_dir / "benchmark.json", result)
    (out_dir / "benchmark.md").write_text(render_markdown(result), encoding="utf-8", newline="\n")
    return result


def _run_variant(variant, reference, out_dir, manager, registry, quality, lines, seed, stopped, progress) -> dict[str, Any]:
    mock = variant == "mock"
    run: dict[str, Any] = {
        "variant": variant, "label": "TEST/MOCK sentetik ton" if mock else variant, "status": NOT_RUN, "reason": None,
        "model": None, "device": None, "load_seconds": None, "load_vram_peak_mb": None, "runtime": None, "lines": [],
    }

    def finish(status: str, reason: str | None) -> dict[str, Any]:
        done = {line["id"] for line in run["lines"]}
        run["lines"] += [_empty_line(line, reason or "Bu satıra gelinmedi.") for line in lines if line.id not in done]
        run.update(status=status, reason=reason, summary=_summary(run["lines"]))
        return run

    if stopped:
        return finish(NOT_RUN, stopped)
    if not mock:
        try:
            report = registry.check(variant)
        except ModelError as exc:
            return finish(NOT_RUN, str(exc))
        run["label"] = report["label"]
        run["license"] = (report.get("license") or {}).get("commercial_status")
        if not report["runnable"]:
            return finish(NOT_RUN, f"{report['status']}: " + "; ".join(report["problems"][:3]))
    adapter = WorkerEngineAdapter(variant, manager)
    caps = adapter.capabilities
    run.update(model=caps.model_id, device=caps.device)
    if caps.needs_reference and reference is None:
        return finish(NOT_RUN, "İzinli referans ses seçilmedi.")
    cpu_before: float | None = None
    for line in lines:
        if line.language not in caps.languages:
            run["lines"].append(_empty_line(line, f"Model {line.language} dilini desteklemiyor."))
            continue
        progress(f"{run['label']} · {line.id}")
        wav = out_dir / "audio" / variant / f"{line.id}.wav"
        wav.parent.mkdir(parents=True, exist_ok=True)
        spoken = normalize_text(line.text, language=line.language).spoken
        try:
            made = adapter.synthesize(
                SynthesisRequest(text=spoken, out_path=wav, language=line.language, reference_path=reference, preset={}), seed=seed,
            )
        except WorkerError as exc:
            run["lines"].append({**_empty_line(line, str(exc)), "status": FAILED})
            if is_oom(str(exc)):
                manager.unload()  # belleği bırak, başka ayar veya model deneme
                return finish(STOPPED, "GPU belleği yetmedi; koşu kontrollü durduruldu.")
            continue
        except Exception as exc:  # noqa: BLE001 - satır hatası raporlanır, sonraki satır denenir
            run["lines"].append({**_empty_line(line, f"{type(exc).__name__}: {exc}"), "status": FAILED})
            continue
        params, vram = made.params, made.params.get("vram") or {}
        status = manager.status() if hasattr(manager, "status") else {}
        if params.get("model_loaded_now"):
            run.update(load_seconds=status.get("load_seconds"), load_vram_peak_mb=status.get("load_vram_peak_mb"))
        run["runtime"] = params.get("runtime")
        usage = _process_usage(status.get("pid"))
        cpu, cpu_before_line = usage["cpu_seconds"], cpu_before
        cpu_before = cpu
        check = quality.check(wav, spoken, language=line.language, reference=reference, join=params.get("join")) if quality and not mock else None
        metrics = (check or {}).get("metrics") or {}
        run["lines"].append({
            "id": line.id, "status": MOCK if mock else REAL, "reason": None,
            "seconds": params.get("rtf") * params["audio_seconds"] if params.get("rtf") is not None else None,
            "audio_seconds": params.get("audio_seconds"), "rtf": params.get("rtf"), "warm": not params.get("model_loaded_now"),
            "vram": {
                "peak_mb": params.get("vram_peak_mb"), "allocated_mb": vram.get("allocated_mb"), "reserved_mb": vram.get("reserved_mb"),
                "device_used_mb": vram.get("device_used_mb"), "device_total_mb": vram.get("device_total_mb"),
            } if vram.get("cuda") else None,
            "ram_mb": usage["ram_mb"], "cpu_seconds": round(cpu - cpu_before_line, 2) if cpu is not None and cpu_before_line is not None else None,
            "cer": metrics.get("cer"), "wer": metrics.get("wer"), "similarity": metrics.get("similarity"), "verdict": (check or {}).get("verdict"),
            "wav": str(wav.relative_to(out_dir)), "sha256": file_sha256(wav),
        })
        if not mock:
            registry.record_run(variant, caps.device, {"kind": "benchmark", "line": line.id, "rtf": params.get("rtf")})
    return finish(MOCK if mock else REAL if any(line["status"] == REAL for line in run["lines"]) else FAILED, None)


def promotion_gaps(run: dict[str, Any], baseline: dict[str, Any] | None, *, listened: bool = False) -> list[str]:
    """What still stops this engine from being offered as a default. Written before any result."""
    gaps = []
    if run["status"] != REAL:
        return [f"Gerçek ölçüm yok ({run['status']})."]
    summary = run["summary"]
    if summary["completed"] < summary["planned"]:
        gaps.append(f"{summary['planned'] - summary['completed']} satır tamamlanmadı.")
    if baseline is None or baseline["status"] != REAL:
        gaps.append("Aynı koşuda VoxCPM2 karşılaştırması yok.")
    elif summary["mean_cer"] is None or baseline["summary"]["mean_cer"] is None:
        gaps.append("Metin doğruluğu ölçülmedi.")
    elif summary["mean_cer"] > baseline["summary"]["mean_cer"] + MAX_CER_LOSS:
        gaps.append("Metin hatası VoxCPM2'den fazla.")
    if summary["problem_lines"]:
        gaps.append(f"{summary['problem_lines']} satırda yüksek güvenli kalite sorunu var.")
    if not listened:
        gaps.append("Kör insan dinlemesi yapılmadı.")
    if run.get("license") != "VERIFIED":
        gaps.append("Lisansın kullanım amacına uygunluğu onaylanmadı.")
    return gaps


def _cell(value: Any) -> str:
    return "—" if value is None else f"{value:g}" if isinstance(value, float) else str(value)


def render_markdown(result: dict[str, Any]) -> str:
    rows = [
        "# Yerel model karşılaştırması", "",
        f"Tarih: {result['created_at']} · tohum {result['seed']} · RTF = {result['rtf_definition']}", "",
        "Boş hücre (—) ölçülmedi demektir, sıfır değildir. TEST/MOCK satırı ses kalitesi veya hız kanıtı sayılmaz. Ses benzerliği yalnız aynı referansla üretilen sesleri kendi arasında sıralar; evrensel eşiği yoktur.", "",
        "| Model | Durum | Satır | Yükleme sn | Sıcak RTF | CER | Ses benzerliği | Sorunlu | VRAM tepe MB | Neden |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    baseline = next((run for run in result["runs"] if run["variant"] == "voxcpm2"), None)
    for run in result["runs"]:
        s = run["summary"]
        rows.append("| " + " | ".join([
            run["label"], run["status"], f"{s['completed']}/{s['planned']}", _cell(run["load_seconds"]), _cell(s["warm_rtf_median"]),
            _cell(s["mean_cer"]), _cell(s["mean_similarity"]), _cell(s["problem_lines"]), _cell(s["vram_peak_mb"]), (run["reason"] or "").replace("|", "/"),
        ]) + " |")
    rows += ["", "## Varsayılan olması için eksikler", ""]
    for run in result["runs"]:
        if run["variant"] != "voxcpm2" and run["status"] != MOCK:
            rows.append(f"- **{run['label']}**: " + " ".join(promotion_gaps(run, baseline)))
    return "\n".join(rows) + "\n"


def default_output(root: Path) -> Path:
    return Path(root) / "benchmarks" / time.strftime("%Y%m%d-%H%M%S")
