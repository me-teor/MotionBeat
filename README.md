# MotionBeat

多人可穿戴体感音乐游戏：手环 IMU 采样 → BLE → PC 桥接 → 动作识别 → Unity → 节奏评分。

## 目录与分工

| 目录 | 内容 | 负责人 |
| --- | --- | --- |
| `firmware/sf32lb52/` | 黄山派 SF32LB52 板端固件（IMU 采样、BLE GATT、协议编解码） | B |
| `pc-bridge/` | Python BLE 桥接、TCP 控制 API、多设备与时间同步、手势服务接入，以及交给 Unity 的 C# 客户端 | D |
| `algorithms/` | 动作分割/识别/节奏评分的 C++ 实现与 Python 工具链（适配、标注、评测） | C |
| `pc-game/` | Unity 2022.3 游戏工程（谱面、判定、UI） | A |
| `tools/beatmap/` | 音频分析、乐句式谱面生成、C5 适配与测试 | E |
| `assets/beatmaps/examples/` | 可复现的合成音乐三档谱面 | E |
| `docs/` | 需求、架构、协议、测试计划 | E |

协议以 [`pc-bridge/docs/protocol_v1.md`](pc-bridge/docs/protocol_v1.md) 为准；
[`docs/protocol/ble-protocol.md`](docs/protocol/ble-protocol.md) 是指向它的索引。

## 快速开始

需要 Python ≥ 3.11、CMake ≥ 3.16、C++17 编译器；Unity 2022.3.62f3c1 仅跑游戏测试时需要。

### 1. C++ 算法核心

```bash
cmake -S algorithms/cpp -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
ctest --test-dir build --output-on-failure
```

产物 `build/replay_tool` 与 `build/gesture_service` 后面都会用到。

### 2. Python 算法工具链

`algorithms` 的测试会把 `replay_tool` 当外部程序调用，所以必须先构建上面的 C++ 目标：

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e "algorithms[test]"

MOTIONBEAT_REPLAY_TOOL="$PWD/build/replay_tool" \
  pytest algorithms/tests -q
```

`MOTIONBEAT_REPLAY_TOOL` 缺失时两个用例会失败（不是跳过），这是刻意的——离线链路必须真的跑一次 C++ 回放。

### 3. PC 桥接

```bash
cd pc-bridge
python -m pip install -e ".[ble]"   # 只跑测试可以不加 [ble]，测试用虚拟 BLE 客户端
python -m pytest tests -q

# 虚拟手表 + 本地 TCP
python -m bridge serve --simulate

# 接真实手环并启用桥接侧手势识别
python -m bridge serve --gesture-service ../build/gesture_service \
  --gesture-coordinate-config ../algorithms/data/config/coord_wrist_left_real_hw.json
```

### 4. Unity 游戏

打开 `pc-game/`（Unity 2022.3.62f3c1）。不装 Unity 时可以用 headless 检查覆盖纯逻辑与编辑器测试：

```bash
cd pc-game
Tools/run-unity.sh edittests     # EditMode
Tools/run-unity.sh playtests     # PlayMode 流程
dotnet run --project Tools/CoreChecks                    # 纯 C# 核心规则
dotnet build Tools/UnityCompileChecks \
  -p:UnityData="/Applications/Unity/Hub/Editor/2022.3.62f3c1/Unity.app/Contents"
```

真机输入：在场景的 `AppBootstrap` 上勾选 `useBridgeInput`，主机与端口也在那里配置。

### 5. 谱面生成（Part E）

```bash
python -m pip install -r tools/beatmap/requirements.txt   # 仅走 PCM 路径时只需 numpy
python tools/beatmap/make_demo.py --out-dir work/beatmap-demo

# 生成谱面（Part E 格式：事件为 {time(秒), action}）
python tools/beatmap/beatmap_tool.py work/beatmap-demo/click_120bpm.wav \
  --backend numpy-wav --bpm 120 --out charts/song.json

# 转换成游戏可加载的 chart.json（补 schemaVersion/noteId/timeMs/audioHash）
python tools/beatmap/export_game_chart.py \
  --beatmap charts/song.json \
  --audio pc-game/Assets/StreamingAssets/Songs/01-pulse/music.wav \
  --out-dir pc-game/Assets/StreamingAssets/Songs/03-pulse-auto \
  --song-id 03-pulse-auto --title "Pulse 自动谱面"

python -m unittest discover -s tools/beatmap -v
```

- [使用与实现说明](tools/beatmap/README.md)
- [谱面与 C5 对接契约](tools/beatmap/INTERFACE.md)
- [验收计划](docs/testing/part-e-beatmap.md)

自动谱面不等于已完成设备试玩或 Unity 联调。

## 当前状态

各模块单测均通过，真机链路（设备 → BLE → 桥接）已在板子上验证：

- 固件：`scons --board=sf32lb52-lchspi-ulp` 构建通过，`sftool` 烧录后回读与产物逐字节一致
- BLE：广播、HELLO、CONFIG→ACK、STATUS 1 Hz、时间同步 quality=GOOD / RTT 30 ms
- 数据流：50 Hz、零丢帧；手势服务在真机录制上产出 47 个事件
- 游戏：EditMode 145/145、PlayMode 10/10（判定窗口 120/220/350）

未完成：

- 真机做动作驱动游戏出分：代码已通（`action.event` → `BridgeActionInput`），尚未在运行中的游戏里跑过完整一局
- Windows 播放器构建：本机只装了 Mac 支持模块
- 仓库自带的两首演示曲（`01-pulse`、`02-orbit`）由 `pc-game/Tools/Generate-DemoSongs.py` 按固定 BPM 机械摆拍生成，不是 `tools/beatmap` 的音频分析产物
