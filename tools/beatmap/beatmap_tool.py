#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MotionBeat Beat Map Generator v2

设计目标：
  1. 对外仍输出 v1 数据形状 [{time, action}]；仓库游戏加载层仍待实现。
  2. 内部按 8 拍乐句编排动作，不再逐拍独立随机取动作。
  3. 用动作动机、留白、段落密度和后处理约束提升可玩性。
  4. 乐句、段落和动作来源单独写入 meta 文件，供后续 UI/反馈系统选读。

运行：
  python beatmap_tool.py 音乐.mp3
  python beatmap_tool.py 音乐.mp3 --difficulty easy
  python beatmap_tool.py 音乐.mp3 --difficulty hard --fills --csv

依赖：
  numpy, librosa
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from itertools import groupby
from pathlib import Path
from statistics import median
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union

import numpy as np


TOOL_VERSION = "2.1.0"
SCHEMA_VERSION = 1
PHRASE_BEATS = 8
BAR_BEATS = 4
MIN_EVENT_GAP = 0.14
MAX_LATERAL_RUN = 4

ACTIONS = (
    "UP",
    "DOWN",
    "LEFT",
    "RIGHT",
    "CIRCLE_CW",
    "CIRCLE_CCW",
)
DIRECTIONAL_ACTIONS = ACTIONS[:4]
ACTION_PROFILES = {"directional": DIRECTIONAL_ACTIONS, "extended": ACTIONS}
DIRECTIONAL_MAP = {"CIRCLE_CW": "UP", "CIRCLE_CCW": "DOWN"}

LATERAL_ACTIONS = frozenset(("LEFT", "RIGHT"))
BIG_ACTIONS = frozenset(("UP", "DOWN", "CIRCLE_CW", "CIRCLE_CCW"))
CALM_SECTIONS = frozenset(("intro", "verse", "breakdown", "outro"))

SECTION_LABELS_ZH = {
    "intro": "前奏",
    "verse": "主歌",
    "build": "推进",
    "chorus": "副歌",
    "breakdown": "间歇",
    "final": "终段",
    "outro": "尾声",
}

DIFFICULTY_PRIORITY = {
    "easy": {
        "intro": 3,
        "verse": 3,
        "build": 3,
        "chorus": 3,
        "breakdown": 3,
        "final": 3,
        "outro": 3,
    },
    "normal": {
        "intro": 3,
        "verse": 2,
        "build": 2,
        "chorus": 2,
        "breakdown": 3,
        "final": 3,
        "outro": 3,
    },
    "hard": {
        "intro": 2,
        "verse": 1,
        "build": 1,
        "chorus": 1,
        "breakdown": 2,
        "final": 1,
        "outro": 2,
    },
}


@dataclass(frozen=True)
class MotifStep:
    action: Optional[str]
    priority: int = 2


@dataclass(frozen=True)
class Motif:
    key: str
    steps: Tuple[MotifStep, ...]


def _m(key: str, *steps: Tuple[Optional[str], int]) -> Motif:
    if len(steps) != BAR_BEATS:
        raise ValueError(f"Motif {key} 必须包含 {BAR_BEATS} 个位置")
    return Motif(key=key, steps=tuple(MotifStep(action=a, priority=p) for a, p in steps))
# 4 拍动作动机。None 表示留白，priority 越高越核心。
# 重拍动作主要放在每个小节第 1、3 拍，避免“每拍都有动作”的机械感。
MOTIFS: Dict[str, Motif] = {
    # 前奏/尾声：每小节一个锚点，另一小节一个轻飘动作。
    "intro_down": _m("intro_down", ("DOWN", 3), (None, 0), (None, 0), (None, 0)),
    "intro_float": _m("intro_float", ("CIRCLE_CW", 2), (None, 0), (None, 0), (None, 0)),
    "outro_settle": _m("outro_settle", ("DOWN", 3), (None, 0), (None, 0), (None, 0)),

    # 主歌：两拍一个核心动作，保留明显空隙。
    "groove_sway": _m("groove_sway", ("LEFT", 3), (None, 0), ("RIGHT", 3), (None, 0)),
    "groove_sway_mirror": _m("groove_sway_mirror", ("RIGHT", 3), (None, 0), ("LEFT", 3), (None, 0)),
    "groove_pump": _m("groove_pump", ("DOWN", 3), (None, 0), ("UP", 2), (None, 0)),
    "groove_pump_mirror": _m("groove_pump_mirror", ("UP", 3), (None, 0), ("DOWN", 2), (None, 0)),
    "groove_call": _m("groove_call", ("UP", 3), (None, 0), (None, 0), ("RIGHT", 2)),
    "groove_call_mirror": _m("groove_call_mirror", ("DOWN", 3), (None, 0), (None, 0), ("LEFT", 2)),

    # 推进段：动作密度增加，但仍保留一个小节内的落点。
    "build_pump": _m("build_pump", ("DOWN", 2), ("UP", 2), ("DOWN", 3), ("CIRCLE_CW", 1)),
    "build_sway": _m("build_sway", ("LEFT", 2), ("RIGHT", 2), ("LEFT", 3), ("UP", 1)),
    "build_call": _m("build_call", ("UP", 2), (None, 0), ("LEFT", 3), ("RIGHT", 2)),
    "build_loop": _m("build_loop", ("LEFT", 2), ("RIGHT", 3), ("LEFT", 2), ("UP", 1)),
    "fill_dense": _m("fill_dense", ("UP", 2), ("DOWN", 2), ("CIRCLE_CW", 2), ("CIRCLE_CCW", 2)),

    # 副歌：两组 signature motif，镜像版本用于第二次及后续副歌。
    "chorus_sig_a1": _m("chorus_sig_a1", ("DOWN", 3), (None, 0), ("CIRCLE_CW", 3), ("LEFT", 2)),
    "chorus_sig_b1": _m("chorus_sig_b1", ("UP", 3), (None, 0), ("CIRCLE_CCW", 3), ("RIGHT", 2)),
    "chorus_sig_a2": _m("chorus_sig_a2", ("LEFT", 3), (None, 0), ("UP", 3), ("CIRCLE_CW", 2)),
    "chorus_sig_b2": _m("chorus_sig_b2", ("RIGHT", 3), (None, 0), ("DOWN", 3), ("CIRCLE_CCW", 2)),
    "chorus_mirror_a1": _m("chorus_mirror_a1", ("DOWN", 3), (None, 0), ("CIRCLE_CCW", 3), ("RIGHT", 2)),
    "chorus_mirror_b1": _m("chorus_mirror_b1", ("UP", 3), (None, 0), ("CIRCLE_CW", 3), ("LEFT", 2)),
    "chorus_mirror_a2": _m("chorus_mirror_a2", ("RIGHT", 3), (None, 0), ("UP", 3), ("CIRCLE_CCW", 2)),
    "chorus_mirror_b2": _m("chorus_mirror_b2", ("LEFT", 3), (None, 0), ("DOWN", 3), ("CIRCLE_CW", 2)),

    # 间歇：明显降低密度，生成“喘一口气”的反差。
    "break_sparse": _m("break_sparse", ("CIRCLE_CW", 2), (None, 0), (None, 0), ("DOWN", 3)),
    "break_float": _m("break_float", (None, 0), (None, 0), ("CIRCLE_CCW", 2), (None, 0)),

    # 终段收束。
    "finish_dense": _m("finish_dense", ("UP", 3), ("DOWN", 3), ("CIRCLE_CW", 3), ("CIRCLE_CCW", 3)),
}

SIGNATURE_PAIRS = (
    ("chorus_sig_a1", "chorus_sig_b1"),
    ("chorus_sig_a2", "chorus_sig_b2"),
)

MIRROR_MAP = {
    "chorus_sig_a1": "chorus_mirror_a1",
    "chorus_sig_b1": "chorus_mirror_b1",
    "chorus_sig_a2": "chorus_mirror_a2",
    "chorus_sig_b2": "chorus_mirror_b2",
}


@dataclass
class AudioAnalysis:
    audio_path: str
    duration: float
    tempo: float
    beat_times: np.ndarray
    beat_energy: np.ndarray
    beat_strengths: np.ndarray
    beat_rms: np.ndarray
    backend: str = "unknown"
    method: str = ""
    sample_rate: int = 0


@dataclass
class PhrasePlan:
    index: int
    start_beat: int
    end_beat: int
    start_time: float
    end_time: float
    section: str
    energy: float
    motifs: Tuple[str, str]
    phrase_id: str = ""
    action_count: int = 0
    density: float = 0.0
    energy_percentile: float = 0.5


@dataclass
class PlannedEvent:
    time: float
    action: str
    beat_index: int
    phrase_index: int
    section: str
    motif: str
    priority: int
    accent: str
    synthetic: bool = False
    original_action: Optional[str] = None
# ---------------------------------------------------------------------------
# 数值处理与音频分析
# ---------------------------------------------------------------------------


def _float_series(values: Sequence[float]) -> np.ndarray:
    """转为一维 float64 数组，非有限值用中位数替换。"""
    arr = np.asarray(values, dtype=np.float64).reshape(-1)
    if arr.size == 0:
        return arr
    finite = arr[np.isfinite(arr)]
    fill = float(np.median(finite)) if finite.size else 0.0
    return np.nan_to_num(arr, nan=fill, posinf=fill, neginf=fill)


def robust_normalize(values: Sequence[float]) -> np.ndarray:
    """用 10/90 分位数做稳健归一化，避免单个爆音拉低整首歌。"""
    arr = _float_series(values)
    if arr.size == 0:
        return arr
    lo, hi = np.percentile(arr, [10, 90])
    if hi - lo < 1e-9:
        low, high = float(arr.min()), float(arr.max())
        if high - low < 1e-9:
            return np.full(arr.shape, 0.5, dtype=np.float64)
        return np.clip((arr - low) / (high - low), 0.0, 1.0)
    return np.clip((arr - lo) / (hi - lo), 0.0, 1.0)


def smooth_series(values: Sequence[float], radius: int = 1) -> np.ndarray:
    """边缘复制的滑动平均，用于减少单拍误检造成的锯齿。"""
    arr = _float_series(values)
    if arr.size == 0 or radius <= 0:
        return arr.copy()
    radius = min(radius, max(0, arr.size - 1))
    if radius == 0:
        return arr.copy()
    padded = np.pad(arr, (radius, radius), mode="edge")
    kernel = np.ones(2 * radius + 1, dtype=np.float64) / (2 * radius + 1)
    return np.convolve(padded, kernel, mode="valid")


def local_normalize(values: Sequence[float], radius: int = 2) -> np.ndarray:
    """在邻近乐句内归一化，保留歌曲内部的强弱变化。"""
    arr = _float_series(values)
    if arr.size == 0:
        return arr
    out = np.empty_like(arr)
    for index in range(arr.size):
        lo = max(0, index - radius)
        hi = min(arr.size, index + radius + 1)
        window = robust_normalize(arr[lo:hi])
        out[index] = window[index - lo]
    return np.clip(out, 0.0, 1.0)


def estimate_bar_phase(beat_strengths: Sequence[float], explicit: Optional[int] = None) -> int:
    """估计第 1 拍落在 0..3 的哪个相位；也可由命令行显式指定。"""
    if explicit is not None:
        if explicit not in (0, 1, 2, 3):
            raise ValueError("downbeat phase 必须在 0..3 之间")
        return int(explicit)
    strengths = _float_series(beat_strengths)
    if strengths.size < BAR_BEATS:
        return 0
    scores: List[float] = []
    for phase in range(BAR_BEATS):
        picked = strengths[phase::BAR_BEATS]
        others = np.delete(strengths, np.arange(phase, strengths.size, BAR_BEATS))
        if picked.size == 0 or others.size == 0:
            scores.append(float("-inf"))
            continue
        spread = float(np.std(others)) + 1e-6
        scores.append((float(np.median(picked)) - float(np.median(others))) / spread)
    return int(np.argmax(scores))


def _read_wav_mono(path: Path) -> Tuple[np.ndarray, int]:
    """不依赖 librosa 读取未压缩 PCM WAV，作为离线保底路径。"""
    import wave

    with wave.open(str(path), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if width == 1:
        data = (np.frombuffer(frames, dtype=np.uint8).astype(np.float64) - 128.0) / 128.0
    elif width == 2:
        data = np.frombuffer(frames, dtype="<i2").astype(np.float64) / 32768.0
    elif width == 3:
        raw = np.frombuffer(frames, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
        values = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
        values = (values ^ 0x800000) - 0x800000
        data = values.astype(np.float64) / 8388608.0
    elif width == 4:
        data = np.frombuffer(frames, dtype="<i4").astype(np.float64) / 2147483648.0
    else:
        raise ValueError(f"暂不支持 {width * 8} bit PCM WAV")
    if channels > 1:
        data = data.reshape(-1, channels).mean(axis=1)
    if data.size == 0:
        raise ValueError("WAV 中没有采样数据")
    return data.astype(np.float64), int(rate)


def _resample_linear(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    if source_rate == target_rate or samples.size == 0:
        return samples
    target_size = max(1, int(round(samples.size * target_rate / source_rate)))
    old_positions = np.arange(samples.size, dtype=np.float64)
    new_positions = np.linspace(0.0, max(0.0, samples.size - 1.0), target_size)
    return np.interp(new_positions, old_positions, samples)


def _onset_envelope_numpy(
    samples: np.ndarray,
    sample_rate: int,
    hop_length: int = 512,
    n_fft: int = 2048,
) -> Tuple[np.ndarray, np.ndarray]:
    """用短时频谱通量计算 onset 强度，WAV 保底分析使用。"""
    if samples.size < n_fft:
        samples = np.pad(samples, (0, n_fft - samples.size))
    frame_count = 1 + (samples.size - n_fft) // hop_length
    view = np.lib.stride_tricks.sliding_window_view(samples, n_fft)[::hop_length]
    frames = view[:frame_count]
    window = np.hanning(n_fft).astype(np.float64)
    flux = np.zeros(frame_count, dtype=np.float64)
    previous: Optional[np.ndarray] = None
    block_size = 256
    for start in range(0, frame_count, block_size):
        end = min(frame_count, start + block_size)
        block = frames[start:end] * window
        spectrum = np.abs(np.fft.rfft(block, axis=1))
        if previous is None:
            flux[start] = float(spectrum[0].sum())
            if end - start > 1:
                diff = np.diff(spectrum, axis=0)
                flux[start + 1:end] = np.maximum(diff, 0.0).sum(axis=1)
        else:
            diff = spectrum - previous
            flux[start:end] = np.maximum(diff, 0.0).sum(axis=1)
        previous = spectrum[-1]
    if flux.size > 31:
        baseline = np.convolve(flux, np.ones(31) / 31.0, mode="same")
        flux = np.maximum(flux - baseline, 0.0)
    std = float(np.std(flux))
    if std > 1e-12:
        flux = (flux - float(np.mean(flux))) / std
    times = (np.arange(frame_count, dtype=np.float64) * hop_length + n_fft / 2.0) / sample_rate
    return flux, times
def _estimate_beat_grid(
    onset_env: Sequence[float],
    onset_times: Sequence[float],
    manual_bpm: Optional[float] = None,
) -> Tuple[np.ndarray, float, str]:
    """从 onset 包络估计均匀节拍网格；返回时间点、BPM 和估计方式。"""
    env = _float_series(onset_env)
    times = _float_series(onset_times)
    if env.size < 4 or times.size != env.size:
        raise ValueError("onset 数据不足，无法估计节拍")
    dt_values = np.diff(times)
    dt_values = dt_values[dt_values > 1e-9]
    if dt_values.size == 0:
        raise ValueError("onset 时间轴无效")
    dt = float(np.median(dt_values))

    if manual_bpm is not None:
        bpm = float(manual_bpm)
        if not math.isfinite(bpm) or bpm <= 0:
            raise ValueError("BPM 必须为正数")
        period = 60.0 / bpm
        method = "manual-bpm"
    else:
        min_lag = max(1, int(math.floor(0.30 / dt)))
        max_lag = max(min_lag + 1, int(math.ceil(0.90 / dt)))
        max_lag = min(max_lag, env.size - 2)
        centered = env - float(np.mean(env))
        scores: List[float] = []
        lags: List[int] = []
        for lag in range(min_lag, max_lag + 1):
            left = centered[:-lag]
            right = centered[lag:]
            denom = float(np.dot(left, left) * np.dot(right, right))
            score = float(np.dot(left, right) / math.sqrt(denom)) if denom > 1e-12 else 0.0
            scores.append(score)
            lags.append(lag)
        if not scores:
            period, bpm = 0.5, 120.0
        else:
            best = int(np.argmax(scores))
            lag = float(lags[best])
            if 0 < best < len(scores) - 1:
                left_score, center_score, right_score = scores[best - 1], scores[best], scores[best + 1]
                curvature = left_score - 2.0 * center_score + right_score
                if abs(curvature) > 1e-9:
                    lag += 0.5 * (left_score - right_score) / curvature
            period = max(0.20, lag * dt)
            bpm = 60.0 / period
        method = "autocorrelation"

    # 在候选相位中找 onset 响应最强的一条等间隔网格。
    best_offset, best_score = 0.0, float("-inf")
    resolution = 96
    sample_limit = max(period, times[-1] + period)
    for offset in np.linspace(0.0, period, resolution, endpoint=False):
        grid = np.arange(offset, sample_limit, period)
        if grid.size == 0:
            continue
        sampled = np.interp(grid, times, env, left=0.0, right=0.0)
        score = 0.75 * float(np.mean(sampled)) + 0.25 * float(np.percentile(sampled, 90))
        if score > best_score:
            best_score, best_offset = score, float(offset)
    # 半速歧义：自相关容易锁在两倍周期上（135 BPM 的曲子会报成 67.6）。
    # 检测值低于 80 时，用同样的相位搜索比较半周期网格，明显更贴合 onset 就翻倍。
    if manual_bpm is None and bpm < 80.0:
        half = period / 2.0
        half_offset, half_score = 0.0, float("-inf")
        for offset in np.linspace(0.0, half, resolution, endpoint=False):
            grid = np.arange(offset, sample_limit, half)
            if grid.size == 0:
                continue
            sampled = np.interp(grid, times, env, left=0.0, right=0.0)
            score = 0.75 * float(np.mean(sampled)) + 0.25 * float(np.percentile(sampled, 90))
            if score > half_score:
                half_score, half_offset = score, float(offset)
        # 半速修正按固定规则执行：低于 80 BPM 一律翻倍。
        # 真机四首曲子的实测里，67.6 / 72.0 都是实际的 135 / 144 的半速值；
        # 用“网格得分更高”作判据反而不会触发，因为隔拍网格同样踩在重拍上。
        period, best_offset, best_score = half, half_offset, half_score
        bpm *= 2.0
        method = method + "+octave-up"

    beat_times = np.arange(best_offset, times[-1] + 1e-9, period)
    beat_times = beat_times[(beat_times >= 0.0) & (beat_times <= times[-1] + period)]
    if beat_times.size < 2:
        raise ValueError("未检测到足够的节拍")
    return beat_times, float(bpm), method


def _sample_series(series: Sequence[float], series_times: Sequence[float], sample_times: Sequence[float]) -> np.ndarray:
    values = _float_series(series)
    source_times = _float_series(series_times)
    query = _float_series(sample_times)
    if values.size == 0 or source_times.size != values.size:
        return np.zeros(query.size, dtype=np.float64)
    if values.size == 1:
        return np.full(query.size, float(values[0]), dtype=np.float64)
    return np.interp(query, source_times, values, left=float(values[0]), right=float(values[-1]))


def _rms_at_times(samples: np.ndarray, sample_rate: int, beat_times: Sequence[float]) -> np.ndarray:
    result = np.zeros(len(beat_times), dtype=np.float64)
    half_window = max(1, int(0.06 * sample_rate))
    for index, value in enumerate(beat_times):
        center = int(round(float(value) * sample_rate))
        lo = max(0, center - half_window)
        hi = min(samples.size, center + half_window)
        if hi > lo:
            result[index] = float(np.sqrt(np.mean(np.square(samples[lo:hi]))))
    return result


def _make_analysis(
    audio_path: Path,
    duration: float,
    tempo: float,
    beat_times: np.ndarray,
    onset_strengths: np.ndarray,
    beat_rms: np.ndarray,
    sample_rate: int,
    backend: str,
    method: str,
    offset: float,
) -> AudioAnalysis:
    if beat_times.size < 2:
        raise ValueError("检测到的节拍太少，无法生成谱面")
    beat_times = np.asarray(beat_times, dtype=np.float64) + float(offset)
    valid = (beat_times >= 0.0) & (beat_times < duration + 1e-6)
    beat_times = beat_times[valid]
    onset_strengths = np.asarray(onset_strengths, dtype=np.float64)[valid]
    beat_rms = np.asarray(beat_rms, dtype=np.float64)[valid]
    if beat_times.size < 2:
        raise ValueError("时间偏移后节拍不足，请检查 --offset")
    strengths = smooth_series(onset_strengths, radius=1)
    if float(np.max(np.abs(strengths))) < 1e-9:
        strengths = smooth_series(beat_rms, radius=1)
    energy = robust_normalize(strengths)
    return AudioAnalysis(
        audio_path=str(audio_path),
        duration=float(duration),
        tempo=float(tempo),
        beat_times=beat_times,
        beat_energy=energy,
        beat_strengths=np.asarray(onset_strengths, dtype=np.float64),
        beat_rms=np.asarray(beat_rms, dtype=np.float64),
        backend=backend,
        method=method,
        sample_rate=int(sample_rate),
    )


def _analyze_wav_fallback(
    path: Path,
    sr_target: int,
    manual_bpm: Optional[float],
    offset: float,
) -> AudioAnalysis:
    samples, source_rate = _read_wav_mono(path)
    samples = _resample_linear(samples, source_rate, sr_target)
    duration = samples.size / float(sr_target)
    if float(np.max(np.abs(samples))) < 1e-8:
        raise ValueError("音频为静音，无法估计有效节拍")
    if duration < 1.0:
        raise ValueError(f"音频太短（{duration:.2f}s），无法分析")
    onset_env, onset_times = _onset_envelope_numpy(samples, sr_target)
    beat_times, tempo, method = _estimate_beat_grid(onset_env, onset_times, manual_bpm)
    strengths = _sample_series(onset_env, onset_times, beat_times)
    rms = _rms_at_times(samples, sr_target, beat_times)
    return _make_analysis(
        path, duration, tempo, beat_times, strengths, rms, sr_target,
        backend="numpy-wav", method=method + "/wav-fallback", offset=offset,
    )


def _analyze_with_librosa(
    path: Path,
    sr_target: int,
    manual_bpm: Optional[float],
    offset: float,
) -> AudioAnalysis:
    import librosa

    samples, sample_rate = librosa.load(str(path), sr=sr_target, mono=True)
    duration = float(librosa.get_duration(y=samples, sr=sample_rate))
    if float(np.max(np.abs(samples))) < 1e-8:
        raise ValueError("音频为静音，无法估计有效节拍")
    if duration < 1.0:
        raise ValueError(f"音频太短（{duration:.2f}s），无法分析")
    onset_env = librosa.onset.onset_strength(y=samples, sr=sample_rate)
    onset_times = librosa.times_like(onset_env, sr=sample_rate)
    if manual_bpm is not None:
        beat_times, tempo, method = _estimate_beat_grid(onset_env, onset_times, manual_bpm)
    else:
        detected, beat_frames = librosa.beat.beat_track(
            y=samples, sr=sample_rate, onset_envelope=onset_env
        )
        beat_times = librosa.frames_to_time(beat_frames, sr=sample_rate)
        detected_array = np.asarray(detected).reshape(-1)
        tempo = float(detected_array[0]) if detected_array.size else 0.0
        method = "librosa.beat_track"
        if beat_times.size < 4:
            beat_times, tempo, method = _estimate_beat_grid(onset_env, onset_times, None)
            method += "/autocorrelation-fallback"
    strengths = _sample_series(onset_env, onset_times, beat_times)
    rms_curve = librosa.feature.rms(y=samples)[0]
    rms_times = librosa.times_like(rms_curve, sr=sample_rate)
    rms = _sample_series(rms_curve, rms_times, beat_times)
    return _make_analysis(
        path, duration, tempo, beat_times, strengths, rms, sample_rate,
        backend="librosa", method=method, offset=offset,
    )


def analyze_audio(
    audio_path: Union[str, Path],
    sr_target: int = 22050,
    manual_bpm: Optional[float] = None,
    offset: float = 0.0,
    backend: str = "auto",
) -> AudioAnalysis:
    """Analyze audio; explicit backend selection makes acceptance tests reproducible."""
    path = Path(audio_path).expanduser()
    if not path.is_file():
        raise FileNotFoundError(f"找不到音频文件: {path}")
    if not isinstance(sr_target, int) or isinstance(sr_target, bool) or not 8000 <= sr_target <= 96000:
        raise ValueError("--sr 必须是 8000..96000 的整数")
    if manual_bpm is not None and (not math.isfinite(manual_bpm) or not 20 <= manual_bpm <= 400):
        raise ValueError("--bpm 必须是 20..400 的有限数值")
    if not math.isfinite(offset):
        raise ValueError("--offset 必须是有限数值")
    if backend not in ("auto", "numpy-wav", "librosa"):
        raise ValueError("backend 必须是 auto / numpy-wav / librosa")
    if backend == "numpy-wav":
        if path.suffix.lower() != ".wav":
            raise ValueError("numpy-wav 后端只支持 PCM WAV")
        return _analyze_wav_fallback(path, sr_target, manual_bpm, offset)
    try:
        return _analyze_with_librosa(path, sr_target, manual_bpm, offset)
    except ImportError as exc:
        if backend == "auto" and path.suffix.lower() == ".wav":
            return _analyze_wav_fallback(path, sr_target, manual_bpm, offset)
        raise RuntimeError(
            "当前环境未安装完整 librosa 依赖；请安装 tools/beatmap/requirements.txt，"
            "或对 PCM WAV 使用 --backend numpy-wav。"
        ) from exc


# ---------------------------------------------------------------------------
# 乐句、段落与动作动机编排
# ---------------------------------------------------------------------------


def _build_phrases(analysis: AudioAnalysis, bar_phase: int) -> List[PhrasePlan]:
    beat_times = _float_series(analysis.beat_times)
    beat_energy = _float_series(analysis.beat_energy)
    if beat_times.size != beat_energy.size:
        raise ValueError("beat_times 与 beat_energy 长度不一致")
    if beat_times.size == 0:
        raise ValueError("没有可用节拍")
    if not 0 <= bar_phase < min(BAR_BEATS, beat_times.size):
        bar_phase = 0
    start_index = bar_phase
    if beat_times.size - start_index < 4:
        start_index = 0
    chunks: List[Tuple[int, int]] = []
    cursor = start_index
    while cursor < beat_times.size:
        end = min(cursor + PHRASE_BEATS, beat_times.size)
        chunks.append((cursor, end))
        cursor = end
    if not chunks:
        chunks.append((0, beat_times.size))
    diffs = np.diff(beat_times)
    beat_interval = float(np.median(diffs)) if diffs.size else 0.5
    raw_energies: List[float] = []
    for start, end in chunks:
        raw_energies.append(float(np.median(beat_energy[start:end])))
    local_energies = local_normalize(raw_energies, radius=2)
    plans: List[PhrasePlan] = []
    for index, ((start, end), energy) in enumerate(zip(chunks, local_energies)):
        start_time = float(beat_times[start])
        end_time = float(beat_times[end]) if end < beat_times.size else min(
            float(analysis.duration), float(beat_times[-1] + beat_interval)
        )
        plans.append(PhrasePlan(
            index=index,
            start_beat=start,
            end_beat=end,
            start_time=start_time,
            end_time=end_time,
            section="verse",
            energy=float(energy),
            motifs=("groove_sway", "groove_pump"),
            phrase_id=f"P{index + 1:02d}",
        ))
    return plans


def _classify_sections(phrases: List[PhrasePlan]) -> None:
    """按位置、局部能量和前后关系划分段落，避免全曲一个密度。"""
    count = len(phrases)
    if count == 0:
        return
    labels = ["verse"] * count
    labels[0] = "intro"
    labels[-1] = "outro"
    if count >= 5:
        labels[-2] = "final"

    candidate_indices = list(range(1, max(1, count - 2 if count >= 5 else count - 1)))
    chorus_indices: List[int] = []
    if candidate_indices:
        energies = np.array([phrases[i].energy for i in candidate_indices], dtype=np.float64)
        if float(np.max(energies) - np.min(energies)) >= 0.08:
            threshold = max(0.55, float(np.percentile(energies, 63)))
            chorus_indices = [i for i in candidate_indices if phrases[i].energy >= threshold]
        if not chorus_indices and count >= 6:
            best = candidate_indices[int(np.argmax(energies))]
            chorus_indices = [best]
    for index in chorus_indices:
        if labels[index] not in ("intro", "final", "outro"):
            labels[index] = "chorus"
            previous = index - 1
            if previous >= 1 and labels[previous] == "verse":
                labels[previous] = "build"
    if count >= 7:
        for index in candidate_indices:
            if labels[index] == "verse" and phrases[index].energy <= 0.28:
                labels[index] = "breakdown"
    all_energies = np.array([p.energy for p in phrases], dtype=np.float64)
    order = np.argsort(all_energies)
    ranks = np.empty_like(order)
    ranks[order] = np.arange(len(phrases))
    for index, phrase in enumerate(phrases):
        phrase.energy_percentile = float(ranks[index]) / max(1, len(phrases) - 1)
    for phrase, label in zip(phrases, labels):
        phrase.section = label


SECTION_PAIRS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "intro": (("intro_down", "intro_float"),),
    "verse": (
        ("groove_sway", "groove_pump"),
        ("groove_call", "groove_sway"),
        ("groove_pump_mirror", "groove_call_mirror"),
    ),
    "build": (
        ("build_pump", "build_sway"),
        ("build_call", "build_loop"),
        ("build_sway", "build_pump"),
    ),
    "chorus": SIGNATURE_PAIRS,
    "breakdown": (("break_sparse", "break_float"),),
    "final": (("finish_dense", "build_pump"), ("build_pump", "finish_dense")),
    "outro": (("outro_settle", "intro_float"),),
}

MOTIF_MIRROR_NAMES = {
    "groove_sway": "groove_sway_mirror",
    "groove_sway_mirror": "groove_sway",
    "groove_pump": "groove_pump_mirror",
    "groove_pump_mirror": "groove_pump",
    "groove_call": "groove_call_mirror",
    "groove_call_mirror": "groove_call",
    "chorus_sig_a1": "chorus_mirror_a1",
    "chorus_sig_b1": "chorus_mirror_b1",
    "chorus_sig_a2": "chorus_mirror_a2",
    "chorus_sig_b2": "chorus_mirror_b2",
    "chorus_mirror_a1": "chorus_sig_a1",
    "chorus_mirror_b1": "chorus_sig_b1",
    "chorus_mirror_a2": "chorus_sig_a2",
    "chorus_mirror_b2": "chorus_sig_b2",
}


def _mirror_pair(pair: Tuple[str, str]) -> Tuple[str, str]:
    return (
        MOTIF_MIRROR_NAMES.get(pair[0], pair[0]),
        MOTIF_MIRROR_NAMES.get(pair[1], pair[1]),
    )


def _choose_motif_pair(
    phrase: PhrasePlan,
    difficulty: str,
    rng: random.Random,
    state: Dict[str, object],
) -> Tuple[str, str]:
    """按段落选择动作动机，并用重复/镜像形成记忆点。"""
    section = phrase.section
    pool = SECTION_PAIRS[section]
    if section == "chorus":
        if state.get("chorus_pair") is None:
            state["chorus_pair"] = SIGNATURE_PAIRS[rng.randrange(len(SIGNATURE_PAIRS))]
        chorus_visit = int(state.get("chorus_visit", 0))
        state["chorus_visit"] = chorus_visit + 1
        pair = tuple(state["chorus_pair"])  # type: ignore[arg-type]
        return _mirror_pair(pair) if chorus_visit % 2 == 1 else pair

    state_key = f"{section}_pair"
    if state.get(state_key) is None:
        state[state_key] = pool[rng.randrange(len(pool))]
    pair = tuple(state[state_key])  # type: ignore[arg-type]
    if section in ("verse", "build", "breakdown"):
        cycle = phrase.index % 4
        if cycle in (2, 3):
            mirrored = _mirror_pair(pair)
            if cycle == 3:
                return (mirrored[1], mirrored[0])
            return mirrored
    return pair


def _accent_for_beat(beat_index: int, bar_phase: int) -> str:
    position = (beat_index - bar_phase) % BAR_BEATS
    if position == 0:
        return "downbeat"
    if position == 2:
        return "backbeat"
    return "beat"


def _priority_threshold(difficulty: str, phrase: PhrasePlan) -> int:
    threshold = DIFFICULTY_PRIORITY[difficulty][phrase.section]
    # 按“本曲内相对能量”调节密度，而不是固定阈值：
    # 安静段（后 30%）少放音符，激烈段（前 30%）多放，中间不变。
    if phrase.energy_percentile <= 0.30:
        threshold += 1
    elif phrase.energy_percentile >= 0.70:
        threshold -= 1
    return max(1, min(3, threshold))
# ---------------------------------------------------------------------------
# 事件生成、约束修复与输出契约
# ---------------------------------------------------------------------------


def _render_phrase(
    analysis: AudioAnalysis,
    phrase: PhrasePlan,
    difficulty: str,
    fills: bool,
    rng: random.Random,
    bar_phase: int,
) -> List[PlannedEvent]:
    threshold = _priority_threshold(difficulty, phrase)
    events: List[PlannedEvent] = []
    strengths_all = analysis.beat_rms
    if strengths_all is not None and len(strengths_all) > 0:
        weak_cut = float(np.percentile(strengths_all, 30))
        strong_cut = float(np.percentile(strengths_all, 60))
    else:
        weak_cut, strong_cut = 0.0, 0.0
    for bar_index, motif_key in enumerate(phrase.motifs):
        motif = MOTIFS[motif_key]
        bar_start = phrase.start_beat + bar_index * BAR_BEATS
        available = [
            (position, step)
            for position, step in enumerate(motif.steps)
            if bar_start + position < phrase.end_beat
        ]
        if not available:
            continue
        selected = [
            (position, step)
            for position, step in available
            if step.action is not None and step.priority >= threshold
        ]
        if not selected:
            playable = [step for _, step in available if step.action is not None]
            if not playable:
                continue
            best_priority = max(step.priority for step in playable)
            selected = [
                (position, step)
                for position, step in available
                if step.action is not None and step.priority == best_priority
            ][:1]
        for position, step in selected:
            if step.action is None:
                continue
            beat_index = bar_start + position
            # 逐拍用 onset 强度决定放不放：强拍必放，弱拍大概率跳过。
            # 这样安静段自然稀疏、副歌自然密集，而不是只看段落标签。
            strengths = analysis.beat_rms
            if strengths is not None and beat_index < len(strengths):
                strength = float(strengths[beat_index])
                if strength < weak_cut:
                    if rng.random() > 0.45:
                        continue
                elif strength < strong_cut:
                    if rng.random() > 0.85:
                        continue
            events.append(PlannedEvent(
                time=float(analysis.beat_times[beat_index]),
                action=step.action,
                beat_index=beat_index,
                phrase_index=phrase.index,
                section=phrase.section,
                motif=motif_key,
                priority=step.priority,
                accent=_accent_for_beat(beat_index, bar_phase),
            ))

    if fills and phrase.section in ("build", "final") and phrase.end_beat - phrase.start_beat >= 2:
        used_times = [event.time for event in events]
        positions = list(range(max(phrase.start_beat, phrase.end_beat - 4), phrase.end_beat - 1))
        rng.shuffle(positions)
        added = 0
        for beat_index in positions:
            if added >= 2 or rng.random() > 0.72:
                continue
            start = float(analysis.beat_times[beat_index])
            if beat_index + 1 >= len(analysis.beat_times):
                continue
            end = float(analysis.beat_times[beat_index + 1])
            gap = end - start
            if gap / 2.0 < MIN_EVENT_GAP:
                continue
            fill_time = start + gap / 2.0
            if any(abs(fill_time - existing) < MIN_EVENT_GAP for existing in used_times):
                continue
            action = rng.choice(("UP", "DOWN", "CIRCLE_CW", "CIRCLE_CCW"))
            events.append(PlannedEvent(
                time=fill_time,
                action=action,
                beat_index=beat_index,
                phrase_index=phrase.index,
                section=phrase.section,
                motif=f"fill_{phrase.section}",
                priority=1,
                accent="half_beat",
                synthetic=True,
            ))
            used_times.append(fill_time)
            added += 1
    return events


def _pick_replacement(
    previous_actions: Sequence[str],
    need_non_lateral: bool,
    accent: str,
    rng: random.Random,
    allowed_actions: Sequence[str] = ACTIONS,
) -> str:
    preferred = {
        "downbeat": ("DOWN", "UP", "CIRCLE_CW", "CIRCLE_CCW"),
        "backbeat": ("UP", "DOWN", "CIRCLE_CCW", "CIRCLE_CW"),
        "beat": ("CIRCLE_CW", "CIRCLE_CCW", "UP", "DOWN"),
    }.get(accent, ACTIONS)
    recent = list(previous_actions[-2:])
    lateral_tail = 0
    for old in reversed(previous_actions):
        if old in LATERAL_ACTIONS:
            lateral_tail += 1
        else:
            break
    candidates: List[str] = []
    for action in preferred:
        if action not in allowed_actions:
            continue
        if action in recent:
            continue
        if need_non_lateral and action in LATERAL_ACTIONS:
            continue
        if action in LATERAL_ACTIONS and lateral_tail >= MAX_LATERAL_RUN:
            continue
        candidates.append(action)
    if not candidates:
        candidates = [
            action for action in allowed_actions
            if action not in recent
            and not (need_non_lateral and action in LATERAL_ACTIONS)
            and not (action in LATERAL_ACTIONS and lateral_tail >= MAX_LATERAL_RUN)
        ]
    if not candidates:
        candidates = [action for action in allowed_actions if action not in recent]
    if not candidates:
        candidates = list(allowed_actions)
    return candidates[rng.randrange(len(candidates))]


HAND_LIMIT = 2  # 手位距原点的曼哈顿距离上限


def _move(action: str, x: int, y: int) -> Tuple[int, int]:
    if action == "UP":
        return x, y + 1
    if action == "DOWN":
        return x, y - 1
    if action == "LEFT":
        return x - 1, y
    if action == "RIGHT":
        return x + 1, y
    return x, y


def _toward_origin(x: int, y: int) -> str:
    """把手移回原点的一步。"""
    if abs(y) >= abs(x) and y != 0:
        return "DOWN" if y > 0 else "UP"
    if x != 0:
        return "LEFT" if x > 0 else "RIGHT"
    return "DOWN"


def _repair_action_runs(events: List[PlannedEvent], rng: random.Random,
                        allowed_actions: Sequence[str] = ACTIONS) -> None:
    history: List[str] = []
    hand_x = hand_y = 0
    for event in events:
        action = event.action
        same_run = 1
        for old in reversed(history):
            if old == action:
                same_run += 1
            else:
                break
        lateral_run = 0
        if action in LATERAL_ACTIONS:
            for old in reversed(history):
                if old in LATERAL_ACTIONS:
                    lateral_run += 1
                else:
                    break
            lateral_run += 1
        # 不允许连续同方向：回位动作会污染方向判定（真机实测：连续同向识别率明显下降，
        # 交替方向几乎全对）。限制为 1 也让手始终在原点附近摆动。
        if same_run > 1 or lateral_run > MAX_LATERAL_RUN:
            action = _pick_replacement(
                history,
                need_non_lateral=lateral_run > MAX_LATERAL_RUN,
                accent=event.accent,
                rng=rng,
                allowed_actions=allowed_actions,
            )
            event.action = action
        # 手位约束：曲谱设计上不让手离开原点超过 HAND_LIMIT 曼哈顿距离。
        # 连续同向会把动作距离越推越远，回位动作又会污染方向判定，
        # 所以超出就换一个"往原点走"的动作。
        nx, ny = _move(action, hand_x, hand_y)
        if abs(nx) + abs(ny) > HAND_LIMIT:
            back = _toward_origin(hand_x, hand_y)
            bx, by = _move(back, hand_x, hand_y)
            if back != action and abs(bx) + abs(by) <= HAND_LIMIT:
                action = back
                event.action = action
                nx, ny = bx, by
        hand_x, hand_y = nx, ny
        history.append(action)


def _finalize_events(events: Iterable[PlannedEvent], rng: random.Random,
                     allowed_actions: Sequence[str] = ACTIONS,
                     duration: float = math.inf) -> List[PlannedEvent]:
    cleaned: List[PlannedEvent] = []
    for event in events:
        if not math.isfinite(event.time) or event.time < 0.0:
            continue
        event.time = round(float(event.time), 3)
        if event.time < duration:
            cleaned.append(event)
    cleaned.sort(key=lambda item: (item.time, -item.priority, item.action))

    unique: List[PlannedEvent] = []
    for event in cleaned:
        if not unique or abs(event.time - unique[-1].time) > 1e-9:
            unique.append(event)
            continue
        previous = unique[-1]
        if event.priority > previous.priority:
            unique[-1] = event
        elif event.priority == previous.priority and previous.synthetic and not event.synthetic:
            unique[-1] = event

    constrained: List[PlannedEvent] = []
    for event in unique:
        if not constrained or event.time - constrained[-1].time >= MIN_EVENT_GAP - 1e-9:
            constrained.append(event)
            continue
        if event.priority > constrained[-1].priority:
            constrained[-1] = event
    _repair_action_runs(constrained, rng, allowed_actions)
    return constrained


def _max_run(chart: Sequence[Dict[str, object]], predicate) -> int:
    longest = 0
    current = 0
    for note in chart:
        if predicate(str(note["action"])):
            current += 1
            longest = max(longest, current)
        else:
            current = 0
    return longest


def _chart_statistics(
    chart: Sequence[Dict[str, object]],
    events: Sequence[PlannedEvent],
    phrases: Sequence[PhrasePlan],
    analysis: AudioAnalysis,
) -> Dict[str, object]:
    action_counts = {action: 0 for action in ACTIONS}
    for note in chart:
        action_counts[str(note["action"])] += 1
    times = np.array([float(note["time"]) for note in chart], dtype=np.float64)
    gaps = np.diff(times) if times.size > 1 else np.array([], dtype=np.float64)
    total_beats = sum(max(0, phrase.end_beat - phrase.start_beat) for phrase in phrases)
    motif_events = sum(1 for event in events if not event.synthetic)
    section_counts: Dict[str, int] = {}
    for phrase in phrases:
        section_counts[phrase.section] = section_counts.get(phrase.section, 0) + 1
    duration_minutes = max(1e-9, analysis.duration / 60.0)
    return {
        "event_count": len(chart),
        "action_counts": action_counts,
        "unique_actions": sum(1 for value in action_counts.values() if value > 0),
        "notes_per_minute": round(len(chart) / duration_minutes, 2),
        "phrase_count": len(phrases),
        "section_counts": section_counts,
        "motif_event_count": motif_events,
        "fill_event_count": len(events) - motif_events,
        "rest_beat_ratio": round(1.0 - motif_events / max(1, total_beats), 4),
        "max_lateral_run": _max_run(chart, lambda action: action in LATERAL_ACTIONS),
        "max_identical_run": max(
            (
                sum(1 for _ in group)
                for group in groupby(str(note["action"]) for note in chart)
            ),
            default=0,
        ),
        "min_gap": round(float(np.min(gaps)), 3) if gaps.size else 0.0,
        "avg_gap": round(float(np.mean(gaps)), 3) if gaps.size else 0.0,
        "chart_span": round(float(times[-1] - times[0]), 3) if times.size else 0.0,
    }


def _phrase_summaries(
    phrases: Sequence[PhrasePlan], events: Sequence[PlannedEvent]
) -> List[Dict[str, object]]:
    result: List[Dict[str, object]] = []
    for phrase in phrases:
        phrase_events = [event for event in events if event.phrase_index == phrase.index]
        motif_events = [event for event in phrase_events if not event.synthetic]
        beat_count = max(1, phrase.end_beat - phrase.start_beat)
        phrase.action_count = len(motif_events)
        phrase.density = round(len(phrase_events) / beat_count, 3)
        result.append({
            "id": phrase.phrase_id,
            "index": phrase.index,
            "section": phrase.section,
            "start_beat": phrase.start_beat,
            "end_beat": phrase.end_beat,
            "start_time": round(phrase.start_time, 3),
            "end_time": round(phrase.end_time, 3),
            "energy": round(phrase.energy, 4),
            "motifs": list(phrase.motifs),
            "action_count": phrase.action_count,
            "fill_count": len(phrase_events) - len(motif_events),
            "density": phrase.density,
        })
    return result


def _section_summaries(phrases: Sequence[PhrasePlan]) -> List[Dict[str, object]]:
    if not phrases:
        return []
    result: List[Dict[str, object]] = []
    start = 0
    for index in range(1, len(phrases) + 1):
        if index < len(phrases) and phrases[index].section == phrases[start].section:
            continue
        group = phrases[start:index]
        result.append({
            "label": group[0].section,
            "label_zh": SECTION_LABELS_ZH[group[0].section],
            "start_phrase": group[0].phrase_id,
            "end_phrase": group[-1].phrase_id,
            "start_time": round(group[0].start_time, 3),
            "end_time": round(group[-1].end_time, 3),
            "energy": round(float(np.mean([item.energy for item in group])), 4),
        })
        start = index
    return result


def validate_chart(chart: object, action_profile: str = "directional") -> List[str]:
    """Validate JSON types as well as ordering; malformed input never crashes."""
    if action_profile not in ACTION_PROFILES:
        raise ValueError("未知动作配置")
    if not isinstance(chart, list) or not chart:
        return ["谱面必须是非空 JSON 数组"]
    errors: List[str] = []
    previous_time: Optional[float] = None
    for index, note in enumerate(chart):
        if not isinstance(note, dict) or set(note) != {"time", "action"}:
            errors.append(f"第 {index} 条字段必须且只能包含 time/action")
            continue
        raw = note["time"]
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            errors.append(f"第 {index} 条 time 必须是 JSON 数字")
        else:
            try:
                value = float(raw)
            except OverflowError:
                value = math.inf
            if not math.isfinite(value) or value < 0:
                errors.append(f"第 {index} 条 time 必须有限且非负")
            else:
                if previous_time is not None and value <= previous_time:
                    errors.append(f"第 {index} 条时间未严格递增")
                previous_time = value
        if not isinstance(note["action"], str) or note["action"] not in ACTION_PROFILES[action_profile]:
            errors.append(f"第 {index} 条 action 不属于 {action_profile} 动作配置")
    return errors


def generate_chart(
    analysis: AudioAnalysis,
    difficulty: str = "normal",
    seed: int = 7,
    fills: bool = False,
    downbeat_phase: Optional[int] = None,
    action_profile: str = "directional",
) -> Tuple[List[Dict[str, object]], Dict[str, object], List[PhrasePlan], List[PlannedEvent]]:
    """由节拍分析结果生成 chart.v1 与可选的独立 meta 数据。"""
    if difficulty not in DIFFICULTY_PRIORITY:
        raise ValueError("difficulty 必须是 easy / normal / hard")
    if action_profile not in ACTION_PROFILES:
        raise ValueError("未知动作配置")
    if not math.isfinite(analysis.duration) or analysis.duration <= 0:
        raise ValueError("analysis.duration 必须有限且为正")
    if not math.isfinite(analysis.tempo) or analysis.tempo <= 0:
        raise ValueError("analysis.tempo 必须有限且为正")
    arrays = [np.asarray(value, dtype=np.float64) for value in (
        analysis.beat_times, analysis.beat_energy, analysis.beat_strengths, analysis.beat_rms
    )]
    if any(value.ndim != 1 or not np.all(np.isfinite(value)) for value in arrays):
        raise ValueError("analysis 中节拍数组必须是一维有限数值")
    beat_times, beat_energy, beat_strengths, beat_rms = arrays
    if beat_times.size < 2 or np.any(np.diff(beat_times) <= 0):
        raise ValueError("analysis 中至少需要两个严格递增的节拍")
    if np.any(beat_times < 0) or np.any(beat_times >= analysis.duration):
        raise ValueError("analysis 节拍必须位于歌曲时间范围内")
    sizes = {beat_times.size, beat_energy.size, beat_strengths.size, beat_rms.size}
    if len(sizes) != 1:
        raise ValueError("analysis 中各节拍数组长度必须一致")

    bar_phase = estimate_bar_phase(beat_strengths, downbeat_phase)
    phrases = _build_phrases(analysis, bar_phase)
    _classify_sections(phrases)
    rng = random.Random(int(seed))
    motif_state: Dict[str, object] = {}
    events: List[PlannedEvent] = []
    for phrase in phrases:
        phrase.motifs = _choose_motif_pair(phrase, difficulty, rng, motif_state)
        events.extend(_render_phrase(analysis, phrase, difficulty, fills, rng, bar_phase))
    for event in events:
        event.original_action = event.action
        if action_profile == "directional":
            event.action = DIRECTIONAL_MAP.get(event.action, event.action)
    events = _finalize_events(events, rng, ACTION_PROFILES[action_profile], analysis.duration)
    chart = [
        {"time": round(float(event.time), 3), "action": event.action}
        for event in events
    ]
    errors = validate_chart(chart, action_profile)
    if errors:
        raise ValueError("生成谱面校验失败: " + "; ".join(errors))

    phrase_summaries = _phrase_summaries(phrases, events)
    sections = _section_summaries(phrases)
    stats = _chart_statistics(chart, events, phrases, analysis)
    phrase_ids = {phrase.index: phrase.phrase_id for phrase in phrases}
    event_meta = [
        {
            "time": round(float(event.time), 3),
            "action": event.action,
            "phrase": phrase_ids[event.phrase_index],
            "section": event.section,
            "beat_index": event.beat_index,
            "motif": event.motif,
            "accent": event.accent,
            "source": "fill" if event.synthetic else "motif",
            "original_action": event.original_action,
        }
        for event in events
    ]
    meta: Dict[str, object] = {
        "schema_version": SCHEMA_VERSION,
        "tool": {
            "name": "MotionBeat Beat Map",
            "version": TOOL_VERSION,
            "chart_contract": "chart.v1" if action_profile == "directional" else "chart.extended.v1",
        },
        "source": {
            "audio": analysis.audio_path,
            "duration": round(float(analysis.duration), 3),
            "bpm": round(float(analysis.tempo), 2),
        },
        "config": {
            "difficulty": difficulty,
            "action_profile": action_profile,
            "seed": int(seed),
            "fills": bool(fills),
            "downbeat_phase": int(bar_phase),
            "phrase_beats": PHRASE_BEATS,
            "bar_beats": BAR_BEATS,
            "min_event_gap": MIN_EVENT_GAP,
            "max_lateral_run": MAX_LATERAL_RUN,
        },
        "analysis": {
            "backend": analysis.backend,
            "method": analysis.method,
            "sample_rate": analysis.sample_rate,
            "beat_count": int(beat_times.size),
            "bar_phase": int(bar_phase),
        },
        "sections": sections,
        "phrases": phrase_summaries,
        "event_meta": event_meta,
        "stats": stats,
    }
    return chart, meta, phrases, events


def export_c5_targets(chart: object) -> List[Dict[str, object]]:
    """Adapt seconds/directions to C5 BeatNote values (not a C++ file loader)."""
    errors = validate_chart(chart, "directional")
    if errors:
        raise ValueError("C5 谱面不合法: " + "; ".join(errors))
    if len(chart) > 2 ** 32:  # type: ignore[arg-type]
        raise ValueError("C5 note_id 超出 uint32 范围")
    labels = {"UP": "Up", "DOWN": "Down", "LEFT": "Left", "RIGHT": "Right"}
    targets: List[Dict[str, object]] = []
    previous_ms = -1
    for note_id, note in enumerate(chart):  # type: ignore[arg-type]
        # Decimal avoids binary float ties and Python round's ties-to-even rule.
        milliseconds = int((Decimal(str(note["time"])) * 1000).to_integral_value(
            rounding=ROUND_HALF_UP))
        if not 0 <= milliseconds < 2 ** 64:
            raise ValueError("C5 target_time_ms 超出 uint64 范围")
        if milliseconds <= previous_ms:
            raise ValueError("毫秒转换后目标时间重合；请增大相邻动作间隔")
        targets.append({"note_id": note_id, "target_time_ms": milliseconds,
                        "expected_action": labels[note["action"]]})
        previous_ms = milliseconds
    return targets


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    path.write_text(text, encoding="utf-8")


def _write_csv(path: Path, chart: Sequence[Dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.writer(handle)
        writer.writerow(["time", "action"])
        for note in chart:
            writer.writerow([note["time"], note["action"]])


def _charts_path(value: Optional[str], stem: str) -> Path:
    if value:
        path = Path(value).expanduser()
        if path.parent == Path("."):
            path = Path("charts") / path.name
        return path
    return Path("charts") / "song.json"


def _csv_path(value: str, stem: str) -> Path:
    if value != "__auto__":
        path = Path(value).expanduser()
        if path.parent == Path("."):
            path = Path("csv") / path.name
        return path
    return Path("csv") / f"{stem}.csv"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="MotionBeat Beat Map Generator v2（chart.v1 契约保持不变）"
    )
    parser.add_argument("audio", help="音乐文件路径（WAV/MP3/FLAC 等）")
    parser.add_argument("--bpm", type=float, default=None, help="手动指定 BPM")
    parser.add_argument("--offset", type=float, default=0.0, help="整张谱面的时间偏移（秒）")
    parser.add_argument("--seed", type=int, default=7, help="编排随机种子（默认 7）")
    parser.add_argument("--difficulty", choices=("easy", "normal", "hard"), default="normal")
    parser.add_argument("--downbeat-phase", type=int, choices=range(4), default=None,
                        help="第 1 拍在 0..3 的相位；默认自动估计")
    parser.add_argument("--action-profile", choices=tuple(ACTION_PROFILES), default="directional",
                        help="默认四方向；extended 含圆形动作，当前 C5 不支持")
    parser.add_argument("--backend", choices=("auto", "numpy-wav", "librosa"), default="auto",
                        help="可固定分析后端以复现实验")
    parser.add_argument("--fills", action="store_true", help="仅在推进/终段加入半拍填充")
    parser.add_argument("--out", default=None, help="谱面 JSON 路径；裸文件名自动放入 charts/")
    parser.add_argument("--meta-out", default=None, help="meta JSON 路径；默认与谱面同目录")
    parser.add_argument("--csv", nargs="?", const="__auto__", default=None,
                        help="额外导出 CSV；裸文件名自动放入 csv/")
    parser.add_argument("--c5-out", default=None, help="额外导出 C5 BeatNote 适配 JSON（仅四方向）")
    parser.add_argument("--no-meta", action="store_true", help="只写公开谱面，不写 meta")
    parser.add_argument("--sr", type=int, default=22050, help="分析采样率（默认 22050）")
    parser.add_argument("--print", dest="preview", action="store_true", help="只打印谱面，不写文件")
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.bpm is not None and (not math.isfinite(args.bpm) or not 20 <= args.bpm <= 400):
        parser.error("--bpm 必须是 20..400 的有限数值")
    if not math.isfinite(args.offset):
        parser.error("--offset 必须是有限数值")
    if not 8000 <= args.sr <= 96000:
        parser.error("--sr 必须在 8000..96000 范围内")
    if args.no_meta and args.meta_out:
        parser.error("--no-meta 与 --meta-out 不能同时使用")

    if args.c5_out and args.action_profile != "directional":
        parser.error("--c5-out 不支持 extended 圆形动作配置")

    audio_path = Path(args.audio).expanduser()
    try:
        analysis = analyze_audio(
            audio_path,
            sr_target=args.sr,
            manual_bpm=args.bpm,
            offset=args.offset,
            backend=args.backend,
        )
        chart, meta, phrases, events = generate_chart(
            analysis,
            difficulty=args.difficulty,
            seed=args.seed,
            fills=args.fills,
            downbeat_phase=args.downbeat_phase,
            action_profile=args.action_profile,
        )
    except Exception as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2

    print(
        f"[分析] {analysis.backend} / {analysis.method}，"
        f"BPM={analysis.tempo:.2f}，节拍={len(analysis.beat_times)}，"
        f"时长={analysis.duration:.1f}s", file=sys.stderr
    )
    print(f"[难度] {args.difficulty}，填充={'开' if args.fills else '关'}，seed={args.seed}", file=sys.stderr)
    print(
        f"[结构] 乐句={len(phrases)}，动作={len(chart)}，"
        f"最大横向连续={meta['stats']['max_lateral_run']}，"  # type: ignore[index]
        f"留白拍比例={meta['stats']['rest_beat_ratio']}", file=sys.stderr  # type: ignore[index]
    )
    section_counts = meta["stats"]["section_counts"]  # type: ignore[index]
    if section_counts:
        print("[段落] " + "，".join(
            f"{SECTION_LABELS_ZH.get(key, key)}={value}" for key, value in section_counts.items()
        ), file=sys.stderr)

    if args.preview:
        print(json.dumps(chart, ensure_ascii=False, indent=2))
        return 0

    stem = audio_path.stem
    chart_path = _charts_path(args.out, stem)
    meta_path = (
        Path(args.meta_out).expanduser()
        if args.meta_out
        else chart_path.with_name(chart_path.stem + ".meta.json")
    )
    if args.meta_out and meta_path.parent == Path("."):
        meta_path = chart_path.parent / meta_path.name
    csv_path = _csv_path(args.csv, chart_path.stem) if args.csv else None
    c5_path = Path(args.c5_out).expanduser() if args.c5_out else None
    if c5_path is not None and c5_path.parent == Path("."):
        c5_path = chart_path.parent / c5_path.name
    outputs = [chart_path]
    if c5_path is not None:
        outputs.append(c5_path)
    if not args.no_meta:
        outputs.append(meta_path)
    if csv_path is not None:
        outputs.append(csv_path)
    resolved = [path.resolve() for path in outputs]
    if len(set(resolved)) != len(resolved) or audio_path.resolve() in resolved:
        print("[错误] 输出文件路径不能互相重合或覆盖输入音频", file=sys.stderr)
        return 2
    try:
        c5_targets = export_c5_targets(chart) if c5_path is not None else None
        _write_json(chart_path, chart)
        if not args.no_meta:
            _write_json(meta_path, meta)
        if csv_path is not None:
            _write_csv(csv_path, chart)
        if c5_path is not None:
            _write_json(c5_path, c5_targets)
    except (OSError, ValueError) as exc:
        print(f"[错误] 写出失败: {exc}", file=sys.stderr)
        return 2
    for path in outputs:
        print(f"[写出] {path.resolve()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())