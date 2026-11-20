# Phase 4：手势动作状态机交付报告

> **项目**：MotionBeat SF32LB52 智能手表固件 ML 手势识别集成
> **阶段**：Phase 4 — 纯 C99 手势动作状态机
> **分支**：`feat/watch-ml-gesture4`
> **基线**：HEAD = 3a385d0（Phase 3.1 R4 验收通过）
> **日期**：2026-11-19
> **状态**：✅ 交付完成，等待人工审核

---

## 1. 交付物清单

| 文件 | 类型 | 行数 | 说明 |
|------|------|------|------|
| `firmware/sf32lb52/src/gesture_state_machine.h` | 新增 | 100 | 状态机接口定义 |
| `firmware/sf32lb52/src/gesture_state_machine.c` | 新增 | 231 | 状态机实现 |
| `firmware/sf32lb52/src/main.c` | 修改 | +49 行 | 推理链路集成 |
| `firmware/sf32lb52/tests/pc_gesture/test_gesture_state_machine.c` | 新增 | 715 | 36 个测试函数 |
| `firmware/sf32lb52/tests/pc_gesture/build_and_run_sm.sh` | 新增 | 13 | 构建脚本 |

---

## 2. 状态机设计

### 2.1 状态转移图

```
                    持续 NONE ≥ arm_duration_ms
  WAIT_NEUTRAL ────────────────────────────────→ ARMED
       ↑                                           │
       │ 异常/无效/时间断层                         │ 识别到方向
       │                                           ↓
       │         NONE 取消                       CANDIDATE
       │ ←─────────────────────────────────────    │
       │                                           │ 同方向持续 ≥ confirm_duration_ms
       │                                           ↓
       │  NONE ≥ release_duration_ms            LATCHED
       │  AND since_event ≥ cooldown_ms            │
       └───────────────────────────────────────    │
                  → ARMED                          │ 持续方向: 不重复触发
                                                 (LATCHED)
```

### 2.2 四状态定义

| 状态 | 含义 | 进入条件 | 退出条件 |
|------|------|----------|----------|
| `WAIT_NEUTRAL` | 初始/重置态，等待稳定静止 | 初始化、异常、reset | 持续 NONE ≥ arm_duration_ms |
| `ARMED` | 已武装，等待方向出现 | WAIT_NEUTRAL 中 NONE 达标 | 识别到方向 → CANDIDATE |
| `CANDIDATE` | 候选态，方向去抖确认 | ARMED 中识别到方向 | 确认 → LATCHED；NONE → ARMED |
| `LATCHED` | 锁定态，已触发事件，等待释放 | CANDIDATE 确认达标 | NONE ≥ release + cooldown → ARMED |

### 2.3 默认配置参数

| 参数 | 默认值 | 说明 |
|------|--------|------|
| `arm_duration_ms` | 300 | 武装所需持续 NONE 时间 |
| `confirm_duration_ms` | 150 | 方向确认所需持续时间 |
| `release_duration_ms` | 200 | 释放所需持续 NONE 时间 |
| `cooldown_ms` | 300 | 事件后冷却时间 |

### 2.4 事件结构

```c
typedef struct {
    int      direction;                  /* 1=UP 2=DOWN 3=LEFT 4=RIGHT */
    uint32_t event_timestamp_ms;         /* 事件触发时间戳 */
    uint32_t source_window_timestamp_ms; /* 推理窗口时间戳 */
    float    confidence;                 /* 推理置信度 */
    uint32_t sequence;                   /* 事件序号，从 1 开始 */
} mb_gesture_event_t;
```

### 2.5 诊断统计

```c
typedef struct {
    uint32_t state_transitions;    /* 状态转移次数 */
    uint32_t candidate_count;      /* 进入 CANDIDATE 次数 */
    uint32_t confirmed_count;      /* 确认触发次数 */
    uint32_t cancelled_count;      /* 候选取消次数 */
    uint32_t release_count;        /* 释放次数 */
    uint32_t cooldown_rejects;     /* 冷却期拒绝次数 */
    uint32_t duplicate_blocks;     /* LATCHED 下重复方向计数 */
    uint32_t time_anomalies;       /* 时间异常计数 */
    uint32_t invalid_predictions;  /* 无效推理计数 */
    uint32_t event_counts[4];      /* 各方向事件计数 [UP,DOWN,LEFT,RIGHT] */
} mb_gesture_sm_diag_t;
```

---

## 3. 实现要点

### 3.1 时间处理（P4-04）

- 使用 `uint32_t` 毫秒时间戳，减法天然处理回绕
- 重复时间戳：检测到 `infer_ts_ms == last_infer_ts_ms` 时计 `time_anomalies++`，丢弃该样本
- 时间倒退：`uint32_t` 减法产生大正值，由最大间隔检查捕获
- 时间断层：间隔 > `MB_GESTURE_SM_MAX_GAP_MS`（10000ms）时，进入 `WAIT_NEUTRAL` 重新武装
- 无效推理（`valid=0`）或非法类别（`class_id < 0 || > 4`）：计 `invalid_predictions++`，进入 `WAIT_NEUTRAL`

### 3.2 去抖逻辑（P4-02）

- ARMED 下识别到方向 → CANDIDATE，记录 `candidate_direction` 和 `candidate_start_ms`
- CANDIDATE 下同一方向持续 → 累计 `cand_dur = infer_ts - candidate_start`
- `cand_dur >= confirm_duration_ms` 时确认触发，产生事件，进入 LATCHED
- CANDIDATE 下方向变化 → 重新计时，`candidate_count++`
- CANDIDATE 下 NONE → 取消候选，`cancelled_count++`，回到 ARMED

### 3.3 冷却与释放（P4-03）

- LATCHED 下持续方向 → `duplicate_blocks++`，不重复触发
- LATCHED 下 NONE → 累计 `none_dur`，同时计算 `since_event = infer_ts - latched_event_ms`
- 释放条件：`none_dur >= release_duration_ms AND since_event >= cooldown_ms`
- 仅释放达标但冷却未达标 → `cooldown_rejects++`，保持 LATCHED
- 两者均达标 → `release_count++`，回到 ARMED

### 3.4 NULL 安全

所有公共函数对 NULL 指针做防御性检查：
- `init(NULL, cfg)` / `init(ctx, NULL)`：安全返回，NULL config 时用默认配置
- `update(NULL, ...)`：安全返回
- `poll_event(NULL, ev)` / `poll_event(ctx, NULL)`：返回 0
- `reset(NULL)`：安全返回
- `get_state(NULL)`：返回 `WAIT_NEUTRAL`
- `get_diag(NULL, diag)` / `get_diag(ctx, NULL)`：安全返回

### 3.5 reset 语义

`mb_gesture_sm_reset()` 清除运行时状态但**保留配置和诊断统计**：
- 保存 `config` 和 `diag` → memset 清零 → 恢复 `config` 和 `diag`
- 状态回到 `WAIT_NEUTRAL`，需要重新武装

---

## 4. main.c 集成（P4-05）

### 4.1 修改点

| 位置 | 修改内容 |
|------|----------|
| 头文件 | `#include "gesture_state_machine.h"` |
| 全局变量 | `static mb_gesture_sm_ctx_t g_gesture_sm_ctx;` |
| 初始化 | `main()` 中 gesture_rt_init 后调用 `mb_gesture_sm_init()` |
| 推理回调 | `mb_gesture_rt_poll()` 成功后调用 `mb_gesture_sm_update()` |
| 事件轮询 | `mb_gesture_sm_poll_event()` 获取动作事件并输出日志 |
| 周期诊断 | 每 1000 帧输出状态机诊断统计 |

### 4.2 调用链

```
mb_sample() → mb_gesture_rt_push_raw()
            → mb_gesture_rt_poll() [窗口满时推理]
            → mb_gesture_sm_update(class_id, confidence, last_infer_ms, valid=1)
            → mb_gesture_sm_poll_event() → [GestureSM] EVENT 日志
```

### 4.3 不破坏 Phase 3.1 调用链

- `mb_gesture_rt_push_raw()` 和 `mb_gesture_rt_poll()` 调用顺序不变
- 状态机更新在 poll 成功后，不影响原有推理管道
- 原有诊断输出保留，新增状态机诊断输出

---

## 5. 测试结果（P4-07）

### 5.1 状态机测试

| 类别 | 测试编号 | 测试数 | 断言数 | 结果 |
|------|----------|--------|--------|------|
| 基础分类 | 1-5 | 5 | 18 | ✅ |
| 去抖 | 6-10 | 5 | 12 | ✅ |
| 重复触发 | 11-14 | 4 | 12 | ✅ |
| 释放 | 15-17 | 3 | 4 | ✅ |
| 冷却 | 18-21 | 4 | 9 | ✅ |
| 异常 | 22-27 | 6 | 13 | ✅ |
| 稳定性 | 28-32 | 5 | 11 | ✅ |
| 额外 | 33-36 | 4 | 34 | ✅ |
| **合计** | | **36** | **113** | **✅ ALL PASS** |

### 5.2 全套测试无回归

| 测试套件 | 测试数 | 结果 |
|----------|--------|------|
| 原始 PC 测试 (test_gesture_pc) | 86 | ✅ ALL PASS |
| 实时管道测试 (test_gesture_rt) | 204 | ✅ ALL PASS |
| 状态机测试 (test_gesture_state_machine) | 113 | ✅ ALL PASS |
| **合计** | **403** | **✅ ALL PASS** |

### 5.3 测试覆盖的关键场景

- ✅ 四方向（UP/DOWN/LEFT/RIGHT）正确触发
- ✅ 单次预测不触发（去抖）
- ✅ 持续方向只触发一次（LATCHED 抑制）
- ✅ NONE 取消候选
- ✅ 释放门限边界
- ✅ 冷却门限边界
- ✅ 释放达标但冷却未达标时不触发
- ✅ 释放和冷却均达标时允许下一次动作
- ✅ 无效类别（7, -1）不触发并计数
- ✅ 重复时间戳不触发并计数
- ✅ 时间倒退不触发并计数
- ✅ 时间断层（>10s）要求重新武装
- ✅ reset 清除候选但保留配置和诊断
- ✅ 时间戳回绕（0xFFFFFFF0 附近）正确处理
- ✅ 多次连续动作（4 轮）正确触发 4 次
- ✅ 四方向交替触发
- ✅ 1000 个 NONE 无误触发
- ✅ 200 个持续方向只触发 1 次
- ✅ 20 个连续无效输入不触发
- ✅ NULL 指针安全
- ✅ 事件消费后 ready 标志清除

---

## 6. 资源使用

### 6.1 代码大小

| 模块 | text (bytes) | data (bytes) | bss (bytes) |
|------|-------------|-------------|------------|
| gesture_state_machine.o | 1,272 | 0 | 0 |

### 6.2 运行时内存

| 结构体 | 大小 (bytes) | 说明 |
|--------|-------------|------|
| `mb_gesture_sm_config_t` | 16 | 配置（常量，可放 flash） |
| `mb_gesture_event_t` | 20 | 事件（临时） |
| `mb_gesture_sm_diag_t` | 52 | 诊断统计 |
| `mb_gesture_sm_ctx_t` | 132 | 上下文（静态全局） |

**状态机新增 RAM 占用：132 bytes**（一个全局 `g_gesture_sm_ctx`）

### 6.3 与 Phase 3.1 合计

| 模块 | text (bytes) |
|------|-------------|
| gesture_model.o | ~8,500 |
| gesture_features.o | ~3,500 |
| gesture_infer.o | ~2,000 |
| gesture_rt.o | 1,532 |
| **gesture_state_machine.o** | **1,272** |
| **合计 gesture 模块** | **~16,800** |

---

## 7. 固件构建状态

| 项目 | 状态 |
|------|------|
| SDK 可用性 | ❌ BLOCKED（$SIFLI_SDK 为空，scons/arm-none-eabi-gcc 未找到） |
| PC 编译 | ✅ gcc -std=c99 -O2 -Wall 无警告 |
| 真机构建 | ⚠️ 未验证（SDK 不可用） |

---

## 8. 约束遵守

| 约束 | 遵守 |
|------|------|
| 纯 C99，无 malloc | ✅ 全部静态内存 |
| 不修改模型参数/训练数据/特征定义 | ✅ 未触碰 |
| 不修改 BLE 协议 | ✅ 未实现 BLE ACTION_EVENT |
| 不修改 Unity 工程/C++ 算法 | ✅ 未触碰 |
| 不执行 git 操作 | ✅ 未执行 |
| 保留原有 290 项测试 | ✅ 86+204 原有测试全部保留且通过 |
| 分支保护 | ✅ 在 feat/watch-ml-gesture4 分支 |

---

## 9. R4 P2 影响评估

Phase 3.1 R4 验收遗留 5 项 P2，已确认不影响 Phase 4 状态机正确性：

| P2 编号 | 描述 | 对 Phase 4 影响 |
|---------|------|----------------|
| P2-01 | sample_timeout_ms 检查路径为死代码 | 无影响：状态机独立于 RT 管道内部超时逻辑 |
| P2-02 | infer_total_us 字段名语义误导 | 无影响：状态机不使用该字段 |
| P2-03 | max_gap_ms=0 静默替换 | 无影响：状态机有自己的 MAX_GAP_MS=10000 |
| P2-04 | sample_timeout_ms reset 不更新 discontinuities | 无影响：状态机不依赖 discontinuities 计数 |
| P2-05 | 测试构建产物 | 无影响：已加入 .gitignore |

---

## 10. 已知限制

1. **真机未验证**：SDK 不可用，固件构建和真机测试未执行
2. **参数未调优**：默认参数（arm=300, confirm=150, release=200, cooldown=300）基于工程经验，需真机实测调整
3. **无 BLE 事件输出**：动作事件仅通过 `rt_kprintf` 日志输出，BLE ACTION_EVENT 未实现（按约束不实现）
4. **单线程假设**：状态机设计假设单线程主循环调用，无并发保护

---

## 11. 后续建议

1. **真机调参**：在真机上采集实际手势数据，调整 arm/confirm/release/cooldown 参数
2. **BLE 集成**：实现 BLE ACTION_EVENT 协议，将动作事件通过 BLE 通知上位机
3. **多手势扩展**：如需支持复杂手势（如双击、长按），可在状态机中扩展状态
4. **功耗优化**：评估状态机对功耗的影响，必要时在非活跃状态降低推理频率

---

## 12. 结论

Phase 4 手势动作状态机已按规格完成全部 7 项交付要求：

- ✅ P4-01：状态机核心模块（4 状态，纯 C99，静态内存）
- ✅ P4-02：动作确认与去抖（confirm_duration_ms 去抖）
- ✅ P4-03：冷却与释放机制（release + cooldown 双门限）
- ✅ P4-04：异常处理（无效推理、时间异常、回绕处理）
- ✅ P4-05：main.c 集成（推理链路接入，不破坏 Phase 3.1）
- ✅ P4-06：诊断统计（10 项统计指标）
- ✅ P4-07：PC 独立测试（36 用例，113 断言，全部通过）

**全套 403 项测试通过，无回归。等待人工审核。**
