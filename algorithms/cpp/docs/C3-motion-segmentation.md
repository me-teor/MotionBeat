# C3 — IMU 动作分段模块

本模块在 C1（IMU 数据结构与校验）和 C2（数据流滤波）之上，实现独立的动作分段
（Motion Segmentation）。它消费 `IMUStreamProcessor` 输出的 `FilteredIMUSample`，
输出完整的 `MotionSegment` 时间窗口，供后续四方向手势分类使用。

本阶段**只负责动作分段**，不实现方向分类、机器学习、节奏评分或 Unity 集成。

## 1. 运动特征

### 1.1 角速度模长（主判定指标）

```
gyro_norm_dps = sqrt(gx^2 + gy^2 + gz^2)   [degrees per second]
```

使用 `FilteredIMUSample.gyro_dps`（经 C2 低通滤波后的角速度）。手腕舞蹈动作的角
速度特征显著，且不受重力方向变化影响，因此选其作为动作起止的主判定指标。阈值
单位为 dps，物理含义明确。

### 1.2 动态加速度（辅助元数据）

```
dynamic_accel_g = max(0, |accel_g| - gravity_g)   [g]
```

`accel_g` 是 `FilteredIMUSample.accel_g`（经 C2 滤波、**仍含重力**的加速度）。
`|accel_g|` 为三轴模长，减去本地重力大小 `gravity_g`（默认 1.0g）得到动态部分
的标量近似，钳到 0。

**物理单位**：g（重力加速度倍数）。1g ≈ 9.81 m/s²。

**计算方法与局限**：

- 该方法假设设备静止时 `|accel_g| ≈ gravity_g`，运动时模长增大。它只取模长差
  值，**不分离重力方向**，因此：
  - 当运动加速度与重力方向垂直时，`|a|` 增大明显，估计较准。
  - 当运动加速度与重力同向叠加时（例如设备竖直上下加速），`|a|` 变化被部分抵
    消，动态加速度会被**低估**。
  - 它无法提供动态加速度的**方向**，只给出强度。
- 更精确的做法是对重力方向做低通估计后做矢量相减，但那需要持续的姿态估计，
  超出本阶段范围。本模块用标量近似作为片段峰值元数据，足以刻画动作强度；后续
  分类阶段若需要方向信息，应使用原始三轴加速度配合姿态估计。
- `gravity_g` 应根据当地重力（约 0.998–1.003g）和传感器校准结果配置。

### 1.3 采样时间间隔

```
dt_ms = sample.timestamp_ms - last_timestamp_ms   [milliseconds]
```

由相邻有效样本的时间戳差得到。`timestamp_ms` 来自 `IMUSample`，单位毫秒。

### 1.4 运动强度指标

动作起止判定**直接使用角速度模长** `gyro_norm_dps` 与迟滞阈值比较。动态加速度
不参与起止判定，仅作为片段峰值记录，避免阈值单位混淆。

## 2. 状态机

### 2.1 状态

| 状态 | 含义 |
|------|------|
| `Idle` | 静止等待，无进行中动作 |
| `Active` | 正在记录动作，逐样本更新峰值 |
| `Ending` | 运动强度已降至结束阈值以下，等待静止确认 |

### 2.2 转换

```
Idle:
    gyro_norm >= start_threshold_dps  -->  Active (记录起点与首个峰值)

Active:
    每样本 update_peak
    (now - start) >= max_active_duration_ms  -->  输出 MaxDurationExceeded, Idle
    gyro_norm <  end_threshold_dps          -->  Ending (记录 end_timestamp)

Ending:
    gyro_norm >= start_threshold_dps  -->  Active (合并回动作, 多峰不重复输出)
    (now - ending_start) >= end_quiet_duration_ms
        且 duration >= min_active_duration_ms  -->  输出 Normal, Idle
        否则                                      -->  SegmentRejected, Idle (噪声)
    否则                                          -->  保持 Ending
```

### 2.3 迟滞判定

`start_threshold_dps`（默认 80）严格大于 `end_threshold_dps`（默认 40）。动作
必须明显开始才进入 `Active`，必须明显平息才进入 `Ending`，避免在阈值附近抖动
反复触发。

### 2.4 多峰合并

`Ending` 期间若角速度再次超过 `start_threshold_dps`，状态回到 `Active`，样本
计数与峰值继续累加。多个峰值只输出**一个**片段。

## 3. 配置参数与单位

| 参数 | 单位 | 默认值 | 说明 |
|------|------|--------|------|
| `start_threshold_dps` | dps | 80.0 | 动作开始阈值 |
| `end_threshold_dps` | dps | 40.0 | 动作结束阈值（迟滞） |
| `min_active_duration_ms` | ms | 120 | 最短有效动作时长，短于此视为噪声 |
| `end_quiet_duration_ms` | ms | 100 | 结束后静止确认时长 |
| `max_active_duration_ms` | ms | 2000 | 单动作最大时长，超限异常终止 |
| `max_sample_gap_ms` | ms | 80 | 最大允许采样间隔，超此视为数据中断 |
| `gravity_g` | g | 1.0 | 本地重力大小，用于动态加速度计算 |

**所有默认值均为初始猜测值，未用真实黄山派 IMU 采集数据校准，不是最终最佳阈
值。** 硬件录制后必须重新标定。

## 4. 异常处理

### 4.1 无效样本

- 含 NaN/Inf 的 `raw` 或滤波后字段 → `InvalidSample`，状态不变。
- 时间戳非严格递增（重复或乱序）→ `NonIncreasingTimestamp`，状态不变。
- 配置非法（start ≤ end、gravity ≤ 0、各时长为 0 等）→ `InvalidConfiguration`。

被拒绝的样本**不修改**任何内部状态，进行中的动作不会被破坏。

### 4.2 数据中断

当 `dt_ms > max_sample_gap_ms`：

- 若处于 `Active` 或 `Ending`：输出一个 `termination = DataInterrupted` 的片
  段，`end_timestamp` 为中断前最后一个有效样本时间戳，然后回到 `Idle`。
- 若处于 `Idle`：返回 `SampleGapExceeded`，不输出片段。

**数据中断产生的片段绝不会标记为 `Normal`**，上层可据 `termination` 区分并丢弃
或单独处理，不会误认为完整动作。

### 4.3 超时终止

达到 `max_active_duration_ms` 时输出 `MaxDurationExceeded` 片段并回到 `Idle`，
当前样本不作为新动作的起点。这保证卡死传感器不会无限占用流水线。

### 4.4 噪声丢弃

动作时长不足 `min_active_duration_ms` 时返回 `SegmentRejected`，不输出有效片
段，状态回到 `Idle`。

## 5. 输出结构

`MotionSegment` 独立于 `GestureEvent`：

| 字段 | 单位 | 说明 |
|------|------|------|
| `device_id` | — | 设备 ID |
| `start_timestamp_ms` | ms | 动作起始时间戳 |
| `end_timestamp_ms` | ms | 动作结束时间戳（降至结束阈值时刻） |
| `peak_timestamp_ms` | ms | 角速度峰值时间戳 |
| `sample_count` | — | 动作期间样本数（含触发样本，不含静止确认样本） |
| `peak_gyro_norm_dps` | dps | 角速度模长峰值 |
| `peak_dynamic_accel_g` | g | 动态加速度模长峰值 |
| `termination` | — | `Normal` / `MaxDurationExceeded` / `DataInterrupted` |

`GestureEvent` 是后续分类阶段的产物，本模块不复用它。

## 6. 接口

```cpp
MotionSegmenter segmenter(config);
segmenter.reset();
SegmentationStatus status = segmenter.process(filtered_sample, output);
SegmentationState state = segmenter.state();
```

- `status == SegmentEmitted` 时 `output` 为完整片段，检查 `output.termination`
  区分正常/超限/中断。
- 其余状态 `output` 保持默认构造。
- 一个实例对应一个设备/会话，非线程安全。设备断开或会话重启时调用 `reset()`。

## 7. 已知限制与后续工作

1. **动态加速度为标量近似**：不分离重力方向，同向运动时被低估，无方向信息。
   后续若需方向，应引入姿态估计做矢量相减。
2. **阈值未校准**：所有默认值待真实硬件数据标定。
3. **静止确认时长含过渡样本**：`end_quiet_duration_ms` 从首个低于结束阈值的
   样本起算，包含减速过渡。如需更精确的"纯静止"窗口，可后续调整。
4. **未做设备 ID 强校验**：多设备应各自使用独立 `MotionSegmenter` 实例（与
   `IMUStreamProcessor` 一致约定）。
5. **未实现方向分类**：本模块只输出时间窗口，方向判定留给下一阶段。
6. **`Ending` 期间样本不计入 `sample_count`**：仅 `Active` 期间（含进入
   `Ending` 的过渡样本）计入。如需包含静止确认样本，后续可调整定义。
