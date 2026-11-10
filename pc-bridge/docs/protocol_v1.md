# MotionBeat BLE 协议 v1

本规范与仓库中的通信实现方案对应。已实现编解码、多设备收发、业务 ACK/重发、时间同步与上行操作去重。Unity 房间成员组件裁决加入/准备/退出，游戏控制请求交 A 决定。数值布局是 B 与 D 的联调基线，实机调整时双方同步更新文档、代码和黄金帧。

**B4 发送规则已冻结：手表主动单帧 Notify；PC 下行 Write with response；按 ATT MTU 23 兼容；每次特征值固定 20 字节、不聚合。** 具体时序与责任见 [给 B4 的发送规则](B4_ble_transport_v1.md)，B4 无须等待大 MTU 或聚合选择。

## GATT 与身份

本版固定使用以下自定义 UUID；变更需 D 同步更新 PC 与 B 的接口版本：

| 标识 | UUID | 属性 |
| --- | --- | --- |
| Service | `7d2c1000-4b65-4d42-8c10-48b5c93a0100` | 自定义服务 |
| TX | `7d2c1001-4b65-4d42-8c10-48b5c93a0100` | 设备上行 Notify |
| RX | `7d2c1002-4b65-4d42-8c10-48b5c93a0100` | 设备下行 Write with response |
| INFO | `7d2c1003-4b65-4d42-8c10-48b5c93a0100` | Read，一条完整 HELLO 帧 |

首次扫描先使用临时 `discovery_id` 引用扫描对象；连接并读取 INFO 后才获得稳定 `device_id`。`device_id` 是 8 个原始字节，按原顺序显示为 16 位十六进制字符串，不按整数倒序。`boot_id` 重启更新。连接代次由 PC 维护，不占用帧字节。

## 帧头

固定 20 字节，小端序，不做应用层分片。头 8 字节，载荷 12 字节。

| 偏移 | 大小 | 字段 | 规则 |
| --- | --- | --- | --- |
| 0 | 1 | ver_type | 高 4 位版本 1，低 4 位类型 |
| 1 | 1 | flags | bit0=ACK_REQUIRED，其余为 0 |
| 2 | 2 | seq | uint16，发送方向独立递增并回绕 |
| 4 | 4 | tick_ms | uint32 单调毫秒；IMU 是采样时刻，动作是发生时刻 |
| 8 | 12 | payload | 消息载荷，预留字节必须为 0 |

Python 帧格式为 `<BBHI12s`。ACK 不得设置 ACK_REQUIRED。固定帧无需长度字段或额外 CRC。拒绝错误长度、未知主版本、未知类型、预留标志位、非法枚举及非零预留字节。

## 消息载荷

下面偏移均相对于 payload。`u8/u16/u32` 为无符号整数，`i16` 为有符号整数；字段范围由位宽决定，另有说明的除外。

| 类型 | 编号 | 12 字节载荷布局 |
| --- | --- | --- |
| HELLO | 0x0 | 0 device_id[8]；8 boot_id u32 |
| IMU_SAMPLE | 0x1 | 0 ax i16；2 ay i16；4 az i16；6 gx i16；8 gy i16；10 gz i16 |
| ACTION_EVENT | 0x2 | 0 round_id u32；4 play_epoch u16；6 event_id u16；8 action u8；9 confidence u8；10..11 预留 |
| PLAYER_OP | 0x3 | 0 round_id u32；4 play_epoch u16；6 op u8；7..11 预留 |
| SET_STATE | 0x4 | 0 round_id u32；4 play_epoch u16；6 state u8；7 stream u8；8 player_id u16；10..11 预留 |
| FEEDBACK | 0x5 | 0 round_id u32；4 play_epoch u16；6 feedback_id u16；8 grade u8；9 score u16；11 预留 |
| ACK | 0x6 | 0 ack_seq u16；2 result u8；3 detail u8；4 round_id u32；8 play_epoch u16；10..11 预留 |
| SYNC_REQ | 0x7 | 0 sync_id u16；2 pc_t1 u32；6..11 预留 |
| SYNC_RESP | 0x8 | 0 sync_id u16；2 pc_t1 u32；6 dev_t2 u32；10..11 预留 |
| STATUS | 0x9 | 0 round_id u32；4 play_epoch u16；6 state u8；7 stream u8；8 error u16；10..11 预留 |
| CONFIG | 0xA | 0 sample_hz u16；2 mode u8；3 range_profile u8；4..11 预留 |

加速度单位 mg；陀螺仪整数单位 0.1°/s。例如线上 `123` 表示 `12.3°/s`。Python 的 `gyro_deci_dps` 保留原始整数，`gyro_dps` 返回物理数值。`from_physical` 拒绝不能用 0.1 精确表示的输入，不静默舍入。轴向、佩戴方向及硬件量程仍需 B/C 确认。

CONFIG 的 `sample_hz` 合法范围是 10..200（固件 `MB_SAMPLE_HZ_MIN`/`MB_SAMPLE_HZ_MAX`），超出范围设备回 `BAD_PAYLOAD`；PC 侧 `protocol.SAMPLE_HZ_RANGE` 与 `BridgeConfig` 同步在同范围拒收，不再把必定失败的 CONFIG 发上链路。


`stream` 线上仅允许 0/1，Python 消息使用严格的 bool。`confidence` 为 0..100。JOIN 必须使用 round_id=0、play_epoch=0。SET_STATE 的 player_id=0 可表示尚未分配；是否允许某个状态或操作由 RoomManager 判定，不在 codec 内硬编码。

## 枚举

| 字段 | 定义 |
| --- | --- |
| action | 1 UP；2 DOWN；3 LEFT；4 RIGHT；5 UP_LEFT；6 UP_RIGHT；7 DOWN_LEFT；8 DOWN_RIGHT；9 CIRCLE_CW；10 CIRCLE_CCW |
| op | 1 JOIN；2 READY；3 UNREADY；4 START；5 PAUSE；6 RESUME；7 LEAVE |
| state | 0 LOBBY；1 READY；2 PLAYING；3 PAUSED；4 RESULT |
| grade | 0 MISS；1 GOOD；2 GREAT；3 PERFECT |
| result | 0 OK；1 BAD_STATE；2 BAD_PAYLOAD；3 UNSUPPORTED；4 STALE_CONTEXT；5 BUSY |
| mode | 0 STOPPED；1 RAW_IMU；2 ACTION_EVENTS |

`detail` 和 `error` 为保留的诊断数字，0 表示无附加信息。具体诊断编号在真实连接模块实现时补充。

## 可靠消息与时间语义

`make_frame` 默认给 CONFIG、SET_STATE、PLAYER_OP、FEEDBACK 设置 ACK_REQUIRED；其他消息默认不设置。codec 只表达标志，不发送 ACK、不重试、不自动递增序号。

DeviceSession 已实现：300 ms 超时，最多重发 2 次，重发保持原始帧不变；GATT 写成功与业务执行成功分开处理。板端须缓存最近 64 个已执行请求结果，重复请求只回原 ACK，重建连接时清空缓存。ACK 不等待 ACK。

**ACK 方向（v1 现状）**：ACK 只用于「设备 → PC」，即设备确认 PC 下发的 CONFIG / SET_STATE / PLAYER_OP / FEEDBACK。反向的「PC → 设备」ACK 在 PC 侧已有实现（`DeviceSession.reply`，可越过正在等待下行 ACK 的业务锁），但**当前固件没有任何需要 PC 确认的上行消息**：`mb_proto.c` 的上行帧只有 HELLO / IMU_SAMPLE / ACTION_EVENT / STATUS / ACK / SYNC_RESP，全部 `flags=0`；PLAYER_OP 上行尚未实现，且固件把下行 ACK 归类为 `MB_PARSE_NOT_FOR_US` 静默丢弃。

因此这条反向路径目前不会被触发。实现手表按键上报时，必须同时改造固件的 ACK 接收与重传，不能只改 PC 侧。

`serve` 对上行 PLAYER_OP 去重并发布给 Unity，由 Unity `op.result` 返回裁决；超时则 BUSY。（此路径待手表按键上报实现后才会真正使用，当前固件不发 PLAYER_OP。）重复帧返回已缓存的原 ACK，不重复触发游戏操作。`listen` 只是诊断，仍不会替 RoomManager 成功确认玩家操作。

同步时 SYNC_REQ 的头 tick 与 pc_t1 必须是同一次采集的 t1 低 32 位；SYNC_RESP 载荷的 dev_t2 为设备接收时刻，头 tick 为设备响应发送时刻 t3；PC 在通知入口记录 t4。time_sync 模块负责展开 uint32、估计偏移及报告质量。设备重启或连接代次变化时重建时间与序号历史。

原始数据和 STATUS 不补发，全部上行帧共用一个发送序号；不要分别为 IMU 和 ACK 维护序号。PC 在完整通知流上计算缺口，再按消息优先级分发。STATUS 默认每秒发送，SET_STATE 执行后立即发送一条匹配状态；只有业务 ACK 和 STATUS 都匹配，PC 才恢复数据路由。

## 黄金帧

完整 IMU_SAMPLE：seq=42、tick=1000、acc_mg=[100,-200,1000]、gyro_dps=[0,12.3,-4.5]。

```text
11 00 2A 00 E8 03 00 00
64 00 38 FF E8 03 00 00 7B 00 D3 FF
```

测试文件 `tests/test_protocol.py` 中还提供全部 11 种消息的独立载荷字节向量。B 应先用这些向量确认大小端、负数、预留字节、时间戳和单位，再上传真实 IMU。

## 实现与验收范围

上述通信、序号窗口、时间展开、上行操作去重、房间成员适配、Unity TCP 和恢复均有软件实现与模拟测试。真实固件、硬件量程/轴向、真实同步误差、蓝牙稳定连接上限及 Unity Editor 验收仍待对应队友联调。D 不实现 B 的驱动、C 的识别/评分或 A 的音乐游戏流程。诊断入口见 `ble_setup.md`，控制 API 见 `controller_api.md`。
