"""Compatibility and malformed-input regressions for the Part E generator."""
from __future__ import annotations

import contextlib
import io
import json
import random
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

import beatmap_tool as tool
from test_beatmap_tool import synthetic_analysis, write_click_wav


class ContractTests(unittest.TestCase):
    def test_default_profile_only_uses_c5_directions(self):
        chart, meta, _, events = tool.generate_chart(synthetic_analysis(), fills=True)
        self.assertTrue(set(note['action'] for note in chart) <= set(tool.DIRECTIONAL_ACTIONS))
        self.assertEqual(meta['tool']['chart_contract'], 'chart.v1')
        self.assertEqual(meta['config']['action_profile'], 'directional')
        self.assertTrue(any(event.original_action in tool.DIRECTIONAL_MAP for event in events))
        self.assertEqual(len(chart), len(meta['event_meta']))

    def test_extended_profile_requires_explicit_opt_in(self):
        chart, meta, _, _ = tool.generate_chart(synthetic_analysis(), action_profile='extended')
        self.assertTrue(any(note['action'].startswith('CIRCLE_') for note in chart))
        self.assertEqual(meta['tool']['chart_contract'], 'chart.extended.v1')
        self.assertTrue(tool.validate_chart(chart))
        self.assertFalse(tool.validate_chart(chart, 'extended'))

    def test_schema_enumerations_match_profiles(self):
        for profile, name in [('directional', 'chart.schema.json'),
                              ('extended', 'chart.extended.schema.json')]:
            data = json.loads((Path(tool.__file__).parent / name).read_text(encoding='utf8'))
            self.assertEqual(tuple(data['items']['properties']['action']['enum']),
                             tool.ACTION_PROFILES[profile])

    def test_invalid_json_shapes_never_crash_validation(self):
        for chart in [None, {}, 'notes', [], [None], [42], [[]], [{'time': 0}],
                      [{'time': 0, 'action': 'UP', 'extra': 1}]]:
            with self.subTest(chart=chart):
                self.assertTrue(tool.validate_chart(chart))

    def test_time_must_be_a_finite_json_number_not_a_coercible_value(self):
        for value in [True, False, '1.5', None, [], {}, float('nan'), float('inf'),
                      -1, 10 ** 400]:
            with self.subTest(value=repr(value)[:40]):
                self.assertTrue(tool.validate_chart([{'time': value, 'action': 'UP'}]))
        self.assertFalse(tool.validate_chart([{'time': 0, 'action': 'UP'}]))

    def test_actions_and_time_order_are_checked(self):
        for action in [None, [], {}, 'up', 'Unknown', 'CIRCLE_CW']:
            self.assertTrue(tool.validate_chart([{'time': 1, 'action': action}]))
        for second in [0.5, 1]:
            self.assertTrue(tool.validate_chart([{'time': 1, 'action': 'UP'},
                                                 {'time': second, 'action': 'DOWN'}]))

    def test_nonfinite_multidimensional_and_mismatched_analysis_is_rejected(self):
        for field, value in [('beat_times', np.array([0, 0])),
                             ('beat_times', np.array([1, 0])),
                             ('beat_times', np.array([-1, 0])),
                             ('beat_times', np.array([0, 1000])),
                             ('beat_times', np.array([0])),
                             ('beat_energy', np.zeros(2)),
                             ('beat_energy', np.full(96, np.nan)),
                             ('beat_rms', np.zeros((96, 1))),
                             ('duration', float('inf')), ('tempo', 0)]:
            analysis = synthetic_analysis()
            setattr(analysis, field, value)
            with self.subTest(field=field, shape=np.shape(value)):
                with self.assertRaises(ValueError):
                    tool.generate_chart(analysis)

    def test_partial_tail_is_not_merged_into_a_nine_to_eleven_beat_phrase(self):
        for count in range(2, 42):
            analysis = synthetic_analysis(count)
            chart, _, phrases, _ = tool.generate_chart(analysis, downbeat_phase=0)
            self.assertFalse(tool.validate_chart(chart))
            self.assertEqual(sum(p.end_beat - p.start_beat for p in phrases), count)
            self.assertTrue(all(0 < p.end_beat - p.start_beat <= 8 for p in phrases))

    def test_profiles_preserve_motion_constraints_across_seeds(self):
        analysis = synthetic_analysis(103)
        for profile in tool.ACTION_PROFILES:
            for difficulty in tool.DIFFICULTY_PRIORITY:
                for seed in range(12):
                    with self.subTest(profile=profile, difficulty=difficulty, seed=seed):
                        chart, meta, _, _ = tool.generate_chart(
                            analysis, difficulty=difficulty, seed=seed, fills=True,
                            action_profile=profile)
                        self.assertFalse(tool.validate_chart(chart, profile))
                        self.assertLessEqual(meta['stats']['max_lateral_run'], 4)
                        for left, right in zip(chart, chart[1:]):
                            self.assertGreaterEqual(right['time'] - left['time'],
                                                    tool.MIN_EVENT_GAP - 1e-9)
                        actions = [note['action'] for note in chart]
                        self.assertFalse(any(a == b == c for a, b, c in
                                             zip(actions, actions[1:], actions[2:])))

    def test_rounded_events_do_not_escape_song_duration(self):
        events = [tool.PlannedEvent(1.9998, 'UP', 0, 0, 'verse', 'test', 3, 'beat')]
        self.assertEqual(tool._finalize_events(events, random.Random(1), duration=2), [])


class AudioInputTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.wav = Path(self.temp.name) / 'click.wav'
        write_click_wav(self.wav)

    def test_explicit_numpy_backend_does_not_call_librosa(self):
        with patch.object(tool, '_analyze_with_librosa', side_effect=AssertionError):
            analysis = tool.analyze_audio(self.wav, backend='numpy-wav')
        self.assertEqual(analysis.backend, 'numpy-wav')
        self.assertAlmostEqual(analysis.tempo, 120, delta=2)

    def test_invalid_numeric_options_are_rejected_before_backend_runs(self):
        for kwargs in [{'manual_bpm': float('nan')}, {'manual_bpm': float('inf')},
                       {'manual_bpm': 0}, {'manual_bpm': 401},
                       {'offset': float('nan')}, {'sr_target': 0},
                       {'sr_target': 22050.5}, {'sr_target': True}, {'backend': 'bad'}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                tool.analyze_audio(self.wav, **kwargs)

    def test_backend_errors_are_not_silently_hidden(self):
        with patch.object(tool, '_analyze_with_librosa', side_effect=ValueError('decode failed')):
            with self.assertRaisesRegex(ValueError, 'decode failed'):
                tool.analyze_audio(self.wav)
        with patch.object(tool, '_analyze_with_librosa', side_effect=ImportError):
            with self.assertRaises(RuntimeError):
                tool.analyze_audio(self.wav, backend='librosa')

    def test_silent_or_missing_audio_is_rejected(self):
        import wave
        with wave.open(str(self.wav), 'wb') as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(22050)
            handle.writeframes(bytes(44100))
        with self.assertRaisesRegex(ValueError, '静音'):
            tool.analyze_audio(self.wav, backend='numpy-wav')
        with self.assertRaises(FileNotFoundError):
            tool.analyze_audio(self.wav.with_name('missing.wav'))


class CliSafetyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.audio = self.root / 'source.wav'
        self.audio.write_bytes(b'input must survive')
        self.out = io.StringIO()
        self.err = io.StringIO()

    def run_cli(self, *options):
        with patch.object(tool, 'analyze_audio', return_value=synthetic_analysis()), \
                contextlib.redirect_stdout(self.out), contextlib.redirect_stderr(self.err):
            return tool.main([str(self.audio), *map(str, options)])

    def test_print_outputs_parseable_json_without_writing_files(self):
        self.assertEqual(self.run_cli('--print', '--out', self.root / 'unused.json'), 0)
        self.assertFalse(tool.validate_chart(json.loads(self.out.getvalue())))
        self.assertEqual(list(self.root.iterdir()), [self.audio])
        self.assertIn('[分析]', self.err.getvalue())

    def test_outputs_must_not_overwrite_input_or_each_other(self):
        for options in [('--out', self.audio),
                        ('--out', self.root / 'chart.json', '--meta-out', self.root / 'chart.json'),
                        ('--out', self.root / 'chart.json', '--csv', self.root / 'chart.json'),
                        ('--out', self.root / 'chart.json', '--csv', self.audio)]:
            with self.subTest(options=options):
                self.assertEqual(self.run_cli(*options), 2)
                self.assertEqual(self.audio.read_bytes(), b'input must survive')
                self.assertFalse((self.root / 'chart.json').exists())

    def test_invalid_cli_numbers_exit_with_usage_error(self):
        for options in [('--bpm', 'nan'), ('--bpm', 'inf'), ('--offset', 'nan'),
                        ('--sr', '0'), ('--no-meta', '--meta-out', 'meta.json')]:
            with self.subTest(options=options), self.assertRaises(SystemExit) as caught:
                self.run_cli(*options)
            self.assertEqual(caught.exception.code, 2)

    def test_write_errors_return_nonzero_without_traceback(self):
        output = self.root / 'directory.json'
        output.mkdir()
        self.assertEqual(self.run_cli('--out', output, '--no-meta'), 2)
        self.assertIn('写出失败', self.err.getvalue())
        self.assertNotIn('Traceback', self.err.getvalue())


if __name__ == '__main__':
    unittest.main()
