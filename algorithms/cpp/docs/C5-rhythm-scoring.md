# C5 — 节奏评分与动作匹配

本模块在 C1–C4 之上实现节奏评分引擎，形成从手势事件到游戏分数的完整链路。
采用确定性规则匹配，不引入机器学习或复杂倍数机制。

## 1. 架构概览

```
GestureEvent (C4) ──> 外部适配层(设备时钟 -> 歌曲时间)
                          │
                          v
                     ActionInput ──> RhythmJudge ──> ScoreResult
                                          ^
BeatMap (E 组生成) ────────────────────────┘
```

- `BeatMap`：谱面目标集合，构造时验证不变量。
- `RhythmJudge`：每玩家独立实例，消费 `ActionInput`，输出 `ScoreResult`。
- `ScoreResult` / `Judgement` 复用 C1 的 `types.hpp`，**未修改公共接口**。

## 2. 时间基准与输入契约

### 2.1 四个时间域

| 时间域 | 来源 | 说明 |
|--------|------|------|
| 设备单调时钟 | IMU 传感器 | `IMUSample.timestamp_ms`，C2/C3/C4 内部使用 |
| PC 接收时间 | BLE 到达 | 含传输延迟，不用于评分 |
| 歌曲播放位置 | 游戏引擎 | 暂停时停止推进，用于 `advance_song_time` |
| 谱面目标时间 | `BeatNote.target_time_ms` | 与歌曲播放位置同轴 |

### 2.2 输入契约

`ActionInput.song_time_ms` 必须是**歌曲播放位置**，由外部适配层从设备时钟
转换而来。**RhythmJudge 不执行 BLE 时间同步**，不接受原始设备时间。

```
delta_ms = action_song_time_ms - target_time_ms
```

负值 = 提前，正值 = 延后。

## 3. 谱面模型（BeatMap）

### 3.1 BeatNote

| 字段 | 类型 | 说明 |
|------|------|------|
| `note_id` | uint32 | 唯一标识 |
| `target_time_ms` | uint64 | 歌曲时间轴上的目标时刻 |
| `expected_action` | GestureLabel | 期望方向（Up/Down/Left/Right） |

### 3.2 验证不变量

构造时检查：
1. `expected_action != Unknown`（必须是有效方向）
2. `note_id` 全局唯一
3. 按 `target_time_ms` 非降序排列

任一不满足 → `valid() == false` 且内容清空，`RhythmJudge` 拒绝启动。

C5 **不生成谱面**（E 组职责），只消费与验证。

## 4. 节奏判定

### 4.1 时间窗口（默认值，未经过真实游玩校准）

| 判定 | 条件（绝对误差） | 默认窗口 | 默认得分 |
|------|------------------|----------|----------|
| Perfect | ≤ perfect_window | 120 ms | 1000 |
| Great | ≤ great_window | 220 ms | 700 |
| Good | ≤ good_window | 350 ms | 400 |
| Miss | 超出 good_window | — | 0 |

窗口必须严格递增：`0 < perfect < great < good`，构造时校验。

### 4.2 边界语义

- `|delta| == perfect_window` → Perfect（闭区间）
- `|delta| == good_window` → Good（仍可命中）
- `|delta| == good_window + 1` → 超时，由 `advance_song_time` 结算为 Miss

## 5. 动作匹配规则

### 5.1 匹配流程

1. **状态检查**：仅 `Running` 状态处理动作；`Idle`/`Paused`/`Finished` 返回对应状态。
2. **事件去重**：`event_id` 已处理 → `RejectedDuplicate`。事件在去重检查后即标记已消费，**无论后续是否命中**。
3. **方向过滤**：`label == Unknown` → `RejectedNoMatch`。
4. **候选选择**：在所有 `Pending` 且 `expected_action == label` 的音符中，选 `|delta|` 最小者。等距时选数组中靠前的（`target_time` 较早，因谱面已排序）——**确定性**。
5. **窗口检查**：最小 `|delta| > good_window` → `RejectedNoMatch`（不命中，不扣分）。
6. **命中**：判定等级，标记音符 `Hit`，更新分数/combo/计数。

### 5.2 消费与去重保证

- 每个事件最多消费一次（`processed_events_` 集合）。
- 每个音符最多判定一次（`Hit`/`Missed` 后不再 `Pending`）。
- 重复事件 → `RejectedDuplicate`，不影响分数。
- 未匹配动作 → `RejectedNoMatch`，**不中断 combo、不扣分**。

## 6. 超时结算

`advance_song_time(song_time_ms, misses)`：
- 仅 `Running` 状态结算；`Paused` 返回 `Paused` 且不结算。
- 歌曲时间回退 → `RejectedInvalid`。
- 对每个 `Pending` 音符，若 `song_time - target > good_window`，标记 `Missed`，
  combo 清零，追加到 `misses`。

**暂停期间不产生 Miss**：`Paused` 状态下 `advance_song_time` 直接返回，不检查
超时。恢复后按当前歌曲时间结算。

## 7. 歌曲结束结算

`finish_song(settlements)`：将所有剩余 `Pending` 音符结算为 `Miss`，状态置
`Finished`。**幂等**：已 `Finished` 再调用不产生新结算。

## 8. Combo 与分数

- 有效命中（Perfect/Great/Good）：`combo += 1`，`score += score_delta`。
- Miss：`combo = 0`，`score += miss_score`（默认 0）。
- `max_combo` 跟踪历史峰值。
- **不使用置信度乘以基础得分**：分数是确定性基础累加，仅与判定等级相关。

## 9. 多玩家

每个玩家使用独立的 `RhythmJudge` 实例。实例所有权归游戏引擎，生命周期为一
首歌。`reset(beatmap, player_id)` 开始新局，`reset()` 回到 `Idle`。无需实现
房间管理系统。

## 10. 状态机

```
Idle ──reset(beatmap)──> Running ──pause──> Paused ──resume──> Running
  │                         │                                      │
  └─────────────────────────┴─────────finish_song────────────────> Finished
```

- `Idle`：未开始，所有动作返回 `NotStarted`。
- `Running`：正常处理。
- `Paused`：动作与时间推进均被拒绝（返回 `Paused`）。
- `Finished`：所有操作返回 `Finished`，幂等。

## 11. 接口

```cpp
RhythmJudge judge(config);
judge.reset(beatmap, player_id);          // 开始
judge.process_action(action, out);        // 处理动作
judge.advance_song_time(t, misses);       // 推进时间，结算超时
judge.pause(); judge.resume();
judge.finish_song(settlements);           // 结束结算
judge.score(); judge.combo(); ...         // 查询
```

## 12. 已知限制与未验证部分

1. **真实 BLE/Unity 联调未验证**：时间同步由外部适配层负责，C5 未在真实
   BLE 链路下验证 `song_time_ms` 的转换精度与延迟补偿。
2. **窗口与分数未校准**：默认值是初始猜测，未经过真实游玩调优。
3. **仅支持单次方向动作**：不支持长按、持续动作、多方向同时命中。代码结构
   允许后续扩展（`NoteStatus` 可增加状态，`BeatNote` 可增加字段）。
4. **等距候选选较早音符**：确定性策略，但真实游玩中等距罕见，策略合理性
   待验证。
5. **乱序动作**：动作 `song_time` 不要求单调（允许乱序到达），按时间距离匹配。
   但极端乱序可能匹配到非预期音符——由外部适配层尽量保序。
6. **无惩罚机制**：Miss 不扣分（`miss_score=0`），未实现连击中断惩罚倍数。
   后续可扩展。
7. **合成数据测试**：测试使用确定性合成事件，验证算法逻辑，**不等同于真实
   游玩或硬件验证**。

## 13. 测试覆盖

`test_rhythm_judge.cpp` 共 17 个测试用例：

- Perfect/Great/Good/Miss 四档
- 窗口上下边界（120/121/220/221/350/351）
- 提前/延后对称
- 正确/错误方向
- 事件不重复得分
- 音符不重复得分
- 相邻同方向依次匹配
- 等距多候选确定性选择
- 超时自动 Miss
- 暂停不结算
- reset 无残留
- 玩家分数隔离
- 乱序/重复/无效输入（坏配置、时间回退、无效谱面）
- 歌曲结束完整结算（幂等）
- 确定性重放
- Unknown 方向不匹配
- 未匹配动作不破坏 combo/不重复扣分
