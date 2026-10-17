# MotionBeat 真实 IMU 数据实验规范

## 1. 目的

定义可复现的真实黄山派 IMU 数据实验流程，确保算法评估结果可追溯、可复现。

**当前状态：尚无真实设备数据。本规范为模板，待真实数据接入时填写。**

## 2. 设备与传感器

| 项目 | 规范 | 待填值 |
|------|------|--------|
| 设备型号 | 黄山派开发板 | ______ |
| IMU 芯片型号 | ______ | |
| 加速度量程 | ±__ g | |
| 陀螺仪量程 | ±__ dps | |
| 采样率标称 | __ Hz | |
| 采样间隔标称 | __ ms | |
| 采样间隔实测均值 | __ ms | |
| 采样间隔实测标准差 | __ ms | |
| 采样抖动最大值 | __ ms | |

## 3. 坐标系与单位

### 六轴单位

| 字段 | 单位 | 说明 |
|------|------|------|
| ax_g, ay_g, az_g | g | 包含重力的加速度 |
| gx_dps, gy_dps, gz_dps | deg/s | 角速度 |
| timestamp_ms | ms | 设备单调时钟 |

### 传感器坐标定义

```
        Z (out of screen)
        ^
        |
        +---> X (right)
       /
      v
     Y (down)
```

（待根据实际设备确认坐标轴方向）

### 手表佩戴方向

| 佩戴方式 | 重力轴 | 重力符号 | 水平轴 | 垂直轴 |
|----------|--------|----------|--------|--------|
| 左手腕 | Z | +1 | X | Y |
| 右手腕 | Z | +1 | X | Y |

（待根据实际佩戴确认）

## 4. 动作定义

| 标签 | 定义 | 起始条件 | 结束条件 |
|------|------|----------|----------|
| Up | 手腕向上挥动 | 角速度超过 start_threshold | 角速度低于 end_threshold 并持续 quiet_duration |
| Down | 手腕向下挥动 | 同上 | 同上 |
| Left | 手腕向左挥动 | 同上 | 同上 |
| Right | 手腕向右挥动 | 同上 | 同上 |

### 标注方式

- 人工逐帧标注，标注者观看同步视频
- 标注 start_timestamp_ms：动作开始时刻（设备时钟）
- 标注 end_timestamp_ms：动作结束时刻（设备时钟）
- 每个动作标注为一个独立区间，不重叠

## 5. 数据文件

### 原始 CSV

```
data/raw/<recording_id>/imu.csv
data/raw/<recording_id>/annotations.csv
data/raw/<recording_id>/manifest.json
```

### IMU CSV 格式

```
device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps
```

### 标注 CSV 格式

```
recording_id,gesture_label,start_timestamp_ms,end_timestamp_ms
```

### Manifest JSON

```json
{
  "recording_id": "rec001",
  "user_id": "user_anon_01",
  "wearing_method": "left_wrist",
  "device_model": "huangshanpai_v1",
  "imu_model": "______",
  "sampling_rate_hz": 100,
  "experiment_batch": "batch_2026_01",
  "duration_ms": 60000,
  "num_actions": 20,
  "notes": ""
}
```

## 6. 数据集划分

| 集合 | 用途 | 录制数 | 动作数 |
|------|------|--------|--------|
| train | 参数调优 | __ | __ |
| val | 阈值选择 | __ | __ |
| test | 最终评估 | __ | __ |

- 划分按用户划分（同一用户不跨集合），避免数据泄漏。
- 版本管理：`data/v1.0/`, `data/v1.1/`，每次修改递增版本号。

## 7. 实验记录

每次实验必须记录以下信息：

### 算法配置

| 参数 | 值 |
|------|-----|
| git commit SHA | ______ |
| accel_tau_ms | ______ |
| gyro_tau_ms | ______ |
| start_threshold_dps | ______ |
| end_threshold_dps | ______ |
| min_active_duration_ms | ______ |
| end_quiet_duration_ms | ______ |
| max_active_duration_ms | ______ |
| max_sample_gap_ms | ______ |
| min_dominant_accel_g | ______ |
| ambiguity_ratio | ______ |
| match_tolerance_ms | ______ |

### 数据完整性

| 项目 | 值 |
|------|-----|
| imu.csv SHA-256 | ______ |
| annotations.csv SHA-256 | ______ |
| 录制时长 (ms) | ______ |
| 有效样本数 | ______ |
| 拒绝样本数 | ______ |
| 重复序号数 | ______ |
| 时间倒退数 | ______ |

### 评估指标

| 指标 | 值 |
|------|-----|
| 总标注数 | ______ |
| 总预测数 | ______ |
| 匹配数 | ______ |
| 漏检数 | ______ |
| 误触发数 | ______ |
| 每分钟误触发率 | ______ |
| Up P/R/F1 | ___ / ___ / ___ |
| Down P/R/F1 | ___ / ___ / ___ |
| Left P/R/F1 | ___ / ___ / ___ |
| Right P/R/F1 | ___ / ___ / ___ |
| 平均起始时间误差 (ms) | ______ |
| 平均结束时间误差 (ms) | ______ |
| 平均延迟 (ms) | ______ |
| flush 事件数 | ______ |

## 8. 复现步骤

```bash
# 1. 记算数据文件 SHA-256
sha256sum data/raw/<recording_id>/imu.csv
sha256sum data/raw/<recording_id>/annotations.csv

# 2. 获取对应 commit
git checkout <commit_sha>

# 3. 构建
cd algorithms/cpp
cmake -S . -B build -G "MinGW Makefiles"
cmake --build build

# 4. 运行回放与评估
./build/replay_tool.exe \
  --input ../data/raw/<recording_id>/imu.csv \
  --annotations ../data/raw/<recording_id>/annotations.csv \
  --output ./experiment_output \
  --data-source real_device \
  --tolerance 500

# 5. 检查输出
cat ./experiment_output/metrics.json
cat ./experiment_output/report.txt
```

## 9. 匿名化要求

- 用户编号使用匿名标识（user_anon_01, user_anon_02, ...）
- 不记录任何可识别个人信息
- 视频文件不随数据集分发
- 标注文件仅包含时间戳和动作标签

## 10. 禁止事项

- **禁止编造硬件实验结果**
- **禁止用 synthetic 数据冒充 real_device**
- **禁止静默修改原始数据**
- **禁止在评估中丢弃失败样本**
- **禁止在未标注数据上报告准确率**
