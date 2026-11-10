# MotionBeat

多人可穿戴体感音乐游戏。设备 IMU 数据经 BLE / PC Bridge 进入游戏端，动作识别与节奏评分由算法模块处理。

## 模块

| 目录 | 职责 |
|---|---|
| `firmware/` | 设备采样与固件 |
| `pc-bridge/` | BLE 到 PC 的连接与数据转发 |
| `pc-game/` | 游戏运行与反馈（待接入） |
| `algorithms/` | 动作识别、节奏评分、回放与评估 |
| `tools/beatmap/` | Part E 音频分析、乐句式谱面生成及测试 |
| `assets/beatmaps/examples/` | 可复现的合成音乐三档谱面 |
| `docs/` | 需求、架构、协议和测试计划 |

## Part E：快速试用

从仓库根目录运行，推荐 Python 3.10+：

```powershell
python -m pip install -r tools/beatmap/requirements.txt
python tools/beatmap/make_demo.py --out-dir work/beatmap-demo
python tools/beatmap/beatmap_tool.py work/beatmap-demo/click_120bpm.wav --backend numpy-wav --bpm 120 --csv --c5-out targets.json
python -m unittest discover -s tools/beatmap -v
```

默认生成 `charts/song.json`，事件仍为 `{time, action}`。默认动作配置仅含 `UP/DOWN/LEFT/RIGHT`，与仓库当前 C5 的枚举对齐。

- [Part E 使用与实现说明](tools/beatmap/README.md)
- [谱面与 C5 对接契约](tools/beatmap/INTERFACE.md)
- [Part E 验收计划](docs/testing/part-e-beatmap.md)

圆形动作需显式使用实验配置，当前 C5 不支持。自动谱面不等于已完成设备试玩或 Unity 联调。
