# MotionBeat

多人可穿戴体感音乐游戏：手环 IMU 采样 → BLE → PC 桥接 → 动作识别 → Unity → 节奏评分。

## 目录与分工

| 目录 | 内容 | 负责人 |
| --- | --- | --- |
| `firmware/sf32lb52/` | 黄山派 SF32LB52 板端固件（IMU 采样、BLE GATT、协议编解码、屏幕动效与鼓点反馈） | B |
| `pc-bridge/` | Python BLE 桥接、TCP 控制 API、多设备与时间同步、手势服务接入，以及交给 Unity 的 C# 客户端 | D |
| `algorithms/` | 动作分割/识别/节奏评分的 C++ 实现与 Python 工具链（适配、标注、评测） | C |
| `pc-game/` | Unity 2022.3 游戏工程（谱面、判定、UI） | A |
| `tools/beatmap/` | 音频分析、乐句式谱面生成、C5 适配与测试 | E |
| `assets/beatmaps/examples/` | 可复现的合成音乐三档谱面 | E |
| `docs/` | 需求、架构、协议、测试计划 | E |

协议以 [`pc-bridge/docs/protocol_v1.md`](pc-bridge/docs/protocol_v1.md) 为准；
[`docs/protocol/ble-protocol.md`](docs/protocol/ble-protocol.md) 是指向它的索引。

## 设备端反馈（屏幕 + 音效）

板端收到 `FEEDBACK` 会同时做两件事：屏幕上一圈由中心向外扩散的圆环 + 中央连击数，
喇叭里一声鼓点。判定仍是 PC 的权威，设备只做呈现。

| 模块 | 作用 |
| --- | --- |
| `firmware/sf32lb52/src/mb_display.c` | CO5300 390×450 面板：open/POWERON、整屏 RGB565 帧缓冲（PSRAM）、一次提交 |
| `firmware/sf32lb52/src/mb_fx.c` | 动效：三圈扩散环、中心脉冲、连击数（SF Compact Rounded 位图字形） |
| `firmware/sf32lb52/src/mb_audio.c` | 鼓点：`drum_hit.wav` → C 数组，audcodec/audprc 常开流 + 静音垫底 |
| `firmware/sf32lb52/src/mb_digits.h` | 由 `firmware/sf32lb52/tools/gen_digits.py` 生成的字形（4bpp alpha） |
| `firmware/sf32lb52/src/mb_drum.h` | 由 `firmware/sf32lb52/tools/wav_to_c.py` 生成的 PCM |

真机调试命令（串口 1 Mbaud 进 msh）：

```
mbfx 9 4      连打 4 次 PERFECT（0=MISS 1=GOOD 2=GREAT 3=PERFECT）
mbaud 2       放两声鼓点
mbfb 1 76     打一次命中并把当前帧缓冲降采样成 ASCII 打出来（查布局）
```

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

生成器要点：低于 80 BPM 自动翻倍（避免自相关锁在半速）；音符密度按逐拍 RMS 分档；
不允许连续同向；手位曼哈顿距离限制在 2，便于体感输入识别。
生成的谱面已用真实曲目在游戏内试玩过，但**趣味性与疲劳度仍需真人长时间试跳验证**。

## 真机联调

完整链路：手环 → BLE → 桥接 → `gesture_service`（C++ 识别） → `action.event` → 游戏判定。

```bash
# 1. 构建（含手势服务）
cmake -S algorithms/cpp -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j

# 2. 起桥接，启用识别
cd pc-bridge
python -m bridge serve --gesture-service ../build/gesture_service \
  --gesture-coordinate-config ../algorithms/data/config/coord_wrist_left_real_hw.json

# 3. 打开 pc-game，在场景的 AppBootstrap 上勾选 useBridgeInput（或用环境变量
#    MOTIONBEAT_BRIDGE=127.0.0.1:17890 启动编辑器），按 Play，进对局
```

桥接会自己完成 `controller.attach` → 扫描/复用设备 → 按游戏状态下发快照；
游戏侧只消费 `action.event`。每局开始时手势服务会重建，开局第一个动作可能丢失
（重建有几百毫秒空窗）。

## 当前状态

真机链路已经端到端跑通：板子做动作 → 游戏出判定。但**识别准确率仍是主要短板**。

### 已验证

- 固件：`scons --board=sf32lb52-lchspi-ulp` 构建通过，`sftool` 烧录后回读与产物逐字节一致
- BLE：广播、HELLO、CONFIG→ACK、STATUS 1 Hz、时间同步 quality=GOOD / RTT 30 ms
- 数据流：50 Hz、零丢帧
- 手势服务：真机 12 秒对局内稳定产出 `action.event` 并驱动判定
- 游戏：EditMode 146/146、PlayMode 10/10（判定窗口 120/220/350）
- 谱面生成：四首真实 MP3 全部跑通；半速自动翻倍；密度跟随逐拍响度
  （每 10 秒音符数与 RMS 相关系数 0.58）；禁止连续同向；手位曼哈顿距离 ≤2

### 已知问题

| 问题 | 现状 |
|---|---|
| 手势识别准确率 | 186 个带标签真机动作上 **73%**（上 85%、下 48%、左 67%、右 83%）。方向判据在“回位动作”上会整体翻转，导致同一方向一局全对、一局全反。测试集与详细分析在仓库外单独维护 |
| 每局第一个动作 | 手势服务重建有几百毫秒空窗，可能丢失 |
| 手势服务进程 | 异常断开后可能残留旧进程（已加存活检查与每局重建，仍有泄漏可能） |
| Windows 播放器 | 本机只装了 Mac 支持模块，`BuildTarget.StandaloneWindows64` 无法构建 |
| 验收记录 | `Docs/*-verification-summary.json` 的 `sourceSha256` 与当前代码不符，需要重新生成 |
| 演示曲目 | 仓库自带的 `01-pulse`、`02-orbit` 由 `pc-game/Tools/Generate-DemoSongs.py` 按固定 BPM 机械摆拍，不是音频分析产物；`tools/beatmap` 生成的真实曲目示例见 `assets/beatmaps/examples/` |
