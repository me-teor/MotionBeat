#!/usr/bin/env python3
"""Create redistributable synthetic music and three difficulty demo charts."""
from __future__ import annotations

import argparse
import wave
from pathlib import Path

import numpy as np

import beatmap_tool as tool


def create_demo(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    wav = out_dir / 'click_120bpm.wav'
    sample_rate = 22050
    samples = np.zeros(48 * sample_rate, dtype=np.float64)
    click_length = int(0.025 * sample_rate)
    click = np.sin(2 * np.pi * 1000 * np.arange(click_length) / sample_rate)
    click *= np.exp(-np.arange(click_length) / (sample_rate * 0.004))
    gains = np.full(96, 0.5)
    gains[:16], gains[16:32] = 0.18, 0.42
    gains[32:48] = np.linspace(0.5, 0.82, 16)
    gains[48:64], gains[64:80], gains[80:] = 0.92, 0.43, 0.96
    for beat, gain in enumerate(gains):
        start = int(round((0.25 + beat * 0.5) * sample_rate))
        end = min(start + click_length, samples.size)
        samples[start:end] += gain * click[:end - start]
    with wave.open(str(wav), 'wb') as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes((samples * 32767).astype('<i2').tobytes())
    analysis = tool.analyze_audio(wav, manual_bpm=120, backend='numpy-wav')
    # Portable metadata must not expose a machine-specific absolute path.
    analysis.audio_path = wav.name
    result = {}
    for difficulty in ('easy', 'normal', 'hard'):
        chart, meta, _, _ = tool.generate_chart(analysis, difficulty=difficulty,
                                               seed=7, downbeat_phase=0)
        stem = f'click_120bpm.{difficulty}'
        tool._write_json(out_dir / f'{stem}.json', chart)
        result[difficulty] = chart
        if difficulty == 'normal':
            tool._write_json(out_dir / f'{stem}.meta.json', meta)
            tool._write_json(out_dir / f'{stem}.c5.json', tool.export_c5_targets(chart))
            tool._write_csv(out_dir / f'{stem}.csv', chart)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out-dir', type=Path, required=True,
                        help='生成目录；含 WAV、三档 JSON、normal meta/C5/CSV')
    args = parser.parse_args(argv)
    result = create_demo(args.out_dir)
    print(', '.join(f'{name}={len(chart)} notes' for name, chart in result.items()))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
