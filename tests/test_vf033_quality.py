"""VF-033: acoustic measurements, continuity, take scoring and the quality map (synthetic signals)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

from voxforge.audio import acoustics
from voxforge.playground.workers import EngineManager
from voxforge.quality import continuity, scoring
from voxforge.studio import heatmap, lines
from voxforge.studio.service import StudioService

RATE = 48000


def voice(seconds: float, f0: float = 140.0, level: float = 0.2, *, noise: float = 0.0, rate: int = RATE) -> np.ndarray:
    """Harmonic 'words' of 0.45 s with 0.15 s gaps."""
    t = np.arange(int(seconds * rate)) / rate
    tone = sum(np.sin(2 * np.pi * f0 * k * t) / k for k in range(1, 30) if f0 * k < rate / 2 * 0.9)
    gate = ((t % 0.6) < 0.45).astype(float)
    gate = np.convolve(gate, np.hanning(int(0.02 * rate)) / np.hanning(int(0.02 * rate)).sum(), mode="same")
    x = tone * gate
    return x / np.abs(x).max() * level + np.random.default_rng(1).normal(0, noise, len(t))


class AcousticTests(unittest.TestCase):
    def test_reference_measurements_follow_the_signal(self) -> None:
        clean = acoustics.reference_metrics(voice(8, noise=1e-4), RATE)
        noisy = acoustics.reference_metrics(voice(8, noise=1e-2), RATE)
        self.assertAlmostEqual(clean["f0"], 140, delta=4)
        self.assertGreater(clean["snr_db"], noisy["snr_db"] + 25)
        self.assertAlmostEqual(noisy["noise_dbfs"], -40, delta=2)
        self.assertEqual(clean["clipped_samples"], 0)
        self.assertGreater(acoustics.reference_metrics(np.clip(voice(8, level=2.0), -1, 1), RATE)["clipped_samples"], 100)
        self.assertEqual(acoustics.reference_metrics(np.zeros(RATE * 3), RATE)["speech_seconds"], 0)

    def test_pitch_is_not_an_octave_off(self) -> None:
        for f0 in (90, 200, 320):
            pitch = acoustics.track_f0(voice(2, f0, rate=acoustics.RATE))
            self.assertAlmostEqual(float(np.nanmedian(pitch)), f0, delta=f0 * 0.03)


def line(number: int, *, accepted: bool = False, emotion: str = "", similarity: float = 0.8, reliable: bool = True, language: str = "tr", **metrics) -> dict:
    base = {"reliable": reliable, "f0": 150 + number % 3, "f0_range": 5.0, "rate": 5.0 + 0.1 * (number % 2), "pause_share": 0.1, "centroid": 900 + number, "lufs": -20.0 + 0.2 * (number % 3)}
    return {"id": number, "character": "pilot", "language": language, "emotion": emotion, "accepted": accepted, "similarity": similarity, "metrics": {**base, **metrics}}


class ContinuityTests(unittest.TestCase):
    def test_drift_is_judged_against_the_same_character_only(self) -> None:
        items = [line(n, accepted=True) for n in range(6)] + [line(6, f0=235), line(7, emotion="anger", f0=190, lufs=-14), line(8, similarity=0.4), line(9, lufs=-29), line(10, reliable=False), line(11, language="en")]
        result = continuity.analyse(items)
        self.assertTrue(all(result[n]["status"] == "consistent" for n in range(6)), result)
        self.assertEqual({finding["measure"] for finding in result[6]["findings"]} & {"f0"}, {"f0"})
        self.assertEqual(result[7]["status"], "consistent")  # duygulu satırda beklenen değişim regresyon sayılmaz
        self.assertEqual(result[8]["findings"][0]["measure"], "similarity")
        self.assertAlmostEqual(result[9]["gain_suggestion_db"], 9, delta=0.5)
        self.assertEqual((result[10]["status"], result[11]["status"]), ("uncertain", "uncertain"))
        self.assertEqual(result[6]["baseline"]["source"], "accepted")


def report(*findings: tuple[str, str, str, str], duration: float = 4.0, asr: bool = True) -> dict:
    return {"asr_checked": asr, "metrics": {"duration": duration}, "findings": [{"code": c, "severity": s, "confidence": f, "source": o, "message": c} for c, s, f, o in findings]}


class ScoringTests(unittest.TestCase):
    def test_reasons_and_careful_recommendation(self) -> None:
        bad = scoring.score(report(("missing_words", "major", "high", "asr")))
        good = scoring.score(report())
        self.assertEqual((bad["points"], good["points"]), (15.0, 0))
        self.assertEqual([layer["key"] for layer in bad["layers"] if layer["points"]], ["words"])
        short = scoring.score(report(("missing_words", "major", "high", "asr"), duration=0.9))
        self.assertEqual(short["points"], 7.5)
        takes = [{"id": 0, "score": bad}, {"id": 1, "score": good}]
        self.assertEqual(scoring.recommend(takes, 0)["take"], 1)
        self.assertIsNone(scoring.recommend(takes, 1)["take"])
        weak = scoring.score(report(asr=False))  # daha az kanıtla denetlenen aday önerilmez
        self.assertIsNone(scoring.recommend([{"id": 0, "score": bad}, {"id": 1, "score": weak}], 0)["take"])
        self.assertIsNone(scoring.score(None)["points"])


class HeatmapTests(unittest.TestCase):
    def test_states_are_separate_and_opening_the_map_measures_nothing(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp)
            with_manager = EngineManager(root / "logs")
            self.addCleanup(with_manager.close)
            service = StudioService(root / "projects", manager=with_manager)
            slug = service.create("Harita", "Birinci cümle burada duruyor.\n\nİkinci cümle de burada.\n\nÜçüncü cümle en sonda.", None, engine_id="mock")
            view = heatmap.board(service, slug)
            self.assertEqual(view["counts"]["missing"], view["total"])
            service.start(slug)
            service.wait(slug, 60)
            view = heatmap.board(service, slug)
            self.assertEqual((view["counts"]["mock"], view["continuity"]["measured"], view["ready"]), (view["total"], 0, view["total"]))
            first = view["lines"][0]
            with patch.object(lines, "refuse_test_audio"):  # onayın sese bağlılığı sınanıyor
                self.assertEqual(heatmap.accept(service, slug, [first["id"]]), 1)
            self.assertEqual(heatmap.measure(service, slug)["measured"], len({row["audio_path"] for row in view["lines"]}))
            self.assertEqual(heatmap.measure(service, slug)["measured"], 0)
            service.update_source(slug, first["id"], "Birinci cümle değişti artık.")
            changed = next(row for row in heatmap.board(service, slug)["lines"] if row["id"] == first["id"])
            self.assertEqual((changed["state"], changed["acceptance_outdated"]), ("stale", True))


if __name__ == "__main__":
    unittest.main()
