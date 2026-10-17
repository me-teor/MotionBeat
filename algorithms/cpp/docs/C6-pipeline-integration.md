# C6 — C1–C5 端到端集成与数据回放

本模块新增 `MotionPipeline` 集成层，将 C2（滤波）→ C3（分段）→ C4（特征+分类）
→ 时间映射 → C5（评分）串联为单条端到端链路。**不修改 C1–C5 任何公共接口**。

## 1. 架构

```
IMUSample ──> IMUStreamProcessor (C2) ──> FilteredIMUSample
                                          │
                                          v
                                 MotionSegmenter (C3) ──> MotionSegment
                                          │
                 (state transitions drive MotionFeatureExtractor C4)
                                          │
                                          v
                                 MotionFeatures + MotionSegment
                                          │
                                          v
                                 GestureClassifier (C4) ──> GestureEvent
                                          │
                          gesture.timestamp_ms + TimeMap.offset_ms
                                          │
                                          v
                                 ActionInput (song time axis)
                                          │
                                          v
                                 RhythmJudge (C5) ──> ScoreResult
```

`MotionPipeline` 持有每设备的 stream+segmenter+extractor+classifier 与每玩家的
judge，协调状态转换与数据传递。

## 2. 接口

```cpp
MotionPipeline p(config);
p.start(beatmap, player_id, device_id, time_map);
p.process_sample(imu_sample, score_out);       // 每个 IMU 样本
p.advance_song_time(song_time, misses);        // 结算超时
p.pause(); p.resume();
p.finish_song(settlements);                    // 结束结算
p.score(); p.combo(); ...                      // 查询
p.last_gesture_label();                        // 最近手势方向
```

### 2.1 PipelineStatus

| 状态 | 含义 |
|------|------|
| `Accepted` | 样本已处理，本次无评分事件 |
| `GestureEmitted` | 手势分类并评分成功，`output` 持有 `ScoreResult` |
| `GestureRejected` | 手势已分类但评分拒绝（无匹配/重复/方向不符） |
| `NoGesture` | 片段未产生有效手势（Unknown/异常/噪声/未分段） |
| `SampleRejected` | C2/C3 拒绝样本（无效/重复/时间回退） |
| `NotStarted` / `Paused` / `Finished` | 游戏状态门控 |

## 3. 时间戳与三个时间域

| 时间域 | 来源 | 用途 |
|--------|------|------|
| 设备单调时钟 | `IMUSample.timestamp_ms` | C2/C3/C4 内部，`GestureEvent.timestamp_ms` |
| PC 单调时钟 | BLE 收包时刻 | 含传输延迟，**不用于评分** |
| 歌曲播放时间 | `ActionInput.song_time_ms` | C5 匹配，由 `TimeMap` 从设备时钟转换 |

### 3.1 TimeMap

```cpp
struct TimeMap { std::int64_t offset_ms = 0; };
// song_time_ms = gesture.timestamp_ms + offset_ms
```

线性偏移映射，**仅供离线/回放测试**。`offset_ms` 必须使所有动作的
`song_time_ms` 非负。

**真实 BLE 时间同步未实现**：设备时钟到歌曲时间的精确转换（含传输延迟、
时钟漂移补偿）由后续跨组集成（pc-bridge）完成。C6 不假装已解决。

## 4. 集成规则

### 4.1 样本处理流程

1. **C2**：`IMUStreamProcessor::process`。`Accepted`/`ResetAfter*` 继续；其余
   → `SampleRejected`。
2. **C3**：`MotionSegmenter::process`。按状态转换驱动 `MotionFeatureExtractor`：
   - 进入 `Active` → `begin` + `accumulate`
   - 保持 `Active` → `accumulate`
   - `Active` → `Ending` → `accumulate`（动作尾样本）
3. **片段输出**：
   - `Normal` → `finish` + `extract` + `classify`
   - `DataInterrupted` / `MaxDurationExceeded` → `NoGesture`（**不送评分**）
   - `SegmentRejected`（噪声）→ `NoGesture`
4. **C4**：`classify`。`Accepted` 且 `label != Unknown` → 构造 `ActionInput`
   送 C5；否则 `NoGesture`。
5. **C5**：`process_action`。`Accepted` → `GestureEmitted`；否则
   `GestureRejected`。

### 4.2 异常分段不评分

数据中断或超时终止的片段标记为 `NoGesture`，**绝不**作为完整手势送入评分，
避免错误得分。

### 4.3 状态门控

`judge.state()` 为 `Idle`/`Paused`/`Finished` 时，`process_sample` 直接返回
对应状态，不处理样本。

## 5. 回放数据格式（未来真实 IMU CSV）

为未来真实设备回放设计的 CSV 格式：

```csv
device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps
1,1,1000,0.0,0.0,1.0,0.0,0.0,0.0
1,2,1020,0.0,2.0,1.0,0.0,100.0,0.0
...
```

- **保留原始 `timestamp_ms`**：不重新编号，采样中断通过时间戳间隔自然体现。
- `sequence` 保留原始序号，用于 C2 的序列连续性校验。
- 单位：加速度 g（含重力），角速度 dps，时间 ms。

**本轮未实现 CSV 解析器**：真实设备数据尚未取得，解析器无法验证。
BeatMap 文件加载等待 E 组确认正式格式；本轮使用 C++ `BeatMap` API 构建内存
测试谱面。

## 6. 测试覆盖

`test_motion_pipeline.cpp` 共 14 个测试用例（确定性合成数据）：

1. 有效合成动作经 C2–C4 产生手势
2. 事件进入 C5 产生 ScoreResult
3. 正确方向+时间 → Perfect
4. 错误方向不计命中
5. Unknown 不产生有效命中
6. 异常终止动作不评分
7. 重复样本+数据中断不重复得分
8. 一个动作不重复消费音符
9. reset 后独立新局
10. 相同序列重放一致
11. 多设备实例无状态泄漏
12. 未开始拒绝样本
13. advance_song_time 结算超时
14. finish_song 结算剩余音符

**所有测试为算法模拟测试，非真实硬件验证。**

## 7. 已知限制与未验证部分

1. **真实硬件未验证**：合成数据使用近直通滤波（`tau=1ms`）以获得可预测行
   为，真实设备滤波参数需重新校准。
2. **BLE 时间同步未实现**：`TimeMap` 仅线性偏移，未处理传输延迟、时钟漂移、
   暂停/恢复后的时间轴偏移。真实同步由 pc-bridge 后续实现。
3. **Unity 联调未完成**：pipeline 输出 `ScoreResult`，但与 Unity 渲染层的对
   接未验证。
4. **CSV 回放未实现**：格式已定义，解析器待真实数据取得后实现。
5. **BeatMap 加载待 E 组**：本轮仅用内存 BeatMap API。
6. **单设备/单玩家每实例**：多设备多玩家需多个 `MotionPipeline` 实例，未实
   现房间管理。
7. **滤波近似直通**：测试配置 `tau=1ms` 使 C2 近似直通以稳定合成数据行为；
   真实 `tau` 下端到端行为需重新验证。

## 8. 下一阶段建议

1. 与 pc-bridge 对接实现真实 BLE 时间同步适配层
2. 取得真实 IMU 数据后实现 CSV 解析器并验证回放
3. 与 E 组确认 BeatMap 文件格式，实现加载器
4. 用真实滤波参数（C2 `tau`）重新验证端到端
5. Unity 集成验证 `ScoreResult` 渲染
6. 可选：实现多玩家房间管理（多 `MotionPipeline` 实例协调）
