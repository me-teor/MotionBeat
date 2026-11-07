# Part E → 游戏端 / C5 接口

## 1. 默认公开谱面 `chart.v1`

```json
[
  { "time": 12.345, "action": "UP" },
  { "time": 12.845, "action": "LEFT" }
]
```

- 顶层非空数组，每条**仅**有 `time` / `action`。
- `time` 是有限、非负的 JSON 数字，表示歌曲开始后的绝对秒数，严格递增。不是从第一条事件开始计时，不是设备时钟。
- `action` 仅为 `UP`、`DOWN`、`LEFT`、`RIGHT`。
- 生成器额外保证至少 0.14 秒动作间隔；通用校验器检查契约合法性，不强制人工谱面也使用此编排阈值。
- `chart.schema.json` 检查结构；严格时间顺序还需 `validate_chart` 或加载器检查。

游戏端应使用歌曲播放位置 / 校准过的 DSP 时钟，暂停时停止推进，不能直接将 BLE 接收时间或 IMU 设备时间当歌曲时间。Unity `JsonUtility` 不支持直接反序列化顶层数组，可在内存中包裹数组，或使用支持数组的 JSON 库。

目前 `pc-game/` 尚未实现实际加载器。本 PR 仅保证数据形状和 C5 枚举对齐，不宣称已有 Unity 解析器可以直接加载。

## 2. 实验配置 `chart.extended.v1`

`--action-profile extended` 保留 `CIRCLE_CW` / `CIRCLE_CCW`，JSON 形状相同，但使用独立 schema 和 meta 契约标记。

当前 `algorithms/cpp/include/motionbeat/types.hpp` 的 `GestureLabel` 没有圆形动作，C5 只消费 `Up/Down/Left/Right`。因此实验谱面**不得**接入当前 C5；需要识别端、动作枚举、游戏加载器与评分共同升级后再接入。默认配置不是实验配置。

## 3. C5 目标适配 `c5-targets.v1`

调用 `export_c5_targets(chart)`，或 CLI `--c5-out targets.json` 得到：

```json
[
  { "note_id": 0, "target_time_ms": 12345, "expected_action": "Up" },
  { "note_id": 1, "target_time_ms": 12845, "expected_action": "Left" }
]
```

| 公开谱面 | 适配数据 | C++ 运行时 |
|---|---|---|
| 数组索引 | 从 0 开始的唯一 `note_id` | `BeatNote.note_id` (`uint32_t`) |
| `time` 秒 | `target_time_ms` 毫秒，十进制 half-up 取整 | `BeatNote.target_time_ms` (`uint64_t`) |
| `UP/DOWN/LEFT/RIGHT` | `Up/Down/Left/Right` 枚举拼写 | `GestureLabel::Up/Down/Left/Right` |

示例 `12.3445s → 12345ms`。转换不减去首条事件时间，也不叠加设备时钟。超过整数范围、未知动作、圆形动作或毫秒量化后时间重合会拒绝。

**C5 目前不读取这份 JSON。** 外部加载层须验证 `c5.schema.json`，将字符串显式映射到 `GestureLabel`，构造 `std::vector<BeatNote>`，再构造 `BeatMap` 并检查 `valid()`。不要用未校验的整数强制转换 enum。

现有 `BeatMap` 接受非降序目标时间；E 适配器更严格地要求毫秒时间严格递增，避免单动作谱面量化碰撞。本 PR 不修改 C5 源码、评分窗口或时钟策略。

## 4. 可选 meta

`*.meta.json` 含 `tool` / `source` / `config` / `analysis` / `phrases` / `sections` / `event_meta` / `stats`。

- `event_meta.time/action` 与公开谱面逐条一致。
- `original_action` 是兼容映射及连续动作修复前的动机动作；不用于评分。
- `source.audio` 可能是本机路径。分享真实歌曲的 meta 前应检查路径和版权；合成示例已改成 basename。
- meta 仅供编辑、分析和将来的 UI 使用，游戏评分以公开谱面为准。
- `--no-meta` 不输出新 meta，不删除已有文件；人工修改 JSON 后，旧 meta 可能失效。

## 5. 联调检查

1. 游戏加载器拒绝空数组、非法字段、无效动作、重复/倒序时间及非有限数字。
2. C5 适配后的目标毫秒仍与歌曲时钟对齐，暂停后恢复不跳时。
3. 设备时间经外部同步后才转为 `ActionInput.song_time_ms`。
4. 删除 meta 后游戏仍可加载公开谱面；实验动作不得静默进入 C5。
5. 使用真实设备记录延迟、误判和疲劳感，再决定是否调整谱面密度及动作间隔。
