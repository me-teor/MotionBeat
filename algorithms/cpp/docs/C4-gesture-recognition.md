# C4 — 四方向 IMU 手势识别

本模块在 C1–C3 之上实现基础四方向手势识别（UP / DOWN / LEFT / RIGHT /
UNKNOWN）。采用**规则分类器**，不引入机器学习、DTW 或圆周动作识别。

## 1. 架构概览

```
FilteredIMUSample ──> MotionSegmenter (C3) ──> MotionSegment
                   └──> MotionFeatureExtractor ──> MotionFeatures
                                                          │
                          MotionSegment + MotionFeatures ──> GestureClassifier ──> GestureEvent
```

- `MotionSegmenter`（C3）只输出标量峰值，**不含三轴时序数据**，无法直接判定
  方向。因此新增 `MotionFeatureExtractor` 在样本流上同步累计每轴统计量。
- `MotionFeatureExtractor` 与 `MotionSegmenter` 并行驱动：segmenter 进入
  `Active` 时 `begin`，每个动作样本 `accumulate`，片段输出时 `finish`/`extract`。
- `GestureClassifier` 消费 `MotionSegment` + `MotionFeatures`，输出
  `GestureEvent` 或拒绝为 UNKNOWN。

C3 接口未修改，C1/C2/C3 测试全部保留通过。

## 2. 坐标系

### 2.1 传感器坐标系

`IMUSample.accel_g` / `gyro_dps` 的三轴方向由传感器硬件定义（X/Y/Z）。
本模块**不假设传感器已对齐用户操作坐标**，而是通过配置显式映射。

### 2.2 操作坐标系

- 水平轴（Left/Right）：`CoordinateConfig.horizontal_axis` 指定传感器哪根轴
  对应操作水平方向，`horizontal_sign`（±1）决定传感器正方向映射到 Right
  （+1）还是 Left（−1）。
- 垂直轴（Up/Down）：`vertical_axis` / `vertical_sign` 同理。
- `horizontal_axis` 与 `vertical_axis` 必须是**不同的传感器轴**。

### 2.3 重力模型

`GravityModel` 假设**固定佩戴姿态**：静止时 `accel_g[axis] = sign * magnitude_g`。
动态加速度按轴分离：

```
dynamic[axis] = accel_g[axis] - (axis == gravity.axis ? sign * magnitude_g : 0)
```

**局限**：假设佩戴姿态不变、重力方向恒定。若佩戴姿态变化（如腕带旋转），
重力会泄漏到其他轴，引入误差。后续可引入重力方向在线估计。

### 2.4 默认配置

| 参数 | 默认 | 含义 |
|------|------|------|
| `horizontal_axis` | 0 (X) | 水平方向传感器轴 |
| `vertical_axis` | 1 (Y) | 垂直方向传感器轴 |
| `horizontal_sign` | +1 | 传感器 +X → Right |
| `vertical_sign` | +1 | 传感器 +Y → Up |
| `gravity.axis` | 2 (Z) | 重力作用轴 |
| `gravity.sign` | +1 | 静止时 accel_z ≈ +1g |
| `gravity.magnitude_g` | 1.0 | 本地重力大小 |

默认值是初始猜测，**未在真实黄山派设备上校准**。

## 3. 动作特征提取（MotionFeatureExtractor）

### 3.1 提取的特征

每个轴（动态加速度与角速度各三轴）：

| 特征 | 单位 | 说明 |
|------|------|------|
| `min_value` / `max_value` | g 或 dps | 窗口内极值 |
| `mean_value` | g 或 dps | 窗口均值 |
| `min_timestamp_ms` / `max_timestamp_ms` | ms | 极值出现时间 |
| `peak_to_peak` | g 或 dps | max − min |

窗口级：`start/end_timestamp_ms`、`sample_count`、`duration_ms`。

### 3.2 内存与流式特性

- **固定内存**：只保存每轴统计量（min/max/sum/count/时间戳），不缓存样本。
  适合移植到黄山派等嵌入式平台。
- `accumulate` 边采样边更新，O(1) 每样本。
- 含 NaN/Inf 的样本被拒绝，不污染统计量。

### 3.3 单位

- 加速度：g（重力加速度倍数，1g ≈ 9.81 m/s²）。
- 角速度：degrees per second。
- 时间：毫秒。

## 4. 方向分类规则（GestureClassifier）

输入 `MotionSegment` + `MotionFeatures`，规则如下：

1. **配置校验**：非法配置 → `InvalidConfiguration`。
2. **特征校验**：特征含 NaN 或 `sample_count == 0` → `RejectedInvalidFeature`。
3. **去重**：与上次分类的片段 `start`/`end` 完全相同 → `RejectedDuplicate`。
4. **异常分段**：`termination != Normal`（数据中断 / 超时）→
   `RejectedAbnormal`，不输出方向事件。
5. **主导轴选择**：比较操作水平轴与垂直轴的动态加速度峰峰值
   `peak_to_peak`，大者为主导。
6. **强度判定**：`dominant_pp < min_dominant_accel_g` → `Unknown`。
7. **模糊判定**：`secondary_pp > dominant_pp * ambiguity_ratio` → `Unknown`。
8. **方向符号**：比较主导轴正峰与负峰的时间戳。若 `max_ts <= min_ts`（先到
   正峰），运动方向为传感器正方向；否则为负方向。再乘以坐标符号映射到操作
   方向。
9. **输出**：`Up/Down/Left/Right` + 置信度 `1 − secondary/dominant`。

### 4.1 方向判定的物理依据

挥手动作的加速度呈双向脉冲：向目标方向加速时为正，减速时为负。**先达到的
极值方向即运动方向**。例如向上挥手：先到正峰（向上加速）后到负峰（减速），
故 `max_ts < min_ts` → 正方向 → Up。

这比"均值符号"更稳健，因为对称摆动的均值接近零。比"标量模长"更强，因为它
保留了轴和符号信息。

### 4.2 事件时间戳

- `start_timestamp_ms` = 片段起始
- `end_timestamp_ms` = 片段结束
- `timestamp_ms` = `segment.peak_timestamp_ms`（动作最剧烈时刻，作为事件
  瞬时时刻，供节奏评分对齐）
- `event_id` 单调递增，用于上层去重

### 4.3 置信度

`confidence = clamp(1 − secondary_pp / dominant_pp, 0, 1)`。主导轴越占优，
置信度越高。模糊时趋近 0。**这不是统计置信度，仅是方向明确性的归一化指标**。

## 5. 异常处理

| 情况 | 状态 | 输出 |
|------|------|------|
| 非法配置 | `InvalidConfiguration` | 无 |
| 特征含 NaN / 空 | `RejectedInvalidFeature` | 无 |
| 重复片段 | `RejectedDuplicate` | 无 |
| 数据中断 / 超时分段 | `RejectedAbnormal` | 无（异常分段不产生方向事件） |
| 强度不足 | `RejectedUnknown` | `label=Unknown, confidence=0` |
| 方向模糊 | `RejectedUnknown` | `label=Unknown, confidence=低` |
| 正常方向 | `Accepted` | `label=Up/Down/Left/Right` |

- `reset()` 清除去重状态与 event_id 计数，用于设备断开/会话重启。
- 多设备：每个设备使用独立的 `MotionSegmenter` + `MotionFeatureExtractor` +
  `GestureClassifier` 实例，互不干扰。

## 6. 已知限制与未验证部分

1. **真实设备未验证**：所有阈值、坐标映射、重力模型均为初始猜测，未在真实
   黄山派 IMU 上采集数据校准。准确率未知，不宣称任何数值。
2. **固定佩戴姿态假设**：重力方向与坐标映射恒定。佩戴姿态变化会引入误差。
3. **规则分类的局限**：仅识别四方向直线挥手，不识别斜向、圆周、复杂动作。
   模糊动作（两轴能量接近）输出 UNKNOWN 而非猜测。
4. **峰值时间方向判定**：假设动作是单向挥手（先加速后减速）。若动作含多次
   反向（如来回摆动），先到极值可能不稳定。后续可结合角速度主导轴或加窗
   积分。
5. **未使用角速度方向**：当前仅用加速度判定方向，角速度只参与 C3 分段。
   后续可融合角速度主导轴提升鲁棒性。
6. **合成数据验证**：测试使用确定性合成数据，验证算法逻辑正确性，**不等同
   于真实设备验证**。真实设备需采集标注数据后重新校准与评估。
7. **未实现校准流程**：`GravityModel` 与 `CoordinateConfig` 需手动配置。
   后续应提供静止采样自动估计重力轴/符号的工具。

## 7. 测试覆盖

`test_gesture_classifier.cpp` 共 18 个测试用例：

- 特征提取：基本统计量、NaN 拒绝、reset
- 四方向确定性合成动作
- 静止 → Unknown
- 强度不足 → Unknown
- 方向模糊 → Unknown
- 相反方向不混淆
- 连续不同方向 → 事件递增
- 同一片段不重复
- NaN 特征拒绝
- 空特征拒绝
- 数据中断 / 超时分段拒绝
- 多设备实例隔离
- 坐标符号变换一致性
- 非法配置拒绝（轴越界、轴重合、ambiguity 越界）
- reset 清除去重
- pipeline 集成（segmenter + extractor + classifier 端到端识别 Up）

测试明确使用合成数据，与真实设备验证区分。
