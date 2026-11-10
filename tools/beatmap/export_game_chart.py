#!/usr/bin/env python3
"""把 Part E 谱面工具的输出转换成游戏可加载的 chart.json。

Part E 的输出是 `[{time(秒), action}]`，游戏要的是
`schemaVersion/songId/chartId/audioHash/notes[{noteId,timeMs,action,durationMs}]`，
两者之间没有现成转换，这个脚本补上这一段。

用法：
    python tools/beatmap/export_game_chart.py \
      --beatmap charts/song.json \
      --audio pc-game/Assets/StreamingAssets/Songs/01-pulse/music.wav \
      --out-dir pc-game/Assets/StreamingAssets/Songs/03-pulse-auto \
      --song-id 03-pulse-auto --title "Pulse 自动谱面"

规则与 pc-game 的 ChartValidator 保持一致：时间严格递增、音符数 1..5000、
动作必须在游戏支持的集合内、方向音符 durationMs 必须为 0。
"""

import argparse
import hashlib
import json
import pathlib
import shutil
import sys
import wave

SUPPORTED = {"UP", "DOWN", "LEFT", "RIGHT", "UP_LEFT", "UP_RIGHT", "DOWN_LEFT", "DOWN_RIGHT",
             "CIRCLE_CW", "CIRCLE_CCW"}
MAX_NOTES = 5000


def load_events(path):
    data = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("events") or data.get("notes") or []
    if not isinstance(data, list) or not data:
        raise ValueError("谱面文件里没有事件")
    events = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"第 {index} 项不是对象")
        if "time" not in item or "action" not in item:
            raise ValueError(f"第 {index} 项缺少 time/action")
        events.append((float(item["time"]), str(item["action"])))
    return events


def audio_seconds(path):
    with wave.open(str(path)) as handle:
        return handle.getnframes() / float(handle.getframerate())


def build_chart(events, duration_ms, song_id, chart_id, title, difficulty):
    notes = []
    last_ms = -1
    dropped = 0
    for seconds, action in events:
        if action not in SUPPORTED:
            raise ValueError(f"不支持的动作：{action}")
        if action.startswith("CIRCLE_"):
            raise ValueError("Part E 的 directional 配置不产生长音，遇到旋转音符需单独处理")
        at = int(round(seconds * 1000.0))
        if at <= last_ms:
            dropped += 1
            continue
        if at < 0 or at > duration_ms:
            dropped += 1
            continue
        last_ms = at
        notes.append({"noteId": f"n{len(notes) + 1:03d}", "timeMs": at,
                      "action": action, "durationMs": 0})
    if not notes:
        raise ValueError("转换后没有任何有效音符")
    if len(notes) > MAX_NOTES:
        raise ValueError(f"音符数超过上限 {MAX_NOTES}")
    # 再次确认严格递增（ChartValidator 的硬约束）
    for i in range(1, len(notes)):
        if notes[i]["timeMs"] <= notes[i - 1]["timeMs"]:
            raise ValueError("音符时间不是严格递增")
    return {
        "schemaVersion": 1,
        "songId": song_id,
        "chartId": chart_id,
        "title": title,
        "audioFile": "music.wav",
        "audioHash": "",
        "difficulty": difficulty,
        "offsetMs": 0,
        "notes": notes,
    }, dropped


def main():
    parser = argparse.ArgumentParser(description="Part E 谱面 → 游戏 chart.json")
    parser.add_argument("--beatmap", required=True, help="Part E 输出的谱面 JSON")
    parser.add_argument("--audio", required=True, help="对应的音频（WAV）")
    parser.add_argument("--out-dir", required=True, help="曲目目录，会写入 chart.json 与 music.wav")
    parser.add_argument("--song-id", required=True)
    parser.add_argument("--chart-id", default=None)
    parser.add_argument("--title", required=True)
    parser.add_argument("--difficulty", default="Normal · 自动生成")
    parser.add_argument("--dry-run", action="store_true", help="只打印统计，不写文件")
    args = parser.parse_args()

    audio = pathlib.Path(args.audio)
    if not audio.is_file():
        print(f"音频不存在：{audio}", file=sys.stderr)
        return 2
    duration_ms = audio_seconds(audio) * 1000.0
    if duration_ms <= 0:
        print("音频时长为 0", file=sys.stderr)
        return 2

    events = load_events(args.beatmap)
    chart, dropped = build_chart(events, duration_ms, args.song_id,
                                 args.chart_id or f"{args.song_id}-auto",
                                 args.title, args.difficulty)
    print(f"事件 {len(events)} 个，转换后音符 {len(chart['notes'])} 个，丢弃 {dropped} 个")
    print(f"时长 {duration_ms / 1000:.2f}s，首音 {chart['notes'][0]['timeMs']} ms，"
          f"末音 {chart['notes'][-1]['timeMs']} ms")

    if args.dry_run:
        return 0

    out = pathlib.Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    target_audio = out / "music.wav"
    if audio.resolve() != target_audio.resolve():
        shutil.copyfile(audio, target_audio)
    chart["audioHash"] = hashlib.sha256(target_audio.read_bytes()).hexdigest()
    (out / "chart.json").write_text(json.dumps(chart, ensure_ascii=False, indent=2) + "\n",
                                    encoding="utf-8")
    print(f"已写出 {out / 'chart.json'}（audioHash 已按实际音频计算）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
