# -*- coding: utf-8 -*-
"""Loaders of the optional local engines (VF-026).

Every loader gets a ``spec`` written by ``voxforge.models.registry`` after the files were
checked: absolute local paths, the pinned revision and the pinned runtime checkout. No repo id
is ever given to a library here, and the worker's network guard is already on, so a missing
file is an error and never a download.

Status: the calls follow the official sources at the commits pinned in
``voxforge/models/manifests.json``. They were NOT run with real weights yet.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

VOXCPM_BASE = {"cfg_value": 2.0, "inference_timesteps": 10}
CLI_TIMEOUT_SECONDS = 1500


def _use_repo(spec: dict[str, Any]) -> Path:
    repo = Path(spec["repo_dir"])
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    return repo


def _only(settings: dict[str, Any], allowed: tuple[str, ...], engine: str) -> None:
    unknown = sorted(set(settings) - set(allowed))
    if unknown:
        raise ValueError(f"{engine} bu ayarları desteklemiyor: {unknown}")


def _info(spec: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "model": spec["identity"],
        "source": {"model": spec["model_id"], "revision": spec["revision"], "path": spec["model_dir"],
                   "runtime_commit": spec.get("runtime_commit"), "hash_state": spec.get("hash_state")},
        "sample_rate": spec.get("sample_rate"), **extra,
    }


# ---- VoxCPM2 GGUF: llama.cpp-omni voxcpm2-cli -----------------------------------------------
def gguf_command(
    spec: dict[str, Any], text: str, out_path: Path, reference: Path | None, settings: dict[str, Any], seed: int,
    reference_text: str | None = None, style: str | None = None, voice_design: bool = False,
) -> list[str]:
    """Command line of one chunk (pure, so the contract is testable without the program)."""
    _only(settings, tuple(VOXCPM_BASE), "VoxCPM2 GGUF")
    if voice_design and (reference is not None or reference_text is not None or not style):
        raise ValueError("Ses tasarımı için yalnız ses tanımı ve metin verin.")
    if reference is None and not voice_design:
        raise ValueError("VoxCPM2 referans ses ister.")
    if style and reference_text is not None:
        raise ValueError("Stil yönergesi Ultimate Cloning ile birlikte kullanılamaz.")
    values = {**VOXCPM_BASE, **settings}
    command = [
        spec["executable"], "-t", f"({style}){text}" if style else text, "-o", str(out_path),
        "--cfg", str(float(values["cfg_value"])), "--timesteps", str(int(values["inference_timesteps"])), "--seed", str(int(seed)),
    ]
    if reference_text is not None:
        if not reference_text.strip():
            raise ValueError("Ultimate Cloning için referansın birebir transkripti gerekli.")
        command += ["--prompt-wav", str(reference), "--prompt-text", reference_text.strip()]
    elif reference is not None:
        command += ["-r", str(reference)]
    if spec["device"] == "cpu":
        command.append("--cpu")
    return [*command, spec["files"]["base_lm"], spec["files"]["acoustic"]]


def load_voxcpm_gguf(device: str, spec: dict[str, Any]) -> tuple[Callable[..., dict[str, Any]], dict[str, Any]]:
    from run_engine import save_pcm16

    from voxforge.processes import bind_to_parent

    def synth(text, out_path, reference, settings, seed, reference_text=None, style=None, voice_design=False, language="tr"):
        import soundfile

        with tempfile.TemporaryDirectory(prefix="voxforge-gguf-") as folder:
            target = Path(folder) / "out.wav"
            command = gguf_command(spec, text, target, reference, settings, seed, reference_text, style, voice_design)
            process = subprocess.Popen(
                command, cwd=str(Path(spec["executable"]).parent), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            bind_to_parent(process)
            try:
                output, _ = process.communicate(timeout=CLI_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise RuntimeError(f"voxcpm2-cli {CLI_TIMEOUT_SECONDS} saniyede bitmedi.") from None
            log = output.decode("utf-8", "replace")
            if process.returncode or not target.is_file():
                raise RuntimeError(f"voxcpm2-cli başarısız (çıkış {process.returncode}): {log[-600:].strip()}")
            samples, rate = soundfile.read(target, dtype="float32", always_2d=True)
            save_pcm16(out_path, samples, rate)
        return {"applied": {**VOXCPM_BASE, **settings, "mode": "ultimate" if reference_text else "controllable"}}

    return synth, _info(
        spec, defaults=dict(VOXCPM_BASE),
        note="Her parça ayrı süreçte: süre model yükünü de içerir. VRAM ölçümü süreç dışından yapılır.",
    )


# ---- MOSS-TTS-Nano ---------------------------------------------------------------------------
def load_moss_nano_onnx(device: str, spec: dict[str, Any]) -> tuple[Callable[..., dict[str, Any]], dict[str, Any]]:
    from run_engine import save_pcm16

    _use_repo(spec)
    from onnx_tts_runtime import OnnxTtsRuntime

    runtime = OnnxTtsRuntime(
        spec["model_dir"], thread_count=max(1, (os.cpu_count() or 4) // 2), execution_provider=device,
        output_dir=tempfile.mkdtemp(prefix="voxforge-moss-"),
    )

    def synth(text, out_path, reference, settings, seed, language="tr"):
        if reference is None:
            raise ValueError("MOSS-TTS-Nano referans ses ister.")
        _only(settings, (), "MOSS-TTS-Nano")
        # WeTextProcessing kapalı: metin zaten VoxForge normalizasyonundan geçti.
        result = runtime.synthesize(
            text=text, prompt_audio_path=str(reference), streaming=False, enable_wetext=False,
            enable_normalize_tts_text=False, seed=int(seed),
        )
        save_pcm16(out_path, result["waveform"], result["sample_rate"])
        return {"applied": {"sample_mode": result.get("sample_mode"), "downmixed_to_mono": True}}

    return synth, _info(spec, defaults={}, note="Stereo çıktı tek kanala indirilir.")


def load_moss_nano(device: str, spec: dict[str, Any]) -> tuple[Callable[..., dict[str, Any]], dict[str, Any]]:
    from run_engine import save_pcm16

    _use_repo(spec)
    from moss_tts_nano_runtime import NanoTTSService

    root = Path(spec["model_dir"])
    service = NanoTTSService(
        checkpoint_path=root / "MOSS-TTS-Nano-100M", audio_tokenizer_path=root / "MOSS-Audio-Tokenizer-Nano",
        device=device, output_dir=tempfile.mkdtemp(prefix="voxforge-moss-"),
    )
    service.get_model()
    if str(service.device).split(":")[0] != device:
        raise RuntimeError(f"MOSS-TTS-Nano {device} istendi ama {service.device} üzerinde yüklendi.")

    def synth(text, out_path, reference, settings, seed, language="tr"):
        if reference is None:
            raise ValueError("MOSS-TTS-Nano referans ses ister.")
        _only(settings, (), "MOSS-TTS-Nano")
        result = service.synthesize(text=text, mode="voice_clone", prompt_audio_path=str(reference), seed=int(seed))
        Path(result["audio_path"]).unlink(missing_ok=True)
        save_pcm16(out_path, result["waveform_numpy"], result["sample_rate"])
        return {"applied": {"downmixed_to_mono": True}}

    return synth, _info(spec, defaults={}, dtype=str(service.dtype), note="Stereo çıktı tek kanala indirilir.")


# ---- FreyaTTS-small --------------------------------------------------------------------------
def load_freya(device: str, spec: dict[str, Any]) -> tuple[Callable[..., dict[str, Any]], dict[str, Any]]:
    from run_engine import save_pcm16

    _use_repo(spec)
    import torch
    from freyatts import pipeline
    from voxcpm.modules.audiovae import AudioVAEConfigV2, AudioVAEV2

    def local_vae(target: str = "cuda", token: str | None = None) -> Any:
        """The library fetches this file from the Hub; the verified local copy is used instead."""
        vae = AudioVAEV2(AudioVAEConfigV2())
        checkpoint = torch.load(spec["files"]["codec"], map_location="cpu", weights_only=True)
        vae.load_state_dict(checkpoint.get("state_dict", checkpoint), strict=False)
        vae = vae.to(target).float().eval()
        for parameter in vae.parameters():
            parameter.requires_grad = False
        return vae

    pipeline.load_audio_vae = local_vae
    tts = pipeline.FreyaTTS.from_pretrained(spec["model_dir"], device=device)
    voice_seed = int(tts.seed)

    def synth(text, out_path, reference, settings, seed, language="tr"):
        if language != "tr":
            raise ValueError("FreyaTTS-small yalnız Türkçe okur.")
        if reference is not None:
            raise ValueError("FreyaTTS-small ses klonlamaz; referans verilemez.")
        _only(settings, ("steps",), "FreyaTTS-small")
        steps = int(settings.get("steps", 32))
        save_pcm16(out_path, tts.synthesize(text, steps=steps, seed=voice_seed), tts.sample_rate)
        return {
            "applied": {"steps": steps, "voice_seed": voice_seed},
            "warnings": ["Bu modelde tohum konuşmacıyı seçer; aynı ses için sabit tutuldu, yeni take aynı çıkar."],
        }

    return synth, _info(spec, defaults={"steps": 32})


LOCAL_LOADERS = {
    "voxcpm2-gguf": load_voxcpm_gguf,
    "moss-nano-onnx": load_moss_nano_onnx,
    "moss-nano": load_moss_nano,
    "freya-small": load_freya,
}
TORCH_FREE = ("voxcpm2-gguf", "moss-nano-onnx")  # CUDA varlığı torch ile sınanmaz
