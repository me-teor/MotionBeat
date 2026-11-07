# tick_ms、boot_id 与 Stream 行为说明

## tick_ms

### 打点时刻
`tick_ms` 在**读取传感器之前**取值（`firmware/src/main.c:131` mb_now_ms()），语义是"本次采样发生的时刻"，不是 BLE 发送时刻或 ACK 时刻。

### 时间源
基于 RT-Thread 的 `rt_tick_get()`，通过 `RT_TICK_PER_SECOND` 折算为毫秒：
- `RT_TICK_PER_SECOND == 1000` 时直接等于 tick 值（零开销）
- 其他频率时做 `(uint64_t)tick * 1000 / hz` 整数除法

### 精度
- 分辨率 = 1 tick = 1 ms（当前配置 RT_TICK_PER_SECOND=1000）
- 单调递增，不回退
- **uint32 溢出**：约 49.7 天后回绕到 0。C 侧需处理回绕（差值计算用 `(t2 - t1) & 0xFFFFFFFF`）

### 与 NTP 式时钟同步的关系
PC 端通过 HELLO/SYNC 帧对账得到 θ（板端时钟偏移），绝对误差上界 ±15 ms（≈ 连接间隔的一半）。详见 `docs/04` R10。

## boot_id

### 生成规则
存储在 BLE NVDS（非易失 KVDB），key = `"MB_BOOT_CNT"`。每次 `mb_proto_on_ble_ready()` 被调用时：
1. 从 NVDS 读取计数器 cnt
2. cnt++ （首次启动 cnt=1）
3. 写回 NVDS
4. g_boot_id = cnt

### 重启检测
boot_id 是**持久递增计数器**，不是时间戳。只要 NVDS 写入成功，同一块板子的 boot_id 严格单调递增，PC 可通过比较 boot_id 判断设备是否重启过。

### 异常退化
NVDS 写入失败时，boot_id 退化为 `0x80000000 | rt_tick_get()`：
- 最高位置 1 标记"不可靠"
- 仅在本次上电内唯一，重启后可能重复
- 串口会打印 `"boot counter write FAILED"`

### INFO read 中的 boot_id
HELLO/INFO 帧携带当前 boot_id。PC 重连时应重新读取 INFO 检查 boot_id 是否变化。

## Stream 开启与 IMU 初始化时序

### 启动顺序
```
main() → mb_sensors_init()     // I2C 初始化、打开 acce/gyro 设备、设 ODR/range
       → mb_proto_init()       // 协议栈初始化、g_boot_id=0（暂置）
       → BLE 核就绪回调
         → mb_proto_on_ble_ready()  // NVDS 读写 boot_id、解析 device_id
         → GATT 注册 + 广播开始
```

### Stream 触发条件
IMU 帧仅在以下三个条件**同时满足**时发送（`mb_proto.c:679`）：
1. `g_ctx.stream == 1`（收到 SET_STATE stream=1）
2. `g_ctx.mode == MB_MODE_RAW_IMU`（CONFIG 设为 RAW_IMU 模式）
3. `mb_ble_subscribed()`（BLE 客户端已 subscribe TX notify）

### 前 20 帧行为
- 固件**不丢弃任何帧**，seq 从 0 开始连续递增
- 上电后传感器立即开始采样（ODR=104Hz），但 stream=0 时不发送
- SET_STATE stream=1 后的第一帧 seq 取决于此前是否有过 STATUS/ACK 等上行帧占用序号
- 滤波器收敛：LSM6DSL 数字低通滤波器在上电后 ~20ms 内稳定（datasheet Table 15），远早于 BLE 连接建立时间。**实际上不存在"未收敛帧"**——等 PC 连上 BLE 并发 SET_STATE 时，滤波器早已稳定

### 相同 boot_id 重连
如果 PC 断开 BLE 后重连，boot_id **不变**（同一次上电）。PC 应：
1. 重新读 INFO 确认 boot_id
2. 若 boot_id 相同 → 续接上次 seq（或重置，取决于 C 侧策略）
3. 若 boot_id 不同 → 设备重启过，必须重置所有状态

## 参考源码
- tick_ms: `firmware/src/main.c:131-138`
- boot_id: `firmware/src/mb_proto.c:756-781`
- streaming gate: `firmware/src/mb_proto.c:677-680`
- sensor init: `firmware/src/main.c:144-205`
