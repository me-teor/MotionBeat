# MotionBeat D 通信系统

本目录是总项目中的 D 分工模块。先执行 `cd pc-bridge`，再运行本文命令。目录映射、合并边界和联调限制见 [集成说明](INTEGRATION.md)。

D 分工的代码仓库，负责 BLE 协议、设备接入、房间成员管理、多设备通信与断线重连。**A 负责游戏流程/音乐/UI，B 负责固件，C 负责识别/评分，E 汇总项目测试与文档。** 具体交接见 [队友接口约定](docs/team_interfaces.md)。

当前已实现协议、多设备管理、时间同步、本地 TCP、自动重连，以及交给 A 的 Unity 通信与房间成员组件。双虚拟手表与实际 C# TCP 客户端已完成收发闭环；真实黄山派、蓝牙适配器和 Unity Editor 尚待联调，模拟通过不等于实机验收。

## 环境与运行

使用 Python 3.11 或以上版本。协议工具和全部模拟测试仅使用标准库。在本项目的 `pc-bridge/` 目录执行：

```powershell
python -m bridge demo
python -m unittest discover -s tests -v
```

解析一条来自手表的十六进制帧：

```powershell
python -m bridge decode "11 00 2A 00 E8 03 00 00 64 00 38 FF E8 03 00 00 7B 00 D3 FF"
```

输出包含帧头、消息字段和物理单位；无效帧以退出码 2 报错。`decode` 每次只接收一个完整的 20 字节帧，不处理流分包。

## 完整桥接与虚拟手表

```powershell
python -m bridge serve --simulate
python -m bridge serve --config config.example.json --simulate
```

以上两条选择一条执行，在 `127.0.0.1:17890` 启动服务并等待 A 的客户端。模拟模式不需要 Bleak。只将 `unity/` 的 `.cs` 文件复制到 A 现有 Unity 工程，按 [Unity 组件说明](unity/README.md) 接入。开始、暂停和继续由 A 决定，C 通过 ImuReceived/InputReset 接收数据。完整接口见 [TCP API](docs/controller_api.md)。

安装了 .NET 10 SDK 时，可以一键编译 C# 并自动创建临时端口，运行完整的无硬件通信检查：

```powershell
python -m tools.run_integration
```

不需要 .NET 的双设备持续传输及 20 次恢复检查：

```powershell
python -m tools.communication_smoke --seconds 5 --reconnect-cycles 20
```

结果默认写入 `logs/simulated_metrics.json`。`--seconds 1800` 可进行 30 分钟模拟持续运行。当前导入复测结果见 [导入验证记录](docs/import_validation_2026-11-07.md)。这些工具只验证 D 的通信，不生成谱面、识别动作或计算游戏分数。

## BLE 单设备联调

先让 B 提供与协议 UUID 一致的测试固件，并打开 PC 蓝牙。仅真实 BLE 命令需要安装可选依赖：

```powershell
python -m pip install -e ".[ble]"
python -m bridge scan --scan-seconds 5
```

扫描只返回广播指定服务 UUID 的设备。若结果为空，先核对设备是否正在广播和服务 UUID 是否一致。然后复制结果中的 `address`，在下一条命令中替换示例地址：

```powershell
python -m bridge listen --address "AA:BB:CC:DD:EE:01" --seconds 10
python -m bridge listen --address "AA:BB:CC:DD:EE:01" --configure --sample-hz 50 --seconds 10
```

`listen` 会重新扫描并使用当次 BLEDevice 连接；address 只是筛选条件，不用作稳定身份。只有一个目标设备时可省略 `--address`。`discovery_id` 只在当前扫描器/进程内有效，不能复制到下一次 CLI 调用。

默认 `listen` 只订阅并读取身份，不发送采样配置；加 `--configure` 才发送 CONFIG，等待业务 ACK。CONFIG 不启动游戏或自动设置 stream；若固件在 LOBBY 停止上传 IMU，只收到 STATUS 是正常情况，B 可以先用测试固件主动上传测试帧。Ctrl+C 或监听时间结束后会清理连接。

`link.verified` 仅表示协议、身份和 GATT 已检查，不代表时间同步完成或玩家已经准备。新增功能的范围与故障排查见 `docs/ble_setup.md`。

## 在代码中使用

```python
from bridge.protocol import ImuSample, make_frame, encode_frame, decode_frame, decode_payload

sample = ImuSample.from_physical(
    acc_mg=(100, -200, 1000),
    gyro_dps=(0, 12.3, -4.5),
)
wire = encode_frame(make_frame(sample, seq=42, tick_ms=1000))
frame = decode_frame(wire)
message = decode_payload(frame.message_type, frame.payload)
assert message.gyro_dps == (0, 12.3, -4.5)
```

消息对象是数据载体，构造时不校验；`encode_payload`、`make_frame`、`encode_frame` 和对应解码函数在边界执行检查，错误统一抛出 `ProtocolError`。不要绕过这些函数直接发送结构体内存。

## 文件与状态

| 文件 | 内容 |
| --- | --- |
| `bridge/protocol.py` | 11 种消息、20 字节帧、校验和 IMU 单位换算 |
| `bridge/__main__.py` | `demo`、`decode`、`scan`、`listen` 和 `serve` 命令 |
| `bridge/ble_scanner.py` | 服务筛选、扫描去重、临时发现标识 |
| `bridge/device_session.py` | GATT 校验、INFO、通知、命令 ACK/重发和断开清理 |
| `bridge/time_sync.py` | 四时间戳、时钟回绕与序号窗口 |
| `bridge/device_manager.py` | 多设备隔离、定向路由、上行去重与恢复 |
| `bridge/tcp_server.py` | 单控制端 JSON 行协议、请求去重与背压 |
| `bridge/config.py`、`logging_config.py` | 配置检查与生命周期日志，不逐帧写原始 IMU |
| `bridge/simulator.py` | 走真实协议字节的虚拟 BLE 手表 |
| `unity/` | 交给 A 的通信客户端与房间成员适配 |
| `tools/`、`tests/dotnet/` | D 的通信验收工具与 C# 编译/互通检查 |
| `tests/test_protocol.py` | 每种消息的独立字节样例、错误输入、边界值 |
| `tests/test_cli.py` | 命令行输出与错误退出码 |
| `tests/test_ble.py` | 模拟扫描、握手、丢 ACK、断连、取消与队列溢出 |
| `docs/protocol_v1.md` | B、D 对接用的协议规范与测试帧 |

## 团队联调

**B4 可直接按 [BLE 发送规则](docs/B4_ble_transport_v1.md) 开发：主动 Notify、每次 20 字节、MTU 23 兼容、不聚合；PC 下行用 Write with response。**

1. B 确认 UUID、稳定设备 ID、IMU 轴向与量程，并核对协议测试帧。
2. 在真实 PC/黄山派上验证扫描、INFO、通知和 CONFIG/ACK 闭环，记录依赖版本。
3. B 实现四时间戳、SET_STATE 的 ACK/STATUS；A 导入 Unity 组件，C 订阅数据和重置信号，E 汇总通信结果与实机测试。
4. 真实完整服务使用 `python -m bridge serve`；实测完成后锁定 Bleak/驱动版本和稳定连接人数。首版准入上限默认 2。

`range_profile=0` 暂为默认配置编号，实际含义由 B、C 确认；当前代码不声称支持任何具体硬件量程。下行可靠命令等待 ACK 并原帧重发，板端需去重。`serve` 的上行 PLAYER_OP 经过 Unity 裁决后才 ACK；`listen` 仍只做诊断。本目录维护 D 的通信接入说明。
