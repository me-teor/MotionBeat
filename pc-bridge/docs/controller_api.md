# Unity 与通信桥接接口

本接口属于 D 分工：连接和传输位于 Python，房间成员状态位于交给 A 集成的 C# RoomModel，游戏阶段和音乐播放由 A 决定。具体职责见 `team_interfaces.md`。

## 启动与连接

```powershell
python -m bridge serve --simulate
```

真实设备模式去掉 `--simulate`，并先安装 `python -m pip install -e ".[ble]"`。配置示例：

```powershell
python -m bridge serve --config config.example.json --simulate
```

默认只监听 `127.0.0.1:17890`，只允许一个控制客户端。第二个客户端收到 BUSY 后关闭。端口占用会明确失败。`--duration 10` 可限定运行时长，`--port 0` 可为测试选择空闲端口。虚拟手表不需要 Bleak。

## 消息格式

UTF-8 JSON，每条消息以 LF 结束，包括 LF 的整行最多 16384 字节。TCP 接收必须按行累计，支持半包和多条粘包。拒绝错误 UTF-8、NaN、重复 JSON 键、非对象和过长行。

```json
{"v":1,"kind":"request","id":"r1","method":"controller.attach","params":{"controller_id":"unity-session-unique-id"}}
{"v":1,"kind":"response","id":"r1","stage":"accepted"}
{"v":1,"kind":"response","id":"r1","stage":"result","ok":true,"result":{"controller_id":"unity-session-unique-id","devices":[]}}
```

失败 result 使用 `ok:false,error:{code,message}`。accepted 表示排队接收，result 才是最终结果。请求默认 5 s 截止，最多 32 条并发请求；每连接缓存最近 64 条请求，重复相同 id/内容不重新执行，不同内容重用 id 返回 ID_REUSED。超长行和非法 JSON 关闭连接以避免错误流继续执行。

连接后先 `controller.attach`，再提交 `state.snapshot`。在完整快照提交前，桥接不转发计分输入，手表操作返回 BUSY。客户端重接使用相同 controller_id 和更高 revision，设备同步为快照给出的状态。新 Unity 进程使用新 controller_id，视为新房间，不续播旧局。

## 请求表

| method | params | result |
| --- | --- | --- |
| controller.attach | controller_id string，1..64 字符 | 当前设备列表；启用前仍需快照 |
| clock.sync | client_t1，客户端单调毫秒 | client_t1、server_t2、server_t3；接收方补 t4 |
| scan.start | seconds，可省略 | devices[]；同时发布 device.found |
| scan.stop | 无 | stopped=true，停止手动扫描；不取消后台重连 |
| device.connect | discovery_id | 稳定 device_id、connection_gen、同步信息等 |
| device.list | 无 | devices[]，含状态与计数 |
| device.disconnect | device_id | 手动关闭，不自动重连 |
| device.configure | device_id、sample_hz、mode、range_profile | configured=true；设备拒绝则错误 |
| device.set_state | device_id、round_id、play_epoch、state、stream bool、player_id | 等待业务 ACK 和匹配 STATUS 后 state_applied=true |
| state.snapshot | revision、game、players[] | revision、applied、errors[] |
| device.feedback | device_id、round_id、play_epoch、feedback_id、grade、score | 定向发送，不计算分数 |
| op.result | operation_id、result、round_id、play_epoch | 返回手表操作裁决，不接收第二次裁决 |

device_id 为 16 位十六进制字符串。mode 为 RAW_IMU/STOPPED/ACTION_EVENTS；state 为 LOBBY/READY/PLAYING/PAUSED/RESULT；grade 为 MISS/GOOD/GREAT/PERFECT。枚举也接受协议中的整数值。sample_hz 为 1..65535；player_id、play_epoch、feedback_id、score 为 uint16，round_id 为 uint32。

`device.set_state` 是准备阶段的底层接口；常规游戏状态变化使用完整快照，让恢复时有同一份权威状态。桥接不会根据设备状态自主开局。

## 完整快照

```json
{
  "revision": 3,
  "game": {"round_id": 1, "play_epoch": 0, "state": "PLAYING"},
  "players": [
    {"device_id":"0000000000000001","player_id":1,"joined":true,
     "ready":true,"connected":true,"participation":"ACTIVE"}
  ]
}
```

revision 单调增加，旧版本拒绝。玩家标识和设备标识必须唯一；players 只包含当前 joined 成员。participation 为 ACTIVE、WAITING、OFFLINE、LEFT。只有 PLAYING + joined + ACTIVE 才允许 stream。设备仍须真实在线、时间同步有效、ACK/STATUS 确认成功，样本才能转发。

快照对离线设备缓存目标状态，对在线设备仅更新有变化的状态，不因某个人退出重复打断其他人的相同状态。返回 applied=false 表示部分设备未确认，A 不能据此承诺全部玩家已开局，应根据设备状态移除故障成员、重新提交或取消准备。

## 事件与 C 的数据入口

| name | data 重点字段 | 用途 |
| --- | --- | --- |
| bridge.hello | simulated、server_ms | 环境提示 |
| device.found | discovery_id、address、name、rssi | A 显示设备列表 |
| device.ready | device_id、boot_id、connection_gen、sync、recovered、offline_duration_ms | 设备完成配置/同步/状态确认 |
| device.offline | device_id、connection_gen、reason | 仅该玩家离线 |
| device.closed | device_id、reason | 手动关闭或恢复窗口过期 |
| device.sync / device.degraded | 同步质量或 reason | 时间质量与重置提示 |
| data.gap | device_id、reason | 通知 C 清空轨迹窗口 |
| player.op | operation_id、device_id、seq、connection_gen、op、round_id、play_epoch | 提交 Unity 房间裁决 |
| imu.sample | device_id、player_id、connection_gen、seq、device_ms、pc_ms、received_pc_ms、acc_mg[3]、gyro_dps[3] | 带时间和身份的采样，交 C 识别 |
| action.event | 上述身份时间字段，另含 round_id、play_epoch、event_id、action、confidence | 板端动作扩展接口，confidence 为 0..100 |

原始样本的 pc_ms 是采样时刻，不是收到时刻。Unity 再转换到自身单调时钟和 A 的音乐锚点，检查有效阶段。C# RoomModel 会拒绝旧连接、旧阶段、过期/未来样本、暂停输入及重复动作事件。D 不执行动作识别或谱面匹配。

手表 PLAYER_OP 重复包只发布一次 player.op；已有裁决则重发原 ACK。Unity 应尽快 `op.result`，目标一个主线程帧内处理；750 ms 没有结果则返回 BUSY，不假定游戏操作成功。对 START/PAUSE/RESUME，OK 表示房间接受并转交 A 的控制请求，实际音乐状态由 A 调用提交接口确认。

## 时钟与恢复

设备初始测 5 次四时间戳，选择低 RTT 有效样本，每 10 s 重测；PC 时钟和设备 uint32 时钟不要求起点相同。C# 再对桥接执行本地四时间戳，所有转换均使用单调时间。同步仅为估计，不能代替真实同步误差测量。

断连立即停止该设备路由并更新连接代次；按 1/2/4/8/8 s 加抖动重试，总窗口默认 30 s。恢复必须重新读取身份、订阅、配置、同步，并确认最新状态。恢复窗口过期后清除旧流目标，后续手动接入不自动恢复旧局参赛资格。设备 boot_id 改变重建时间/序号窗口。

TCP 断开时立即关闭输入路由，向手表同步停止 stream；C# 本地同时关闭输入门并通知 A 冻结游戏。重接后等待完整快照，默认保持暂停，不自动续播。

## 虚拟故障接口

仅 `serve --simulate` 提供：`sim.power(device_id,on,reboot)`、`sim.press(device_id,op)`、`sim.drop_acks(device_id,count)`、`sim.inspect(device_id)`。真实 BLE 模式没有这些接口。它们用于 D 的链路验收，不实现游戏内容。

## 技术依据

Python TCP 使用官方 [asyncio Streams](https://docs.python.org/3/library/asyncio-stream.html) 的异步收发与 drain。底层 BLE 接口参考 `ble_setup.md`。协议字段以 `protocol_v1.md` 为准。
