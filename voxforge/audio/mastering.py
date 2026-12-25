"""Smart Mastering (VF-033): versioned finishing chains for four uses. None is a default.

A master is an ordinary effect chain, so the preview and the exported file are the same samples,
the clean take is only read, and "off" is simply the clean take. ``level`` closes only part of
the gap to its target: a whispered line stays quieter than a shouted one. Numbers in the report
are measured on the audio; whether a line still sounds natural is for the listener to decide.
"""

from __future__ import annotations

from typing import Any

from voxforge.audio.effects import DEVICE_PRESETS, MAX_STEPS, validate_chain

MASTER_VERSION = "ms-1"
MASTERS: dict[str, dict[str, Any]] = {
    "game": {"label": "Oyun repliği", "note": "Anlaşılır ve dengeli; −18 LUFS'a yaklaşır, fısıltı-bağırma farkı kalır.", "chain": [
        {"op": "highpass", "hz": 75, "order": 2}, {"op": "level", "lufs": -20, "amount": 1, "max_db": 12}, {"op": "deess", "hz": 6000, "threshold_db": -7, "max_db": 5},
        {"op": "compress", "threshold_db": -22, "ratio": 2.2, "attack_ms": 8, "release_ms": 140, "makeup_db": 0}, {"op": "level", "lufs": -18, "amount": 0.8, "max_db": 9}]},
    "radio": {"label": "Telsiz / terminal altlığı", "note": "Dar bantlı efektten önce sesi sıkılaştırır; −16 LUFS.", "chain": [
        {"op": "highpass", "hz": 110, "order": 2}, {"op": "level", "lufs": -20, "amount": 1, "max_db": 12},
        {"op": "compress", "threshold_db": -26, "ratio": 4, "attack_ms": 4, "release_ms": 110, "makeup_db": 0}, {"op": "level", "lufs": -16, "amount": 1, "max_db": 12}]},
    "narrator": {"label": "Anlatıcı / sesli kitap", "note": "Çok hafif işlem; −20 LUFS'a yaklaşır, nefes ve vurgu korunur.", "chain": [
        {"op": "highpass", "hz": 60, "order": 2}, {"op": "level", "lufs": -21, "amount": 1, "max_db": 12}, {"op": "deess", "hz": 6500, "threshold_db": -6, "max_db": 4},
        {"op": "compress", "threshold_db": -24, "ratio": 1.6, "attack_ms": 15, "release_ms": 220, "makeup_db": 0}, {"op": "level", "lufs": -20, "amount": 0.9, "max_db": 9}]},
    "dub": {"label": "Dublaj", "note": "Yayın düzeyi −23 LUFS'a yaklaşır; müzik altında anlaşılırlık.", "chain": [
        {"op": "highpass", "hz": 80, "order": 2}, {"op": "level", "lufs": -23, "amount": 1, "max_db": 12}, {"op": "eq", "hz": 3200, "gain_db": 1.2, "q": 0.9},
        {"op": "compress", "threshold_db": -26, "ratio": 2, "attack_ms": 10, "release_ms": 160, "makeup_db": 0}, {"op": "level", "lufs": -23, "amount": 0.9, "max_db": 9}]},
}


def chain_for(master: str | None, device_chain: list[dict[str, Any]] | None = None, *, denoise: bool = False) -> list[dict[str, Any]]:
    """Finishing first, then the device sound. Noise reduction only when asked for."""
    if master and master not in MASTERS:
        raise ValueError("Bilinmeyen mastering seçimi.")
    chain = [*([{"op": "denoise"}] if denoise else []), *(MASTERS[master]["chain"] if master else []), *(device_chain or [])]
    if len(chain) > MAX_STEPS:
        raise ValueError(f"Mastering ve efekt birlikte en çok {MAX_STEPS} adım olabilir.")
    return validate_chain(chain)


assert not set(MASTERS) & (set(DEVICE_PRESETS) - {"radio"})
