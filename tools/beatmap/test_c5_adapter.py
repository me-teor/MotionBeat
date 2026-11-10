"""Tests for the explicit E -> C5 seconds-to-milliseconds adapter."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import beatmap_tool as tool
from test_beatmap_tool import synthetic_analysis


class C5AdapterTests(unittest.TestCase):
    def test_generated_chart_maps_to_c5_fields_and_labels(self):
        chart, _, _, _ = tool.generate_chart(synthetic_analysis())
        targets = tool.export_c5_targets(chart)
        self.assertEqual(len(targets), len(chart))
        for index, (note, target) in enumerate(zip(chart, targets)):
            self.assertEqual(set(target), {'note_id', 'target_time_ms', 'expected_action'})
            self.assertEqual(target['note_id'], index)
            self.assertEqual(target['expected_action'].upper(), note['action'])
            self.assertAlmostEqual(target['target_time_ms'] / 1000, note['time'], places=3)

    def test_conversion_keeps_song_origin_and_uses_half_up_rounding(self):
        chart = [{'time': 12.3445, 'action': 'UP'}, {'time': 12.3455, 'action': 'DOWN'}]
        targets = tool.export_c5_targets(chart)
        self.assertEqual([n['target_time_ms'] for n in targets], [12345, 12346])

    def test_extended_invalid_and_submillisecond_colliding_targets_are_rejected(self):
        for chart in [[{'time': 1, 'action': 'CIRCLE_CW'}],
                      [{'time': 1, 'action': 'Unknown'}],
                      [{'time': 0.0001, 'action': 'UP'}, {'time': 0.0002, 'action': 'DOWN'}],
                      [{'time': (2 ** 64) // 1000 + 1, 'action': 'UP'}]]:
            with self.subTest(chart=chart), self.assertRaises(ValueError):
                tool.export_c5_targets(chart)

    def test_cli_writes_c5_payload_without_changing_public_chart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chart_path, c5_path = root / 'chart.json', root / 'targets.json'
            with patch.object(tool, 'analyze_audio', return_value=synthetic_analysis()), \
                    contextlib.redirect_stderr(io.StringIO()):
                status = tool.main(['fake.wav', '--out', str(chart_path), '--c5-out', str(c5_path)])
            self.assertEqual(status, 0)
            chart = json.loads(chart_path.read_text(encoding='utf8'))
            self.assertFalse(tool.validate_chart(chart))
            self.assertEqual(json.loads(c5_path.read_text(encoding='utf8')), tool.export_c5_targets(chart))

    def test_cli_rejects_c5_collision_before_any_write(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'chart.json'
            with patch.object(tool, 'analyze_audio', return_value=synthetic_analysis()), \
                    contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(tool.main(['fake.wav', '--out', str(output),
                                            '--c5-out', str(output)]), 2)
            self.assertFalse(output.exists())

    def test_cli_rejects_extended_c5_combination(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            tool.main(['fake.wav', '--action-profile', 'extended', '--c5-out', 'target.json'])
        self.assertEqual(caught.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
