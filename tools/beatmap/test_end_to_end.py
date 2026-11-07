"""Real CLI, synthetic demo and optional full-audio-backend acceptance tests."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

import beatmap_tool as tool
from make_demo import create_demo
from test_beatmap_tool import synthetic_analysis, write_click_wav

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
HAS_LIBROSA = importlib.util.find_spec('librosa') is not None
HAS_SCHEMA = importlib.util.find_spec('jsonschema') is not None


class CliEndToEndTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.wav = self.root / '节奏 song.wav'
        write_click_wav(self.wav)

    def run_cli(self, *options):
        environment = dict(os.environ, PYTHONUTF8='1')
        return subprocess.run([sys.executable, str(HERE / 'beatmap_tool.py'),
                               str(self.wav), '--backend', 'numpy-wav', *map(str, options)],
                              cwd=self.root, env=environment, capture_output=True,
                              text=True, encoding='utf8', timeout=60)

    def test_default_output_paths_and_meta_are_valid(self):
        result = self.run_cli('--csv', '--c5-out', 'targets.json')
        self.assertEqual(result.returncode, 0, result.stderr)
        chart = json.loads((self.root / 'charts/song.json').read_text(encoding='utf8'))
        meta = json.loads((self.root / 'charts/song.meta.json').read_text(encoding='utf8'))
        self.assertFalse(tool.validate_chart(chart))
        self.assertEqual(len(meta['event_meta']), len(chart))
        self.assertTrue((self.root / 'csv/song.csv').is_file())
        targets = json.loads((self.root / 'charts/targets.json').read_text(encoding='utf8'))
        self.assertEqual(targets, tool.export_c5_targets(chart))

    def test_no_meta_and_custom_output_do_not_create_default_files(self):
        result = self.run_cli('--out', 'stage1.json', '--no-meta')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / 'charts/stage1.json').exists())
        self.assertFalse((self.root / 'charts/stage1.meta.json').exists())
        self.assertFalse((self.root / 'charts/song.json').exists())

    def test_preview_is_json_only_and_seed_is_reproducible(self):
        first, second = self.run_cli('--print'), self.run_cli('--print')
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        self.assertFalse(tool.validate_chart(json.loads(first.stdout)))
        self.assertFalse((self.root / 'charts').exists())

    def test_nonfinite_parameters_fail_without_output(self):
        result = self.run_cli('--offset', 'nan')
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / 'charts').exists())
        self.assertNotIn('Traceback', result.stderr)


class SyntheticDemoTests(unittest.TestCase):
    def test_committed_demo_charts_are_reproducible(self):
        with tempfile.TemporaryDirectory() as directory:
            charts = create_demo(Path(directory))
            counts = [len(charts[name]) for name in ('easy', 'normal', 'hard')]
            self.assertLess(counts[0], counts[1])
            self.assertLess(counts[1], counts[2])
            for fixture in (REPO / 'assets/beatmaps/examples').glob('*.json'):
                actual = json.loads((Path(directory) / fixture.name).read_text(encoding='utf8'))
                expected = json.loads(fixture.read_text(encoding='utf8'))
                self.assertEqual(actual, expected, fixture.name)

    def test_pcm_widths_and_stereo_decode_without_optional_libraries(self):
        # Two identical channels; known extremes detect unsigned/24-bit sign errors.
        values = np.array([-0.5, 0.0, 0.5])
        with tempfile.TemporaryDirectory() as directory:
            for width in (1, 2, 3, 4):
                interleaved = np.repeat(values, 2)
                if width == 1:
                    frames = (interleaved * 128 + 128).astype('u1').tobytes()
                elif width == 3:
                    raw = (interleaved * 8388608).astype(np.int32)
                    packed = np.column_stack([raw & 255, (raw >> 8) & 255,
                                              (raw >> 16) & 255]).astype('u1')
                    frames = packed.tobytes()
                else:
                    frames = (interleaved * 2 ** (8 * width - 1)).astype(f'<i{width}').tobytes()
                path = Path(directory) / f'pcm{width}.wav'
                with wave.open(str(path), 'wb') as handle:
                    handle.setnchannels(2)
                    handle.setsampwidth(width)
                    handle.setframerate(22050)
                    handle.writeframes(frames)
                decoded, rate = tool._read_wav_mono(path)
                np.testing.assert_allclose(decoded, values)
                self.assertEqual(rate, 22050)


@unittest.skipUnless(HAS_SCHEMA, 'Install requirements-test.txt for JSON Schema acceptance')
class SchemaAcceptanceTests(unittest.TestCase):
    def test_both_profiles_and_c5_payload_pass_local_schema_validation(self):
        from jsonschema import Draft202012Validator
        for profile, name in [('directional', 'chart.schema.json'),
                              ('extended', 'chart.extended.schema.json')]:
            chart, _, _, _ = tool.generate_chart(synthetic_analysis(), action_profile=profile)
            schema = json.loads((HERE / name).read_text(encoding='utf8'))
            Draft202012Validator.check_schema(schema)
            Draft202012Validator(schema).validate(chart)
        chart, _, _, _ = tool.generate_chart(synthetic_analysis())
        schema = json.loads((HERE / 'c5.schema.json').read_text(encoding='utf8'))
        Draft202012Validator.check_schema(schema)
        Draft202012Validator(schema).validate(tool.export_c5_targets(chart))


@unittest.skipUnless(HAS_LIBROSA, 'Install requirements.txt for full audio acceptance')
class LibrosaAcceptanceTests(unittest.TestCase):
    def test_librosa_detects_known_bpm_without_manual_override(self):
        with tempfile.TemporaryDirectory() as directory:
            wav = Path(directory) / 'click.wav'
            write_click_wav(wav, duration=16)
            analysis = tool.analyze_audio(wav, backend='librosa')
        self.assertEqual(analysis.backend, 'librosa')
        self.assertAlmostEqual(analysis.tempo, 120, delta=4)
        chart, _, _, _ = tool.generate_chart(analysis)
        self.assertFalse(tool.validate_chart(chart))

    def test_flac_with_manual_bpm_generates_directional_chart(self):
        import soundfile as sf
        with tempfile.TemporaryDirectory() as directory:
            wav, flac = Path(directory) / 'click.wav', Path(directory) / 'click.flac'
            write_click_wav(wav, bpm=128, duration=16)
            samples, rate = sf.read(wav)
            sf.write(flac, samples, rate, format='FLAC')
            analysis = tool.analyze_audio(flac, backend='librosa', manual_bpm=128)
        self.assertEqual(analysis.backend, 'librosa')
        self.assertEqual(analysis.tempo, 128)
        chart, meta, _, _ = tool.generate_chart(analysis)
        self.assertFalse(tool.validate_chart(chart))
        self.assertEqual(meta['analysis']['backend'], 'librosa')


if __name__ == '__main__':
    unittest.main()
