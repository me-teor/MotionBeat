# D 通信模块集成说明

本次导入将 D 的通信实现集中在 `pc-bridge/`，基于总项目 `main` 提交 `da8633b22590bc060d9f0a4dc41d6c928fe60664` 创建独立分支 `codex/d-communication-import`。导入不改动其他分工的已有文件。

## 目录与运行

| 路径（相对总项目） | 用途与交接 |
| --- | --- |
| `pc-bridge/bridge/` | Python BLE 协议、PC 设备接入、同步、多设备、TCP 与恢复 |
| `pc-bridge/unity/` | 交 A 集成的 C# 通信客户端与房间成员组件 |
| `pc-bridge/tests/`、`pc-bridge/tools/` | D 的自动检查、模拟链路与 C# 互通工具 |
| `pc-bridge/docs/` | D 的协议、TCP API、B4 发送约定与通信验证记录 |
| `pc-bridge/config.example.json` | 可复制的示例配置；本机配置不入库 |

在总项目根目录先执行 `cd pc-bridge`，然后按本目录 README 运行。例如：

```powershell
cd pc-bridge
python -m unittest discover -s tests -v
python -m bridge serve --simulate
```

Python 要求 3.11 或以上；真实 BLE 使用 `python -m pip install -e ".[ble]"` 安装依赖。可选 C# 互通检查要求 .NET 10 SDK：`python -m tools.run_integration`。

已有 `pc-bridge/requirements.txt`、`src/.gitkeep`、`tests/.gitkeep` 保留。本实现使用 `pyproject.toml` 和 `bridge/` 包；运行入口是 `python -m bridge`。不要因 `src/` 仍有占位文件而把它误认为入口。

## 后续合并与职责

- A 在自己的 `pc-game/` Unity 工程中按 `unity/README.md` 导入组件。游戏流程、音乐与 UI 由 A 决定；此处不建立另一个 Unity 游戏工程。
- B 用 `docs/protocol_v1.md` 和 `docs/B4_ble_transport_v1.md` 对齐 UUID、20 字节帧、ACK、状态与时间戳。此目录不包含 B 的固件实现。
- C 通过 `docs/team_interfaces.md` 和 `docs/controller_api.md` 获取数据与窗口重置信号。动作识别、评分和量程决策由 C 负责。
- E 可引用 `docs/import_validation_2026-11-07.md`；模拟通过不代替实机或全项目验收。
- 本目录的协议文档是 D 实现的联调基线。总项目 `docs/protocol/` 和 `shared/protocol/` 中的公共规范，后续由各方协调后统一，避免合并时出现两份相互冲突的权威版本。

HELLO 序号边界、ACK detail 码表、P99/丢包判据和 range_profile 枚举的讨论尚未作为本次上传的协议修订；本次只导入当前实现与说明，不将讨论结论冒充各方已签署的契约。

## 来源与验证边界

代码来源为 D 独立仓库提交 `f85f17d` 的当前工作目录文件。本次仅上传代码、测试、示例配置以及必要的接口与集成说明；Word 方案、历史测试输出/指标文件、本机日志、缓存、凭据、临时预览和其他分工附件不在上传范围。

本次导入的复测记录见 `docs/import_validation_2026-11-07.md`。这些检查覆盖模拟 BLE 与本机 TCP，不代表已运行真实手表、无线链路或 Unity Editor 验收。
