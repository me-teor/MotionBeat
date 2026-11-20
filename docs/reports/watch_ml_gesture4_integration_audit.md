# SF32LB52 四方向机器学习手势识别模型集成审计报告

## 1. 审计概述

- **日期**: 2026-11-19
- **分支**: `feat/watch-ml-gesture4`（从 `main` @ `3a385d0` 创建）
- **模型包**: `MotionBeat_Gesture4_Model_v1.zip`（205 KB）
- **目标固件**: `firmware/sf32lb52/`（SiFli-SDK v2.5.0, RT-Thread）

## 2. Git 状态

| 项目 | 值 |
|------|-----|
| 原分支 | `main` |
| HEAD | `3a385d0` Merge pull request #13 |
| origin/main 同步 | 是 |
| 工作区 | 干净 |
| stash | 2 条（不影响） |
| 开发分支 | `feat/watch-ml-gesture4`（已创建） |

## 3. 模型包审计

### 3.1 模型算法

| 项目 | 值 |
|------|-----|
| 算法 | RandomForestClassifier |
| 树数量 | 20 |
| 最大深度 | 4 |
| min_samples_leaf | 2 |
| max_features | sqrt |
| class_weight | balanced |
| 节点总数 | 264 |
| 模型版本 | 1.0.0 |

### 3.2 类别编码

| ID | 类别 | 含义 |
|----|------|------|
| 0 | NONE | 静止状态 |
| 1 | UP | 向上挥动 |
| 2 | DOWN | 向下挥动 |
| 3 | LEFT | 向左挥动 |
| 4 | RIGHT | 向右挥动 |

### 3.3 输入格式

| 项目 | 值 |
|------|-----|
| 窗口长度 | 73 样本 |
| 采样率 | 47.61905 Hz (21 ms period) |
| 窗口时长 | ~1.533 s |
| pre-roll 样本 | 1（第一个样本作为边界，排除在中心化统计之外） |
| 通道顺序 | ax_g, ay_g, az_g, gx_dps, gy_dps, gz_dps（不可更改） |
| 加速度单位 | g |
| 陀螺仪单位 | degrees/second (dps) |
| 归一化 | 无（直接使用工程单位） |

### 3.4 特征提取

65 维特征：

| 特征组 | 维数 | 说明 |
|--------|------|------|
| 4 bin × 6 轴 mean | 24 | 72 样本分 4 等长 bin，baseline-corrected 均值 |
| 4 bin × 6 轴 std | 24 | 同上，标准差 |
| 6 轴 RMS | 6 | 全窗口 baseline-corrected 均方根 |
| 6 轴 peak-to-peak | 6 | 全窗口 baseline-corrected 峰峰值 |
| acc_mag mean/max | 2 | 原始加速度幅值均值和最大值 |
| gyro_mag mean/max | 2 | 原始陀螺仪幅值均值和最大值 |
| duration | 1 | sample_count / sample_hz |
| **合计** | **65** | |

baseline correction 使用 `samples[1]`（第二个样本）作为参考。

### 3.5 C 推理接口

```c
// 特征提取
int mb_gesture_extract_features(
    const mb_gesture_imu_sample_t *samples,
    size_t sample_count,           // 73
    float sample_hz,               // 47.61905f
    float out_features[65]);

// 模型预测
int mb_gesture_predict(
    const float features[65],
    float probabilities[5]);       // 返回 class_id (0-4)

// 标签
const char *mb_gesture_label(int class_id);
```

输入结构体：
```c
typedef struct {
    uint32_t timestamp_ms;
    float ax_g;
    float ay_g;
    float az_g;
    float gx_dps;
    float gy_dps;
    float gz_dps;
} mb_gesture_imu_sample_t;
```

### 3.6 内存占用

| 项目 | 大小 |
|------|------|
| 节点数组 | 264 × 32 = 8,448 bytes |
| 树根数组 | 20 × 2 = 40 bytes |
| 特征数组 | 65 × 4 = 260 bytes |
| 概率数组 | 5 × 4 = 20 bytes |
| 窗口缓冲 | 73 × 28 = 2,044 bytes |
| **静态总计** | **~8,488 bytes** |
| **运行时栈** | **~2,324 bytes** |
| 动态分配 | 无 |

### 3.7 模型包文件结构

```
MotionBeat_Gesture4_Model_v1/
├── README.md
├── requirements.txt
├── train_gesture.py           # 训练代码（不放入固件）
├── tests/test_c_parity.py     # Python/C 一致性测试
├── evaluation/                # 训练报告、混淆矩阵等
├── firmware_c/                # ★ C 推理代码（放入固件）
│   ├── gesture_model.h/c      # 模型推理
│   ├── gesture_features.h/c   # 特征提取
│   ├── example_inference.c    # 示例
│   └── CMakeLists.txt         # 构建配置（不用于固件）
├── model/                     # Python 模型文件
│   ├── gesture_rf.joblib
│   ├── model_metadata.json
│   └── feature_names.json
└── data/raw/                  # 原始训练数据
```

### 3.8 模型限制

1. 一个设备、一个用户、一次采集会话
2. NONE 只包含静止窗口，不含走路等动态非目标动作
3. 固定窗口分类器，不含实时分段/去抖/冷却
4. 加速度接近 ±2g，可能存在饱和
5. 硬件时延、RAM/Flash 需在 SF32LB52 真机测量

## 4. 固件工程审计

### 4.1 IMU 采样

| 项目 | 值 |
|------|-----|
| 传感器 | LSM6DS3TR-C（复用 LSM6DSL 驱动） |
| 接口 | I2C3 (PA40=SCL, PA39=SDA) |
| 加速度单位 | mg (int16) |
| 陀螺仪单位 | 0.1 dps (int16, deci-dps) |
| 加速度量程 | ±2g (2000mg, 默认) |
| 陀螺仪量程 | ±2000 dps |
| ODR | 104 Hz (SDK 默认) |
| 软件采样周期 | 20 ms (名义 50 Hz) |
| **实测采样率** | **~47.62 Hz (21 ms)** |
| 采样位置 | `main.c` 主循环 `mb_sample()` |

**关键发现**: 实测采样率 47.62 Hz 与模型训练采样率 47.619 Hz 几乎一致。

### 4.2 IMU 数据流

```
main.c: mb_sample()
  → rt_device_read(g_acc_dev) / rt_device_read(g_gyro_dev)
  → acc.data.acce.x (mg) / gyr.data.gyro.x (mdps)
  → mdps_to_i16(mdps / 100) → 0.1 dps (int16)
  → mb_proto_send_imu(tick_ms, ax_mg, ay_mg, az_mg, gx, gy, gz)
  → BLE 20 字节帧 (IMU_SAMPLE 0x1)
```

### 4.3 BLE 协议

| 项目 | 值 |
|------|-----|
| 协议版本 | 1 |
| 帧长度 | 20 字节（头 8 + 载荷 12） |
| 字节序 | 小端 |
| IMU_SAMPLE (0x1) | 已实现 |
| ACTION_EVENT (0x2) | **已定义但未实现** |
| CONFIG.mode | STOPPED=0, RAW_IMU=1, ACTION_EVENTS=2(板端返回 UNSUPPORTED) |

ACTION_EVENT 载荷格式（从 pc-bridge protocol.py）：
```
struct <IHHBB2x
  round_id    u32
  play_epoch  u16
  event_id    u16
  action      u8  (1=UP, 2=DOWN, 3=LEFT, 4=RIGHT)
  confidence  u8  (0-100)
  2 字节预留
```

### 4.4 构建系统

| 项目 | 值 |
|------|-----|
| 构建工具 | SCons (SConstruct/SConscript) |
| SDK | SiFli-SDK v2.5.0 |
| RTOS | RT-Thread |
| 源文件编译 | `src/SConscript` 使用 `Glob('*.c')` 自动编译所有 .c |
| 新增 .c 文件 | 放入 `src/` 即自动编译 |

### 4.5 固件源文件

```
firmware/sf32lb52/src/
├── main.c          # IMU 采样主循环
├── mb_ble.c/h      # BLE 传输层
├── mb_proto.c/h    # 协议编解码 + 业务时序
├── mb_display.c/h  # 屏幕显示
├── mb_fx.c/h       # 视觉特效
├── mb_lcpu_img.c   # LCPU 镜像
└── mb_digits.h     # 数字字形
```

### 4.6 陀螺仪静态零偏

从 `firmware_info.json`：
```
gx = 1.0 dps
gy = -3.1 dps
gz = -1.05 dps
sigma = 0.1 dps
```

## 5. pc-bridge 审计

### 5.1 ACTION_EVENT 处理链路

```
BLE ACTION_EVENT (0x2)
  → device_session.py: ImuSample/ActionEvent 入队
  → device_manager.py: ActionEvent → emit("action.event", payload)
  → payload: {device_id, connection_gen, seq, device_ms, pc_ms,
              received_pc_ms, player_id, round_id, play_epoch,
              event_id, action, confidence}
  → Unity
```

### 5.2 当前手势识别架构

- `gesture_link.py`: PC 端手势识别（C++ gesture_service 子进程）
- `device_manager.py`: mode=ACTION_EVENTS 时接收板端 ActionEvent
- **当前模式**: PC 端识别（IMU → gesture_service → action.event）
- **目标模式**: 板端识别（IMU → 板端模型 → ACTION_EVENT → Bridge → Unity）

### 5.3 重复计分风险

板端识别和 PC 端 gesture_service 不能同时运行。需要明确识别模式切换：
- mode=RAW_IMU: PC 端识别（现有）
- mode=ACTION_EVENTS: 板端识别（新增）

## 6. 协议兼容性分析

### 6.1 匹配项

| 项目 | 模型 | 固件 | 状态 |
|------|------|------|------|
| 采样率 | 47.619 Hz | 47.62 Hz (实测) | ✅ 匹配 |
| 轴顺序 | ax/ay/az/gx/gy/gz | ax/ay/az/gx/gy/gz | ✅ 匹配 |
| ACTION_EVENT 类型 | 0x2 | 0x2 已定义 | ✅ 匹配 |
| 动作编码 | 1-4 | Action enum 1-4 | ✅ 匹配 |

### 6.2 不匹配项

| 项目 | 模型 | 固件 | 需要的处理 |
|------|------|------|-----------|
| 加速度单位 | g (float) | mg (int16) | ÷ 1000.0 |
| 陀螺仪单位 | dps (float) | 0.1 dps (int16) | ÷ 10.0 |
| ACTION_EVENT 发送 | 需要 | 未实现 | 新增 mb_proto_send_action_event() |
| CONFIG ACTION_EVENTS | 需要 | 返回 UNSUPPORTED | 修改 handle_config() |
| 推理位置 | 板端 | PC 端 | 架构变更 |

### 6.3 待验证项

| 项目 | 风险 | 验证方法 |
|------|------|---------|
| 坐标轴方向 | 训练数据与真机传感器坐标系可能不一致 | 对比训练数据采集姿态与真机读数 |
| 佩戴方向 | 手表佩戴方向影响轴映射 | 真机佩戴测试 |
| 加速度量程 | ±2g 可能饱和 | 检查训练数据最大值，评估是否需要 ±4g |
| 陀螺仪零偏 | 静态零偏影响特征 | 在特征提取前减去零偏或依赖模型鲁棒性 |
| IMU ODR | 104Hz ODR 但 47.62Hz 采样 | 确认 SDK 内部滤波不影响 |

## 7. 待解决问题

### 7.1 P0 - 阻塞项

无。所有核心)接口匹配，可以开始集成。

### 7.2 P1 - 高优先级

1. **ACTION_EVENT 编码实现**: 在 `mb_proto.c` 中新增 `mb_proto_send_action_event()` 函数
2. **CONFIG ACTION_EVENTS 模式**: 修改 `handle_config()` 接受 `ACTION_EVENTS` 模式
3. **单位转换**: 在模型输入前将 mg→g, deci-dps→dps
4. **推理线程**: 创建独立线程执行模型推理，不阻塞 IMU 采样
5. **窗口缓冲**: 实现 73 样本环形缓冲，保留 pre-roll 样本

### 7.3 P2 - 中优先级

1. **坐标轴验证**: 真机佩戴方向与训练数据坐标系对比
2. **量程评估**: 评估是否需要将加速度量程改为 ±4g
3. **陀螺仪零偏**: 评估是否需要在推理前减去静态零偏
4. **去抖和冷却**: 实现动作状态机（IDLE→CAPTURING→CLASSIFYING→EVENT→COOLDOWN→IDLE）
5. **低置信度拒识**: 设置 confidence 阈值，低于阈值不生成事件
6. **重复计分防护**: 确保 mode=ACTION_EVENTS 时 PC 端不运行 gesture_service

### 7.4 P3 - 低优先级

1. **性能测量**: Flash/RAM 占用、推理耗时、端到端延迟
2. **真机验证**: 在 SF32LB52 真机上验证全部链路
3. **连续运行稳定性**: 长时间运行内存泄漏和稳定性测试

## 8. 集成方案

### 8.1 目录结构（计划）

```
firmware/sf32lb52/src/
├── gesture_model.h/c      # 从模型包迁移
├── gesture_features.h/c   # 从模型包迁移
├── gesture_runtime.h/c    # 新增：实时识别运行时
├── main.c                 # 修改：接入 gesture_runtime
├── mb_proto.c/h           # 修改：新增 ACTION_EVENT 发送
└── ...
```

### 8.2 数据流（计划）

```
main.c: mb_sample()
  → 读取 IMU (mg, 0.1dps)
  → mb_proto_send_imu() (如果 mode=RAW_IMU)
  → gesture_runtime_feed() (如果 mode=ACTION_EVENTS)
      → 单位转换 (mg→g, 0.1dps→dps)
      → 环形缓冲 (73 样本)
      → 窗口满时触发推理
      → mb_gesture_extract_features()
      → mb_gesture_predict()
      → 状态机判定 (去抖/冷却/拒识)
      → mb_proto_send_action_event()
```

### 8.3 构建集成

`src/SConscript` 已使用 `Glob('*.c')`，新增 .c 文件自动编译。
无需修改构建配置，但需确认：
- math 库链接（`-lm`，SDK 应已包含）
- 浮点支持（SF32LB52 有 FPU）
- C99 标准（SDK 应已支持）

## 9. 审计结论

**可以安全开始集成。**

关键匹配：
- 采样率一致（47.62 Hz ≈ 47.619 Hz）
- 轴顺序一致
- BLE 协议已预留 ACTION_EVENT
- 构建系统自动编译新增 .c 文件

需要实现：
- 模型 C 代码迁移（3 个文件）
- 单位转换（mg→g, deci-dps→dps）
- 实时窗口缓冲和推理线程
- ACTION_EVENT 编码和发送
- 动作状态机（去抖/冷却/拒识）
- CONFIG ACTION_EVENTS 模式支持

需要验证（真机）：
- 坐标轴方向
- 佩戴方向
- 量程饱和
- 陀螺仪零偏影响
- 性能数据
