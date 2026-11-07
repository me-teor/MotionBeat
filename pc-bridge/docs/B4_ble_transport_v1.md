# 给 B4 的 BLE 发送规则

状态：D 分工首版接口决策已冻结，B4 按本页开发，无须等待 MTU 或聚合方案的进一步选择。本文补齐协议交接，保持现有 20 字节 v1 编解码兼容。SDK 调用与板端任务组织由 B 实现，接口规则由 D 维护。

冻结日期：2026年10月31日。负责人角色：D。适用版本：MotionBeat BLE 应用协议 v1。

## 四项决定

| 项目 | v1 冻结决定 | B4 直接实现的行为 |
| --- | --- | --- |
| 谁发起数据传输 | 手表主动推送，PC 不轮询 IMU | PC 订阅 TX 后，手表按 stream 和采样配置发送 |
| 使用什么 GATT 操作 | 上行 TX=Notify；下行 RX=Write with response | 不用 Write Without Response 上传样本；RX 必须支持普通 Write |
| MTU 与单次字节数 | 按 ATT MTU 23 的兼容基线开发；应用数据固定 20 字节 | 不要求协商到 247，不等待大 MTU；即使实际更大也仍发送 20 字节 |
| 是否多帧聚合 | 不聚合，不分片；一次 Notify 恰好一帧 | 禁止把 2/4 帧拼成 40/80 字节提交给 v1 PC |

PC 是 Central/GATT Client，手表是 Peripheral/GATT Server。Notify 是服务器向客户端上报，Write Without Response 是客户端向服务器写入，二者不是同一方向上的替代方案。

## 服务与特征

| 名称 | UUID | 属性与长度 |
| --- | --- | --- |
| Service | 7d2c1000-4b65-4d42-8c10-48b5c93a0100 | 广播此服务 |
| TX | 7d2c1001-4b65-4d42-8c10-48b5c93a0100 | Notify；每次特征值 20 字节；提供 Notify 的 CCCD |
| RX | 7d2c1002-4b65-4d42-8c10-48b5c93a0100 | Write with response；每次写入 20 字节 |
| INFO | 7d2c1003-4b65-4d42-8c10-48b5c93a0100 | Read；返回一条 20 字节 HELLO |

20 字节是应用特征值的长度，不包含 ATT/L2CAP/链路层头部，也不适用于 CCCD 本身。PC 的 start_notify 负责开启订阅，B4 处理 CCCD 使能与关闭；未订阅或已断连时不发送 TX 通知。

## MTU 的执行口径

v1 不主动追求大 MTU，23 是必须可运行的基线，不是要求 PC 强制覆盖操作系统协商结果。如果所选 SDK 需要显式填写首版 MTU 配置，按 23 实现；若协议栈自动协商出更大值，仍使用相同的 20 字节应用帧，不改变格式或发送长度。

普通单值 Notify 的可用特征值长度为 ATT_MTU−3：23 对应 20 字节。协商到 247 时能力可以更大，但不授权 v1 发送 80 字节。PC 当前没有通用分片或聚合解包器，非 20 字节通知会被拒绝。

Windows/Bleak 的 MTU 由协议栈处理；B4 不需要等 D 增加一个强制 request_mtu(247) 调用。当前业务也不依赖 DLE、2M PHY 或指定连接间隔才能进入功能联调，这些参数的性能调优另行实测，不作为 B4 开工前置条件。

## 发送时序

1. 手表广播指定 Service；PC 连接、订阅 TX，再读 INFO。默认 stream=0。
2. PC 写 CONFIG，B4 配置采样率/模式，TX 返回业务 ACK；CONFIG 不代表开始游戏。
3. PC 写 SYNC_REQ，B4 记录接收时刻 t2，通过单帧 TX Notify 返回 SYNC_RESP，头 tick 取实际响应发送时刻 t3。
4. PC 写 SET_STATE。B4 应用状态后发业务 ACK，再立即 Notify 一条匹配 STATUS。
5. stream=1 且模式 RAW_IMU 时，每个新样本封装为一帧 20 字节 IMU_SAMPLE，尽快 Notify，不等 PC 每帧请求，也不等凑满四帧。
6. stream=0 时停止 IMU 上报；保持 STATUS 每秒一次。订阅关闭/断连时关闭流并丢弃待发旧采样。
7. 重连后重新订阅、握手、配置、同步和设置状态，不补发掉线期间的 IMU。

所有字段、小端序、采样单位、动作枚举和黄金帧继续使用 `protocol_v1.md`。所有上行消息共用一个序号空间，重发可靠消息保持原 seq/时间戳/内容。时间戳取采样或事件发生时刻，不能为了发送方便改成出队时刻。

IMU_SAMPLE 不做应用层逐帧 ACK 或补发；CONFIG/SET_STATE/FEEDBACK 等可靠操作按既有规则进行业务 ACK 和去重。Notify 没有 ATT confirmation，不等于可以省略这些业务确认。B4 的采样回调不得阻塞等待 PC ACK，发送资源忙时由 B 的有界缓冲处理，避免积压旧动作。

## 为什么本版不聚合四帧

在确实达到 50 Hz 的条件下，每 20 ms 产生一帧。四帧分别在 0/20/40/60 ms 产生，等待第四帧后一起发，会额外增加最早一帧约 60 ms、平均约 30 ms 的缓存等待。IMU Notify 的平均次数虽可从 50/s 降到 12.5/s，但有效数据量仍为约 1000 B/s，且这不是无线物理包数量保证。

本版选择减少缓存等待、兼容默认 MTU，优先完成节奏游戏的实时链路。50 次 Notify/s 能否在目标蓝牙适配器上稳定达到，仍须实机验收；模拟测试不证明无线吞吐。如果实测需要聚合，D 会同步定义协议版本/能力协商、最大等待时间、每帧时间戳和 PC 解包方式，B4 不单方面把 v1 改成 80 字节。

## B4 的首轮交付与 D 的对应验收

- B4 先提供广播、TX Notify、RX Write、INFO HELLO 和固定 IMU 测试帧；D 的 listen 工具可立即接收。
- 再补 CONFIG/ACK、四时间戳和 SET_STATE/STATUS，供完整 serve 模式接入。
- D 检查每次通知为 20 字节、未依赖 247、读一次 INFO 后由通知持续收数、控制写入 response=True、聚合帧被明确拒绝。
- B4 无须实现 PC BLE Client、Unity、房间或评分；D 不编写 B 的 SDK/驱动代码。

本轮 D 侧 94 项自动化测试通过。新增 MTU 23/247 场景使用模拟属性，验证的是固定 20 字节与非聚合约束，不代表真实协议栈的 MTU 协商已验收。真实协商结果由 B/D 联调记录，不能据此改变 v1 包长。

## 规格依据

- [Bluetooth GATT 规范](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/Core-62/out/en/host/generic-attribute-profile--gatt-.html)：LE 默认 ATT MTU 为 23，MTU 与特征写入约束。
- [Bluetooth LE Primer](https://www.bluetooth.com/bluetooth-le-primer/)：Notify 的服务器主动上报方向，以及 Write Command 的客户端写入方向。
- [BleakClient 官方文档](https://bleak.readthedocs.io/en/latest/api/client.html)：MTU 协商由 Bleak/系统协议栈处理，PC 显式使用 response=True 写入。

本页数值为 D 的项目接口选择，硬件性能另测。协议字节定义优先使用本页链接的 v1 文档；若传输方式表述冲突，以本页冻结的单帧 Notify 规则为准。
