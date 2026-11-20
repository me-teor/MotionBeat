# SF32LB52 ML Gesture4 实时 IMU 集成报告

| 项目 | 值 |
|------|-----|
| 报告日期 | 2026-11-19 |
| 阶段 | 第三阶段：清理 + 修复 + 实时 IMU 集成 |
| 分支 | feat/watch-ml-gesture4 |
| 前置报告 | watch_ml_gesture4_model_port_report.md, watch_ml_gesture4_model_port_review.md |
| 结论 | **PASS_WITH_LIMITATIONS**（PC 测试全通过，固件构建 BLOCKED） |

---

## 1. 执行摘要

本阶段完成三项清理/修复任务（C1-C3）和四项实时 IMU 集成任务（5.1-5.4），全部 PC 测试通过。固件实际构建因 SDK 不可用而 BLOCKED，代码级验证通过。

### 测试结果

| 测试套件 | 测试数 | 通过 | 失败 |
|----------|--------|------|------|
| 原始 PC 测试（含 C2 修复） | 86 | 86 | 0 |
| 实时管道 PC 测试 | 127 | 127 | 0 |
| **合计** | **213** | **213** | **0** |

---

## 2. C1：清理构建产物

### 执行内容

1. 删除 5 个构建产物：
   - `gesture_model.o` (10,474 B)
   - `gesture_features.o` (4,172 B)
   - `gesture_infer.o` (2,943 B)
   - `test_gesture_pc.o` (26,479 B)
   - `test_gesture_pc.exe` (116,532 B)

2. 更新 `.gitignore`，新增规则：
   ```
   *.o
   *.obj
   *.exe
   *.a
   *.so
   *.dll
   ```

### 验证

- `git check-ignore` 确认 `*.o` 和 `*.exe` 被覆盖
- 6 个源/数据文件保留（.c, .h, .py, .json, .sh）
- 后续测试运行生成的 .o/.exe 不再出现在 `git status` 中

---

## 3. C2：修复两个问题

### 3.1 P2-02：NaN/Infinity 输入检查

**问题**：`mb_gesture_extract_features()` 不检查输入是否为有限值，NaN/Infinity 会传播到所有特征并产生垃圾输出。

**修复**（`gesture_features.c`）：

```c
/* 在现有参数检查之后、特征计算之前插入 */
if (!(sample_hz > 0.0f) || !isfinite(sample_hz)) return -3;

for (i = 0; i < sample_count; ++i) {
    if (!isfinite(samples[i].ax_g) || !isfinite(samples[i].ay_g) ||
        !isfinite(samples[i].az_g) || !isfinite(samples[i].gx_dps) ||
        !isfinite(samples[i].gy_dps) || !isfinite(samples[i].gz_dps))
        return -5;
}
```

- 使用 C99 `isfinite()` 宏（`<math.h>`）
- 返回码 `-5` 表示非有限输入
- `sample_hz` 为 +Infinity 时也返回 `-3`（原检查仅捕获 NaN 和负值）
- `push_raw` 路径不可能产生 NaN（int16 → float 转换始终有限）
- 流式 `push` 路径的 NaN 在 `infer_run` → `extract_features` 时被拒绝

### 3.2 P2-03：reset 清除窗口历史

**问题**：`mb_gesture_infer_reset()` 仅置 `count=0`，未清零 `window` 数组，旧样本残留。

**修复**（`gesture_infer.c`）：

```c
void mb_gesture_infer_reset(mb_gesture_infer_ctx_t *ctx)
{
    if (ctx == 0) return;
    memset(ctx->window, 0, sizeof(ctx->window));
    ctx->count = 0;
}
```

- 清零整个窗口数组（73 × 28 = 2,044 字节）
- 保留 `sample_hz`（配置参数，非运行状态）
- reset 后 push 从 `window[0]` 开始，无残留数据

### 3.3 新增测试（17 项）

| 测试函数 | 测试数 | 覆盖内容 |
|----------|--------|----------|
| `test_abnormal_nan_inf_input` | 7 | NaN/±Inf 在各轴、首样本、sample_hz |
| `test_abnormal_nan_streaming` | 1 | 流式 push NaN → infer_run 拒绝 |
| `test_reset_clears_window` | 9 | reset 前后窗口内容、sample_hz 保留、新 push |

---

## 4. C3：SF32LB52 实际构建验证

### 工具链可用性

| 工具 | 状态 |
|------|------|
| `$SIFLI_SDK` | 空（未设置） |
| `scons` | 未找到 |
| `arm-none-eabi-gcc` | 未找到 |
| `gcc` (MinGW) | 可用（仅 PC 测试） |

**结论**：实际固件构建 **BLOCKED**（SDK 不可用）

### 代码级验证

| 检查项 | 结果 |
|--------|------|
| `src/SConscript` 使用 `Glob('*.c')` | 确认自动包含所有 .c |
| `src/` 下 .c 文件数 | 9 个（含 3 个 gesture_*.c + gesture_rt.c） |
| `main()` 冲突 | 无（gesture 文件无 main 函数） |
| 导出符号前缀 | 全部 `mb_gesture_*`，无冲突 |
| `mb_get_axis` | static，文件局部，无链接冲突 |
| 模型常量名 | `mb_gesture_nodes`, `mb_gesture_tree_roots`，唯一 |

---

## 5. 实时 IMU 数据接入（5.1）

### 固件 IMU 接口分析

| 属性 | 值 | 来源 |
|------|-----|------|
| 传感器 | LSM6DS3TR-C（复用 LSM6DSL 驱动） | main.c:162 |
| 总线 | I2C3 (PA40=SCL, PA39=SDA) | main.c:155-156 |
| 采样函数 | `mb_sample()` | main.c:215 |
| 采样周期 | 20 ms 名义，实测 21 ms (47.62 Hz) | main.c:42, 注释 313 |
| 加速度单位 | mg (0.001 g)，int16 | main.c:233-236 |
| 陀螺仪单位 | 0.1 dps，int16（从 mdps 转换） | main.c:123-126, 238-241 |
| 加速度量程 | ±2g (2000 mg) 默认 | main.c:37 |
| 陀螺仪量程 | ±2000 dps 默认 | main.c:33 |
| 轴顺序 | x/y/z 直接从传感器，无重映射 | main.c:234-241 |
| 时间戳 | `rt_tick_get()` 折算毫秒，采样前取 | main.c:137-144, 220 |

### 单位转换路径

```
固件帧 (int16)          模型输入 (float)
ax mg ──÷1000──→ ax_g (g)        mb_gesture_mg_to_g()
gx 0.1dps ──÷10──→ gx_dps (dps)  mb_gesture_deci_dps_to_dps()
```

`mb_gesture_infer_push_raw()` 正好匹配此转换，无需额外代码。

### 佩戴方向

固件未做轴重映射，模型训练数据也来自同一传感器方向，因此轴顺序一致，无需补偿。

---

## 6. 实时滑动窗口（5.2）

### 实现方式

实时管道模块 `gesture_rt.c` 封装 `gesture_infer` 的滑动窗口：

- **窗口大小**：73 样本 × 6 轴（由 `MB_GESTURE_WINDOW_SIZE` 定义）
- **缓冲区**：固定长度静态数组，包含在 `mb_gesture_rt_ctx_t` 中
- **溢出处理**：窗口满后自动滑动（由 `gesture_infer` 的 memmove 实现）
- **reset**：清零整个窗口 + count，保留 sample_hz 配置

### 采样间隔异常检测

```c
uint32_t expected = (uint32_t)(1000.0f / ctx->config.sample_hz);  /* ~21 ms */
uint32_t threshold = (expected * 384) >> 8;                        /* ×1.5 ≈ 31 ms */
if (gap > threshold) ctx->diag.sample_gaps++;
if (gap > ctx->config.sample_timeout_ms) {
    mb_gesture_infer_reset(&ctx->infer);
    ctx->diag.window_resets++;
}
```

- 正常间隔（~21 ms）：不计数
- 间隔 > 1.5×期望（~31 ms）：`sample_gaps++`
- 间隔 > `sample_timeout_ms`（默认 500 ms）：自动 reset 窗口

### 环形缓冲区说明

当前使用 `gesture_infer` 的 memmove 方式（O(73) 每样本）。环形缓冲区优化列为 P2 延后项：
- memmove 成本：73 × 28 = 2,044 字节/样本 × 47 Hz ≈ 96 KB/s，Cortex-M33 可忽略
- 改为环形缓冲区需修改 `mb_gesture_infer_ctx_t` 结构体布局（API 变更），不在本阶段范围

---

## 7. 实时推理（5.3）

### 推理调度

`mb_gesture_rt_poll()` 实现可配置推理频率：

```c
/* 窗口未满 → 不推理 */
if (!mb_gesture_infer_ready(&ctx->infer)) return 0;

/* 推理间隔控制 */
if (ctx->config.infer_period_ms > 0 && ctx->diag.total_inferences > 0) {
    if (since_last < ctx->config.infer_period_ms) return 0;
}

/* 执行推理 + 计时 */
t0 = mb_rt_tick_us();
rc = mb_gesture_infer_run(&ctx->infer, result);
t1 = mb_rt_tick_us();
```

- `infer_period_ms = 0`：窗口满后每次 poll 都推理（最高频率 ~47 Hz）
- `infer_period_ms = 200`：至多每 200 ms 推理一次（5 Hz）
- 推理失败（rc ≠ 0）计入 `invalid_inputs`，不返回结果

### 推理耗时测量

使用 `clock()` (C99 `<time.h>`) 测量推理耗时：
- PC：分辨率受 `CLOCKS_PER_SEC` 限制（MinGW 为 1 ms），快速推理可能显示 0
- Cortex-M33：推理 ~5-10 ms，`clock()` 分辨率足够
- 诊断字段：`infer_min_us`, `infer_max_us`, `infer_total_us`（平均值）

---

## 8. 实时数据诊断（5.4）

### 诊断字段

```c
typedef struct {
    uint32_t total_samples;      /* 总采样数 */
    uint32_t total_inferences;   /* 总推理次数 */
    uint32_t pred_counts[5];     /* 各类预测次数 */
    uint32_t invalid_inputs;     /* 非法输入数（推理失败） */
    uint32_t sample_gaps;        /* 采样间隔异常数 */
    uint32_t window_resets;      /* 窗口重置次数 */
    uint32_t infer_min_us;       /* 最小推理耗时 */
    uint32_t infer_max_us;       /* 最大推理耗时 */
    uint64_t infer_total_us;     /* 平均推理耗时（get_diag 计算） */
    int      last_class_id;      /* 最近预测类别 */
    float    last_confidence;    /* 最近置信度 */
    uint32_t last_sample_ms;     /* 最近采样时间戳 */
    uint32_t last_infer_ms;      /* 最近推理时间戳 */
    uint8_t  window_fill;        /* 窗口填充数 0-73 */
} mb_gesture_rt_diag_t;
```

### 日志影响

诊断数据在 `push_raw` 和 `poll` 中同步更新，仅整数加法，不影响采样时序。`get_diag` 仅复制结构体，无锁无阻塞。

---

## 9. 模块 API

### gesture_rt.h 接口

```c
void mb_gesture_rt_default_config(mb_gesture_rt_config_t *config);
void mb_gesture_rt_init(mb_gesture_rt_ctx_t *ctx, const mb_gesture_rt_config_t *config);
void mb_gesture_rt_push_raw(mb_gesture_rt_ctx_t *ctx, uint32_t timestamp_ms,
                            int16_t ax_mg, int16_t ay_mg, int16_t az_mg,
                            int16_t gx_deci_dps, int16_t gy_deci_dps, int16_t gz_deci_dps);
int  mb_gesture_rt_poll(mb_gesture_rt_ctx_t *ctx, mb_gesture_result_t *result);
void mb_gesture_rt_reset(mb_gesture_rt_ctx_t *ctx);
void mb_gesture_rt_get_diag(const mb_gesture_rt_ctx_t *ctx, mb_gesture_rt_diag_t *diag);
```

### 固件集成方式（未修改 main.c）

在 main.c 主循环中 `mb_sample()` 成功后调用：

```c
mb_gesture_rt_push_raw(&g_rt_ctx, frame.t_ms,
                       frame.ax, frame.ay, frame.az,
                       frame.gx, frame.gy, frame.gz);
mb_gesture_result_t result;
if (mb_gesture_rt_poll(&g_rt_ctx, &result)) {
    /* result.class_id, result.confidence 可用 */
    /* 可触发 BLE ACTION_EVENT 或其他动作 */
}
```

**注**：本阶段未修改 main.c，集成代码为示例。实际接线待审核通过后执行。

---

## 10. PC 模拟实时数据流测试

### 测试文件

`firmware/sf32lb52/tests/pc_gesture/test_gesture_rt.c`（9 个测试函数，127 项断言）

### 测试覆盖

| 测试函数 | 断言数 | 覆盖内容 |
|----------|--------|----------|
| `test_rt_basic_streaming` | 5 | 5 类手势流式推送 + 推理 |
| `test_rt_window_fill_progress` | 77 | 窗口逐步填充 + 满窗触发推理 |
| `test_rt_sample_gap_detection` | 8 | 间隔检测 + 超时自动 reset |
| `test_rt_infer_period` | 3 | 可配置推理频率 |
| `test_rt_diagnostics` | 12 | 全诊断字段验证 |
| `test_rt_reset` | 7 | reset 清状态 + 不产生 gap |
| `test_rt_continuous_stream` | 3 | 连续流 123 样本 + 51 次推理 |
| `test_rt_null_safety` | 8 | NULL 指针安全 |
| `test_rt_all_classes` | 5 | 5 类均通过流式识别 |

### 关键验证结果

- 5 类手势（NONE/UP/DOWN/LEFT/RIGHT）流式识别与 one-shot 结果一致
- 窗口填充 0→73 过程中不触发推理，满窗后触发
- 采样间隔 >31ms 检测为 gap，>500ms 触发自动 reset
- reset 后 `have_last_sample` 清零，首样本不产生 gap
- 连续流 123 样本产生 51 次推理（样本 73-122），全部分类为 NONE

---

## 11. 资源占用

### 代码大小（PC x86_64 gcc -O2，`size` 工具）

| 模块 | text (B) | data (B) | bss (B) |
|------|----------|----------|---------|
| gesture_model.o | 9,380 | 64 | 0 |
| gesture_features.o | 3,276 | 0 | 0 |
| gesture_infer.o | 1,412 | 0 | 0 |
| **gesture_rt.o** | **1,268** | **0** | **0** |
| **合计** | **15,336** | **64** | **0** |

- 本阶段新增 gesture_rt.o：+1,268 B text
- ARM Cortex-M33 估算：ROM ~15-16 KB，静态 RAM ~20 B

### 运行时内存

| 结构体 | 大小 | 说明 |
|--------|------|------|
| `mb_gesture_rt_config_t` | 12 B | 配置（sample_hz + 2 个 uint32） |
| `mb_gesture_rt_diag_t` | ~76 B | 诊断统计 |
| `mb_gesture_rt_ctx_t` | ~2,152 B | 完整上下文（含 infer_ctx 2,052 B） |
| 特征向量 | 260 B | 65 × float（栈上临时） |
| 概率向量 | 20 B | 5 × float（栈上临时） |

- 运行时 RAM：ctx 2,152 B + 栈 ~780 B = **~2.9 KB**
- 推理时间：PC <0.1 ms，Cortex-M33 估算 ~5-10 ms

---

## 12. 文件清单

### 新增文件

| 文件 | 行数 | 说明 |
|------|------|------|
| `firmware/sf32lb52/src/gesture_rt.h` | 73 | 实时管道接口 |
| `firmware/sf32lb52/src/gesture_rt.c` | 134 | 实时管道实现 |
| `firmware/sf32lb52/tests/pc_gesture/test_gesture_rt.c` | 280 | 实时管道 PC 测试 |
| `firmware/sf32lb52/tests/pc_gesture/build_and_run_rt.sh` | 16 | 构建脚本 |

### 修改文件

| 文件 | 修改内容 |
|------|----------|
| `firmware/sf32lb52/src/gesture_features.c` | +8 行：NaN/Infinity 输入检查 |
| `firmware/sf32lb52/src/gesture_infer.c` | +1 行：reset 清零窗口 |
| `firmware/sf32lb52/tests/pc_gesture/test_gesture_pc.c` | +100 行：17 项新测试 |
| `.gitignore` | +6 行：*.o *.obj *.exe *.a *.so *.dll |

### 删除文件

5 个构建产物（.o × 4 + .exe × 1）

---

## 13. 已知限制与延后项

| 编号 | 描述 | 严重性 | 处置 |
|------|------|--------|------|
| P2-01 | 测试窗口全部来自训练集，无泛化验证 | P2 | 需独立采集验证集 |
| P2-04 | memmove O(n) 每样本，可改环形缓冲区 | P2 | 延后（需 API 变更） |
| P2-05 | gen_test_data.py 含硬编码临时路径 | P2 | 延后 |
| P2-06 | double sqrt 在 Cortex-M33 软件模拟 | P2 | 可改 float sqrtf |
| P2-07 | labels 数组可能放 RAM 而非 ROM | P2 | 需加 const 修饰 |
| L-01 | 固件实际构建 BLOCKED（SDK 不可用） | 阻塞 | 需 SDK 环境 |
| L-02 | main.c 未接线（按规格不修改） | 待集成 | 审核后执行 |
| L-03 | clock() 在 PC 分辨率不足（1ms） | 低 | 固件上不影响 |
| L-04 | BLE ACTION_EVENT 未实现 | 待集成 | 不在本阶段范围 |
| L-05 | 动作去抖/冷却状态机未实现 | 待集成 | 不在本阶段范围 |

---

## 14. 验收结论

### 通过项

- ✅ C1：构建产物已清理，.gitignore 已更新
- ✅ C2：NaN/Infinity 输入被拒绝（返回 -5），reset 清零窗口
- ✅ C2：17 项新测试永久加入测试套件
- ✅ C3：代码级构建验证通过（符号无冲突，Glob 自动包含）
- ✅ 5.1：IMU 接口分析完成，单位转换路径确认
- ✅ 5.2：实时滑动窗口 + 间隔检测 + 超时 reset
- ✅ 5.3：可配置推理频率，窗口满后才推理
- ✅ 5.4：完整诊断（采样/推理/分类/耗时/异常）
- ✅ PC 测试：213/213 通过（86 原始 + 127 实时）

### 未通过/限制项

- ⚠️ C3：固件实际构建 BLOCKED（SDK 不可用）
- ⚠️ L-02：main.c 未接线（按规格不修改，待审核后集成）

### 最终结论

**PASS_WITH_LIMITATIONS**

PC 端功能全验证通过，固件构建待 SDK 环境确认。代码已就绪，可进入审核。
