# -*- coding: utf-8 -*-
"""MotionBeat Beat Map v2 的无音频依赖单元测试。"""

from __future__ import annotations

import sys
import tempfile
import wave
from unittest.mock import patch
import unittest
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import beatmap_tool as tool


def synthetic_analysis(beat_count: int = 96) -> tool.AudioAnalysis:
    interval = 0.5
    times = np.arange(beat_count, dtype=np.float64) * interval
    energy = np.full(max(beat_count, 96), 0.5, dtype=np.float64)
    energy[:16] = 0.18
    energy[16:32] = 0.42
    energy[32:48] = np.linspace(0.50, 0.82, 16)
    energy[48:64] = 0.92
    energy[64:80] = 0.43
    energy[80:] = 0.96
    energy = energy[:beat_count]
    return tool.AudioAnalysis(
        audio_path="synthetic.wav",
        duration=float(beat_count * interval + 0.25),
        tempo=120.0,
        beat_times=times,
        beat_energy=energy,
        beat_strengths=energy.copy(),
        beat_rms=energy.copy(),
        backend="synthetic",
        method="unit-test",
        sample_rate=22050,
    )


class BeatMapCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.analysis = synthetic_analysis()

    def test_seed_is_deterministic(self) -> None:
        first, _, _, _ = tool.generate_chart(self.analysis, seed=123)
        second, _, _, _ = tool.generate_chart(self.analysis, seed=123)
        third, _, _, _ = tool.generate_chart(self.analysis, seed=124)
        self.assertEqual(first, second)
        self.assertNotEqual(first, third)

    def test_public_contract_is_unchanged(self) -> None:
        chart, _, _, _ = tool.generate_chart(self.analysis)
        self.assertTrue(chart)
        for note in chart:
            self.assertEqual(set(note), {"time", "action"})
            self.assertIsInstance(note["time"], float)
            self.assertIn(note["action"], tool.ACTIONS)

    def test_times_are_strictly_increasing_and_spaced(self) -> None:
        chart, _, _, _ = tool.generate_chart(self.analysis, seed=7, fills=True)
        times = [note["time"] for note in chart]
        self.assertEqual(times, sorted(times))
        self.assertEqual(len(times), len(set(times)))
        for previous, current in zip(times, times[1:]):
            self.assertGreaterEqual(current - previous, tool.MIN_EVENT_GAP - 1e-6)

    def test_motion_runs_are_bounded(self) -> None:
        chart, meta, _, _ = tool.generate_chart(self.analysis, difficulty="hard", seed=9, fills=True)
        lateral = 0
        same = 0
        previous = None
        for note in chart:
            action = note["action"]
            lateral = lateral + 1 if action in tool.LATERAL_ACTIONS else 0
            same = same + 1 if action == previous else 1
            self.assertLessEqual(lateral, tool.MAX_LATERAL_RUN)
            self.assertLessEqual(same, 2)
            previous = action
        self.assertLessEqual(meta["stats"]["max_lateral_run"], tool.MAX_LATERAL_RUN)

    def test_difficulty_changes_density(self) -> None:
        counts = []
        for difficulty in ("easy", "normal", "hard"):
            chart, _, _, _ = tool.generate_chart(self.analysis, difficulty=difficulty, seed=7)
            counts.append(len(chart))
        self.assertLess(counts[0], counts[1])
        self.assertLess(counts[1], counts[2])

    def test_phrases_follow_eight_beat_grouping(self) -> None:
        _, meta, phrases, _ = tool.generate_chart(self.analysis, downbeat_phase=0)
        self.assertEqual(len(phrases), 12)
        for phrase in phrases:
            self.assertLessEqual(phrase.end_beat - phrase.start_beat, tool.PHRASE_BEATS)
            self.assertGreaterEqual(phrase.end_beat - phrase.start_beat, 4)
        self.assertEqual(len(meta["phrases"]), len(phrases))

    def test_fills_only_exist_in_build_or_final(self) -> None:
        _, meta, _, events = tool.generate_chart(
            self.analysis, difficulty="normal", seed=7, fills=True, downbeat_phase=0
        )
        fill_events = [event for event in events if event.synthetic]
        self.assertTrue(fill_events)
        self.assertTrue(all(event.section in ("build", "final") for event in fill_events))
        self.assertEqual(meta["stats"]["fill_event_count"], len(fill_events))

    def test_meta_is_separate_and_aligns_with_chart(self) -> None:
        chart, meta, _, _ = tool.generate_chart(self.analysis, seed=7)
        self.assertEqual(meta["schema_version"], tool.SCHEMA_VERSION)
        self.assertEqual(meta["tool"]["chart_contract"], "chart.v1")
        self.assertEqual(len(meta["event_meta"]), len(chart))
        for note, detail in zip(chart, meta["event_meta"]):
            self.assertEqual(note["time"], detail["time"])
            self.assertEqual(note["action"], detail["action"])
        self.assertIn("sections", meta)
        self.assertIn("stats", meta)
        self.assertNotIn("meta", chart[0])

    def test_rest_and_section_contrast_exist(self) -> None:
        chart, meta, _, _ = tool.generate_chart(self.analysis, seed=7)
        self.assertTrue(chart)
        self.assertGreater(meta["stats"]["rest_beat_ratio"], 0.2)
        self.assertGreater(len(meta["stats"]["section_counts"]), 2)

    def test_validation_rejects_contract_violations(self) -> None:
        invalid = [
            {"time": 1.0, "action": "UP"},
            {"time": 1.0, "action": "SPIN"},
            {"time": 2.0, "action": "DOWN", "extra": True},
        ]
        errors = tool.validate_chart(invalid)
        self.assertGreaterEqual(len(errors), 2)


def write_click_wav(path: Path, bpm: float = 120.0, duration: float = 8.0,
                    sample_rate: int = 22050) -> None:
    """Generate redistributable test audio; no real song is committed."""
    samples = np.zeros(int(duration * sample_rate), dtype=np.float64)
    click_length = int(0.025 * sample_rate)
    click = np.sin(2 * np.pi * 1000 * np.arange(click_length) / sample_rate)
    click *= np.exp(-np.arange(click_length) / (sample_rate * 0.004))
    for time in np.arange(0.25, duration - 0.05, 60.0 / bpm):
        start = int(round(time * sample_rate))
        end = min(start + click_length, samples.size)
        samples[start:end] += 0.8 * click[:end - start]
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes((samples * 32767).astype("<i2").tobytes())


class AudioFallbackTests(unittest.TestCase):
    def test_generated_wav_can_run_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            wav = Path(directory) / "test_120bpm.wav"
            write_click_wav(wav)
            with patch.object(tool, "_analyze_with_librosa", side_effect=ImportError):
                analysis = tool.analyze_audio(wav, manual_bpm=120.0)
        self.assertEqual(analysis.backend, "numpy-wav")
        self.assertGreaterEqual(len(analysis.beat_times), 10)
        self.assertAlmostEqual(analysis.tempo, 120.0, delta=2.0)
        chart, meta, _, _ = tool.generate_chart(analysis, difficulty="normal")
        self.assertTrue(chart)
        self.assertFalse(tool.validate_chart(chart))
        self.assertEqual(meta["source"]["bpm"], 120.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)