# MotionBeat

多人可穿戴体感音乐游戏：手环 IMU 采样 → BLE → PC 桥接 → Unity → 动作匹配与节奏评分。

## 目录与分工

| 目录 | 内容 | 负责人 |
| --- | --- | --- |
| `firmware/sf32lb52/` | 黄山派 SF32LB52 板端固件（IMU 采样、BLE GATT、协议编解码） | B |
| `pc-bridge/` | Python BLE 桥接、TCP 控制 API、多设备与时间同步，以及交给 Unity 的 C# 客户端 | D |
| `algorithms/` | 动作分割/识别/节奏评分的 C++ 实现与 Python 工具链（适配、标注、评测） | C |
| `pc-game/` | Unity 2022.3 游戏工程（谱面、判定、UI） | A |
| `docs/` | 需求、架构、协议、测试计划 | E |

协议以 [`pc-bridge/docs/protocol_v1.md`](pc-bridge/docs/protocol_v1.md) 为准；项目根目录的
[`docs/protocol/ble-protocol.md`](docs/protocol/ble-protocol.md) 目前只是占位。

## 快速开始

需要 Python ≥ 3.11、CMake ≥ 3.16、C++17 编译器；Unity 2022.3.62f3c1 仅跑游戏测试时需要。

### 1. C++ 算法核心

```bash
cmake -S algorithms/cpp -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
ctest --test-dir build --output-on-failure
```

产物 `build/replay_tool` 是离线回放工具，下一步要用。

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
python -m bridge serve --simulate    # 虚拟手表 + 本地 TCP
```

### 4. Unity 游戏

打开 `pc-game/`（Unity 2022.3.62f3c1）。不装 Unity 时可以用 headless 检查覆盖纯逻辑部分：

```bash
dotnet run --project pc-game/Tools/CoreChecks        # 140 项核心规则
dotnet build pc-game/Tools/UnityCompileChecks        # 需要本机 Unity 的 Managed dll
```

## 当前状态

各模块单测通过，但**端到端链路尚未在真机上跑通**：

- `pc-game/Assets/MotionBeat/Scripts/Adapters/` 为空，游戏仍只接 `MockRoomService`，没有真实设备入口。
- 判定窗口在 Unity（50/100/180 ms）与 C++（120/220/350 ms）两侧不一致，离线评测分与游戏内分数不可比。
- 固件不接受下行 ACK，手表按键的送达确认在板端被丢弃。

详见各模块 README 与 `docs/`。
