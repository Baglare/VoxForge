"""Speaker-identity check calibrated per character (VF-025).

ECAPA cosine values depend on the voice, the clip length and the language, so there is no
universal "same speaker" number. A take is judged only against *trusted* takes of the same
character in the same language; otherwise the value is shown as "not calibrated".
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from statistics import mean, pstdev
from typing import Any, Iterable

from voxforge.quality.checks import VERDICT_LABELS, Finding, final_verdict

MIN_TRUSTED_TAKES = 3
MIN_SECONDS = 2.0  # daha kısa kliplerde gömme kararsız
MIN_SPREAD = 0.03  # az örnekle hesaplanan sapma gerçekçi olmayan darlıkta çıkmasın
SPREAD_FACTOR = 3.0


@dataclass(frozen=True)
class IdentityBaseline:
    """Similarities (take vs. character reference) of takes a person approved."""

    language: str
    similarities: tuple[float, ...]

    @property
    def calibrated(self) -> bool:
        return len(self.similarities) >= MIN_TRUSTED_TAKES

    @property
    def floor(self) -> float | None:
        if not self.calibrated:
            return None
        return round(mean(self.similarities) - SPREAD_FACTOR * max(MIN_SPREAD, pstdev(self.similarities)), 4)


def baseline_from_reports(reports: Iterable[dict[str, Any] | None], language: str) -> IdentityBaseline:
    """Approved takes' reports -> baseline; other languages and short clips are left out."""
    values = []
    for report in reports:
        metrics = (report or {}).get("metrics") or {}
        used = ((report or {}).get("language") or {}).get("used", "tr")
        if used == language and isinstance(metrics.get("similarity"), (int, float)) and (metrics.get("duration") or 0) >= MIN_SECONDS:
            values.append(float(metrics["similarity"]))
    return IdentityBaseline(language, tuple(values))


def apply_identity_baseline(report: dict[str, Any], baseline: IdentityBaseline | None) -> dict[str, Any]:
    metrics = report["metrics"]
    similarity = metrics.get("similarity")
    if not isinstance(similarity, (int, float)):
        report["identity"] = {"status": "not_measured"}
        return report
    used = report["language"]["used"]
    reason = None
    if baseline is None or baseline.language != used or not baseline.calibrated:
        reason = f"aynı dilde en az {MIN_TRUSTED_TAKES} onaylı örnek yok"
    elif (metrics.get("duration") or 0) < MIN_SECONDS:
        reason = f"klip {MIN_SECONDS:g} sn'den kısa"
    if reason:
        report["identity"] = {"status": "not_calibrated", "reason": reason}
        return report
    floor = baseline.floor
    report["identity"] = {"status": "checked", "floor": floor, "trusted_takes": len(baseline.similarities)}
    if similarity >= floor:
        return report
    finding = Finding(
        "identity_drift", "minor", "medium", "speaker",
        f"Ses benzerliği {similarity:.3f}; bu karakterin onaylı {len(baseline.similarities)} örneğinin alt sınırı {floor:.3f}. Dinleyerek karar verin.",
        evidence={"similarity": similarity, "floor": floor},
    )
    findings = [*report["findings"], {**asdict(finding), "label": finding.label}]
    rebuilt = [Finding(**{k: v for k, v in item.items() if k != "label"}) for item in findings]
    verdict = final_verdict(rebuilt, bool(report["asr_checked"]))
    return {**report, "findings": findings, "verdict": verdict, "verdict_label": VERDICT_LABELS[verdict], "retake_recommended": verdict == "problem"}
