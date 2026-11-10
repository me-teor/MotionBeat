# MotionBeat 测试计划

状态：自动化部分已执行，真机用例部分完成

## 用例矩阵

PRD 五项必达功能对应的用例。状态含义：
**自动化**＝每次 CI / 本地可复现；**真机**＝需要黄山派板子；**待补**＝尚无用例。

| PRD 条目 | 用例 | 类型 | 位置 | 状态 |
|---|---|---|---|---|
| 单设备动作采集 | IMU 采样率与帧完整性 | 真机 | `tools/board-test/mb_parse.py` + `mb_gesture_capture.py` | 已执行：50 Hz、89/89 CRC 通过、seq↔t 严格 20 ms |
| 单设备动作采集 | 启动自检 `[MB-ST]` | 真机 | 固件 `mb_proto.c` 内建自检 | 已执行：全部 PASS |
| BLE 数据传输 | 广播与设备发现 | 真机 | `python -m bridge scan` | 已执行：`MotionBeat-0E3E` |
| BLE 数据传输 | 连接 / HELLO / CONFIG→ACK / STATUS | 真机 | `python -m bridge listen` | 已执行：ACK OK、STATUS 1 Hz |
| BLE 数据传输 | 50 Hz 连续数据流 | 真机 | `tools/board-test/mb_gesture_capture.py` | 已执行：10 s 500 帧、零丢帧 |
| BLE 数据传输 | 协议字节一致性 | 自动化 | `pc-bridge/tests/test_protocol.py` | 已执行：11 组向量 + 黄金帧 |
| 音乐节奏评分 | 判定窗口边界 | 自动化 | `pc-game/Assets/MotionBeat/Tests/Editor/RhythmCases.cs` | 已执行：120/220/350 边界全过 |
| 音乐节奏评分 | 长音（旋转）判定 | 自动化 | `Test/Editor/LongNoteCases.cs` | 已执行：29 例 |
| 音乐节奏评分 | 手势识别准确率 | 真机 | `replay_tool --annotations` | 已执行：40 次动作 34/40 |
| 游戏开始/暂停/结束 | 流程与状态机 | 自动化 | `Tests/Editor/FlowCases.cs` | 已执行 |
| 游戏开始/暂停/结束 | 完整局内流程 | 自动化 | `Tests/PlayMode/WorkflowPlayTests.cs` | 已执行 9/10（1 例为帧抖动） |
| PC 端动作反馈 | 设备数据驱动 UI | 真机 | — | **待补**：`Adapters/` 未实现，游戏仍用 MockRoomService |

## 非功能用例

| 用例 | 类型 | 状态 |
|---|---|---|
| 断线重连与成员恢复 | 自动化 `pc-bridge/tests/test_runtime.py` | 已执行 |
| 时间同步质量 | 真机 `bridge listen` | 已执行：quality=GOOD、RTT 30 ms |
| 多设备并行 | 模拟 `pc-bridge/tools/communication_smoke.py` | 已执行（模拟）；真机待补（仅一块板） |
| 长时间运行 | 真机 | 待补 |
| 坐标系配置正确性 | 真机 | 已执行：`coord_wrist_left_real_hw.json` |

## 执行入口

```bash
# 自动化
ctest --test-dir build --output-on-failure
MOTIONBEAT_REPLAY_TOOL=$PWD/build/replay_tool pytest algorithms/tests -q
(cd pc-bridge && python -m pytest tests -q)
(cd pc-game && Tools/run-unity.sh edittests && Tools/run-unity.sh playtests)
dotnet run --project pc-game/Tools/CoreChecks/CoreChecks.csproj

# 真机
python3 tools/board-test/mb_gesture_capture.py --out /tmp/gesture
python -m bridge listen --configure --sample-hz 50
```

## 记录格式

每次真机执行记录：固件 commit、SDK 版本、板卡型号、佩戴方向、
测试步骤、预期结果与实际结果、原始数据路径。

## Part E：音乐谱面专项

- [谱面生成验收计划与本地记录](part-e-beatmap.md)
- 自动化谱面测试已执行；真实设备、游戏加载与玩家体验仍待联调，不改变上述硬件测试状态。
