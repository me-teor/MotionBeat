# BLE 单设备联调说明

当前诊断命令提供扫描、单设备连接、GATT/INFO、通知、业务 ACK 和清理。另有 `serve` 运行多设备管理、四时间戳、TCP 和自动重连。自动化测试使用模拟 BLE，实际无线环境尚未验收。

## 与 B 约定的最低固件能力

B4 先读 [已冻结的 BLE 发送规则](B4_ble_transport_v1.md)：主动 Notify 推送，MTU 23 兼容，每次 20 字节，不聚合；PC 控制使用 Write with response。

1. 广播 `protocol_v1.md` 中的 Service UUID；PC 不按广播名识别设备。
2. TX 支持 Notify，RX 支持 Write with response，INFO 支持 Read，且都属于指定服务。
3. INFO 返回一条合法 20 字节 HELLO 帧，含稳定 8 字节设备标识和开机标识。
4. TX 上传完整 20 字节帧；可以先上传固定 IMU 示例或每秒 STATUS。
5. RX 收到 CONFIG 后执行配置，并通过 TX 返回 ACK。ACK 的 ack_seq 必须等于收到的 CONFIG 帧 seq。配置不支持时返回 UNSUPPORTED。
6. 同一个命令的重发保持字节不变，B 要去重，不能重复触发副作用。GATT 写响应不替代应用层 ACK。
7. 为完整 `serve` 模式实现 SYNC_REQ/SYNC_RESP 四时间戳；收到 SET_STATE 后应用状态、发业务 ACK，再立即上报匹配 STATUS。每秒 STATUS 在暂停时仍应继续。

## 运行

```powershell
python -m pip install -e ".[ble]"
python -m bridge scan --scan-seconds 5
python -m bridge listen --address "替换为扫描结果中的地址" --seconds 10
python -m bridge listen --address "替换为扫描结果中的地址" --configure --sample-hz 50 --seconds 10
```

可选依赖范围暂为 `bleak>=1.0,<4`，仅依赖公开接口。完成目标 PC 实机验证后再锁定精确版本与蓝牙驱动环境，不将模拟通过视为版本兼容性认证。

扫描结果的 address 仅用于 CLI 选择，内部始终使用当次扫描得到的 BLEDevice 连接。`listen` 停止扫描后只连接一台；`serve` 串行接入多台并独立收发。临时 discovery_id 不跨扫描或进程复用。

`listen` 的时长从握手及可选配置完成后开始计算。默认不写 CONFIG；加 `--configure` 发送 50 Hz 原始模式配置，可用 `--sample-hz` 调整。该命令不创建玩家、不开局、不改变 stream 状态，是否立刻出现 IMU 取决于固件当前采样和流开关。若仅有 STATUS，先用 B 的测试固件核对通知链路。

## 会话行为

- 连接、订阅、INFO 读取、每次 GATT 写和清理操作默认各超时 5 s。
- 默认业务 ACK 超时 300 ms，最多重发 2 次，总计最多写 3 次。重发同一序号、时间戳和载荷；每条新命令分配新的 uint16 序号。
- 每设备一次只发送一条可靠命令；ACK 在通知入口直接匹配，不受普通接收队列拥塞阻塞。
- SET_STATE、FEEDBACK 的成功 ACK 还必须匹配 round_id/play_epoch。设备拒绝命令时立即报告，不继续重试。
- 非法通知丢弃并增加 invalid_frames。IMU/动作队列默认 128 条，满时丢最旧数据并增加 dropped_frames；控制事件使用独立有界队列，满时明确关闭链路，不静默丢玩家操作。
- 断连立即停止接受回调、清空队列并结束接收/ACK 等待。DeviceSession 只能使用一次；`serve` 的 DeviceManager 自动创建新会话并在 30 s 窗口恢复，`listen` 不自动重连。
- `listen` 中 LINK_VERIFIED 只代表身份与协议握手。`serve` 还会完成时间同步、状态确认后发布 device.ready。
- `listen` 中 PLAYER_OP 只输出供观察。`serve` 中由 Unity 房间组件裁决后返回 ACK；开始/暂停/继续请求交给 A 决定实际游戏流程。

## 常见结果

| 输出 | 含义及下一步 |
| --- | --- |
| count=0 | 未找到广播指定服务的设备；核对电源、广播、UUID 和是否已被其他程序连接。 |
| BLE dependencies unavailable | 用运行程序的同一个 Python 执行安装命令。 |
| missing or incompatible characteristic | 固件服务、特征 UUID 或属性不符。 |
| INFO must contain a HELLO frame | INFO 读值不是协议约定的身份帧。 |
| no application ACK | 设备未发送匹配 ACK，或协议/序号不一致；核对 B 的 RX/TX 日志。 |
| device rejected | 固件明确拒绝该配置；核对 result、detail 和采样能力。 |
| invalid_frames 持续增加 | 检查 20 字节长度、版本、大小端、枚举和预留字节。 |

Windows 联调使用普通终端直接启动 Python；先关闭其他连接同一手表的调试软件。蓝牙配对权限策略和真实适配器多人能力仍须 B/D 在目标机验证。时间估计已有软件实现，不等于实测同步误差保证。

## 公开 API 依据

- [BleakScanner 官方文档](https://bleak.readthedocs.io/en/stable/api/scanner.html)：服务 UUID 过滤、异步扫描上下文与广播回调。
- [BleakClient 官方文档](https://bleak.readthedocs.io/en/stable/api/client.html)：传入 BLEDevice、断连回调、通知、属性读写和明确指定 response。

参考日期：2026年10月17日。具体目标机能力仍须实测。
