# SF32LB52 ML Gesture4 实时 IMU 手势识别独立验收报告

| 项目 | 值 |
|------|-----|
| 验收日期 | 2026-11-19 |
| 验收阶段 | R3（第三阶段独立验收） |
| 分支 | feat/watch-ml-gesture4 |
| HEAD | 3a385d0 |
| 被验收报告 | docs/reports/watch_ml_gesture4_realtime_imu_report.md |
| 验收性质 | 严格只读，未修改任何源文件 |
| 整体验收结论 | **PASS_WITH_LIMITATIONS** |

---

## 1. 独立审查范围

本轮验收对以下文件进行只读审查：

**生产代码**（4 模块 8 文件）：
- `firmware/sf32lb52/src/gesture_model.c/h`（第二阶段，未变更）
- `firmware/sf32lb52/src/gesture_features.c/h`（C2 修复）
- `firmware/sf32lb52/src/gesture_infer.c/h`（C2 修复）
- `firmware/sf32lb52/src/gesture_rt.c/h`（第三阶段新增）

**测试代码**：
- `firmware/sf32lb52/tests/pc_gesture/test_gesture_pc.c`（86 项）
- `firmware/sf32lb52/tests/pc_gesture/test_gesture_rt.c`（127 项）

**固件主循环**：
- `firmware/sf32lb52/src/main.c`（审查调用链，未修改）

**配置**：
- `.gitignore`（审查变更范围）

**审查项**：R3-01 调用链、R3-02 窗口正确性、R3-03 并发安全、R3-04 输入契约、R3-05 异常输入、R3-06 资源兼容、R3-07 Git 保护。

---

## 2. 实际调用链（R3-01）

### 审查方法

对 `firmware/sf32lb52/` 全目录搜索 `mb_gesture_rt_`、`mb_gesture_infer_push`、`gesture_rt` 等符号，确认调用关系。

### 审查结果

| 检查项 | 结果 | 证据 |
|--------|------|------|
| IMU 采样入口 | ✅ 存在 | main.c:215 `mb_sample()` 读取 LSM6DSL |
| `mb_gesture_rt_push_raw()` 调用位置 | ❌ **无** | main.c 中不调用，仅在 test_gesture_rt.c 中调用 |
| `mb_gesture_rt_poll()` 调用位置 | ❌ **无** | main.c 中不调用，仅在 test_gesture_rt.c 中调用 |
| 推理结果获取方式 | ❌ **无** | 未接入任何下游处理 |
| 实际运行的任务调度 | ❌ **无** | gesture_rt 未在任何线程/任务/中断中运行 |
| 是否仅提供集成示例 | ✅ 是 | 报告 §9 仅为示例代码，未接入固件 |

### 三层区分

| 层次 | 状态 | 说明 |
|------|------|------|
| 已实现的实时推理库 | ✅ PASS | gesture_rt.h/c 提供完整 API，PC 测试 127/127 通过 |
| 已连接的固件调用链 | ❌ **未连接** | main.c 不调用任何 gesture_rt 函数，IMU 数据不进入推理管道 |
| 已通过真机验证的实时识别 | ❌ **未验证** | 既未接线也未在硬件上运行 |

### 结论

**实时推理库已实现但完全未接入固件运行流程。** main.c 主循环仅执行 `mb_sample()` → `mb_proto_send_imu()` + `mb_emit()`，手势识别管道未参与。第三阶段报告声称"按规格不修改 main.c"，但这意味着实时推理在固件中不会运行。

---

## 3. 采样窗口正确性（R3-02）

### 审查结果

| 检查项 | 结果 | 说明 |
|--------|------|------|
| 73 点窗口时间顺序 | ✅ | memmove 滑动窗口，新样本在 window[72]，旧样本移向 window[0] |
| 环形缓冲区覆盖行为 | ⚠️ | 非环形缓冲区，是 memmove 线性缓冲区（P2-04 延后项） |
| 采样间隔异常处理 | ✅ | gap > 1.5×expected → sample_gaps++；gap > timeout → reset |
| 丢失样本处理 | ⚠️ | 无显式丢包检测，靠时间戳间隔间接检测，无补零/插值 |
| 时间戳回绕 | ✅ | uint32_t 无符号减法，正确处理 32 位回绕（间隔 < 49.7 天） |
| 窗口重置 | ✅ | memset window + count=0 + have_last_sample=0 |
| 连续窗口旧数据污染 | ✅ | memmove 正确滑动，reset 清零整个数组，无残留 |
| 推理调度重复消费 | ⚠️ P2 | poll 不消费窗口（不滑动），连续 poll 可能重复推理同一窗口 |

### 时间不连续数据组合风险

**P1-01 发现**：中等间隔异常（约 31ms < gap < 500ms）触发 `sample_gaps++` 但**不触发 reset**。窗口继续填充，可能包含时间不连续的样本。这些样本被特征提取视为连续窗口，可能产生误识别。

- 间隔 > 500ms（默认 timeout）：自动 reset，不组合不连续数据。✅
- 间隔 31ms~500ms：仅计数，不 reset，不连续数据进入窗口。**风险**
- 间隔 < 31ms：正常，不计数。✅

**建议**：对中等间隔异常也应考虑 reset 或标记窗口为"不连续"，避免将跨间隔的样本组合成有效动作。

### 推理重复消费

`mb_gesture_rt_poll()` 每次调用时，如果窗口已满且满足间隔条件，执行推理。但 poll 不滑动窗口（窗口仅在 push 时滑动）。在固件 push:poll = 1:1 调用模式下正确。但如果连续 poll 不 push（infer_period_ms=0），会重复推理同一窗口，产生重复动作。

---

## 4. 时间异常处理（R3-02 续）

| 场景 | 代码行为 | 评估 |
|------|----------|------|
| 正常间隔（~21ms） | 不计数，正常填充 | ✅ |
| 间隔 > 31ms（1.5×期望） | `sample_gaps++`，继续填充 | ⚠️ 可能不连续 |
| 间隔 > 500ms（timeout） | `window_resets++`，reset 窗口 | ✅ |
| 时间戳回绕（uint32_t 溢出） | 无符号减法正确 | ✅ |
| 时间戳倒退（非回绕） | `gap` 为巨大值，触发 reset | ✅ 间接正确 |
| 首次采样（have_last_sample=0） | 不检测间隔 | ✅ |
| reset 后首次采样 | have_last_sample=0，不检测间隔 | ✅ |

---

## 5. 并发安全（R3-03）

### 审查结果

| 检查项 | 结果 | 说明 |
|--------|------|------|
| 缓冲区读写竞争 | ⚠️ P2 | 无锁，push 写 window + poll 读 window 可竞争 |
| 推理读取期间覆盖 | ⚠️ P2 | memmove 与推理读取无互斥 |
| 统计数据并发更新 | ⚠️ P2 | diag 计数器非原子更新 |
| reset 与采样同时 | ⚠️ P2 | reset memset 与 push 写入无互斥 |

### 单线程设计依据

| 证据 | 说明 |
|------|------|
| main.c:391 `while (1)` | 主循环单线程 |
| main.c:393 `mb_sample()` | 采样在主线程 |
| main.c:402-406 `mb_proto_send_imu` + `mb_emit` | 发送在主线程 |
| gesture_rt 无锁/无 RTOS API | 设计为调用者线程安全 |

### 结论

**当前设计明确为单线程执行。** 代码依据：main.c 主循环是单线程 while(1)，所有 IMU 采样和发送均在同一线程。gesture_rt 模块无锁，设计为单线程调用。

如果未来在 IMU 中断中 push、主线程 poll，需要加互斥锁。当前不构成问题，标注 P2。

---

## 6. 模型输入一致性（R3-04）

### 代码级验证

| 项目 | 代码值 | 训练值 | 代码一致 | 硬件验证 |
|------|--------|--------|----------|----------|
| 加速度单位转换 | mg ÷ 1000 → g | g | ✅ | ✅ 代码验证 |
| 陀螺仪单位转换 | 0.1dps ÷ 10 → dps | dps | ✅ | ✅ 代码验证 |
| 轴顺序 | x/y/z 直通（无重映射） | x/y/z | ✅ | **UNVERIFIED** |
| 轴符号 | 无翻转 | 无翻转 | ✅ | **UNVERIFIED** |
| 采样频率 | 47.61905 Hz | 47.619 Hz | ✅ | **UNVERIFIED** |
| 加速度量程 | ±2g (2000 mg) | — | ✅ | **UNVERIFIED** 饱和 |
| 陀螺仪量程 | ±2000 dps | — | ✅ | **UNVERIFIED** 饱和 |
| 窗口长度 | 73 样本 | 73 样本 | ✅ | ✅ |
| 特征维度 | 65 | 65 | ✅ | ✅ |
| 类别数 | 5 | 5 | ✅ | ✅ |

### UNVERIFIED 项说明

以下项目代码与训练契约一致，但缺少真机硬件证据：

1. **轴顺序**：固件不做轴重映射，假设传感器物理安装方向与训练数据一致。需真机验证。
2. **轴符号**：固件不做符号翻转，假设传感器极性与训练数据一致。需真机验证。
3. **采样频率**：代码默认 47.61905 Hz，固件实测 47.62 Hz（main.c 注释），但无本阶段实测数据。
4. **量程饱和**：±2g 在挥臂动作下可能饱和（main.c:34 注释提及），需真机验证。

---

## 7. 异常输入测试（R3-05）

### 代码级复验

| 场景 | 代码路径 | 返回码 | 评估 |
|------|----------|--------|------|
| NaN 输入 | extract_features:36-41 `isfinite` 检查 | -5 | ✅ |
| +Infinity 输入 | 同上 | -5 | ✅ |
| -Infinity 输入 | 同上 | -5 | ✅ |
| NaN sample_hz | extract_features:34 `isfinite` 检查 | -3 | ✅ |
| +Infinity sample_hz | 同上 | -3 | ✅ |
| NULL ctx | 所有函数首行检查 | 0/-1 | ✅ |
| NULL result | poll/infer_window 检查 | 0/-1 | ✅ |
| NULL samples | extract_features:32 检查 | -1 | ✅ |
| 非法采样间隔（>31ms） | gesture_rt:49 `sample_gaps++` | 正常 | ✅ 检测 |
| 非法采样间隔（>500ms） | gesture_rt:52-55 reset | 正常 | ✅ 恢复 |
| reset 后立即输入 | gesture_rt:120 have_last_sample=0 | 正常 | ✅ 无误 gap |
| 窗口未满 poll | gesture_rt:76 `infer_ready` 检查 | 0 | ✅ 不推理 |
| 窗口满后连续 poll | gesture_rt:78-83 间隔检查 | 0/1 | ⚠️ P2 可能重复 |
| 采样中断后恢复 | timeout → reset → 重新填充 | 正常 | ✅ |
| 连续非法输入 | push_raw int16 不产生 NaN | 正常 | ✅ |

### 关键确认

- **push_raw 路径不可能产生 NaN**：int16 → float 转换始终有限。NaN 检查是 push（float 版本）的安全网。
- **异常输入不会产生未经验证的有效动作**：extract_features 拒绝非有限输入（-5），infer_window 返回 -2，poll 计入 invalid_inputs 并返回 0（不产生结果）。✅

---

## 8. 资源分析（R3-06）

### 代码大小

| 模块 | text (B) | data (B) | bss (B) | 说明 |
|------|----------|----------|---------|------|
| gesture_model.o | 9,380 | 64 | 0 | RF 模型常量 |
| gesture_features.o | 3,276 | 0 | 0 | 特征提取 |
| gesture_infer.o | 1,412 | 0 | 0 | 推理接口 |
| gesture_rt.o | 1,268 | 0 | 0 | 实时管道 |
| **合计** | **15,336** | **64** | **0** | 15.0 KB |

### 运行时内存

| 结构体 | 大小 | 说明 |
|--------|------|------|
| mb_gesture_rt_config_t | 12 B | 配置 |
| mb_gesture_rt_diag_t | ~76 B | 诊断 |
| mb_gesture_rt_ctx_t | ~2,152 B | 完整上下文 |
| 特征向量（栈） | 260 B | 65 × float |
| 概率向量（栈） | 20 B | 5 × float |
| 特征提取局部变量（栈） | ~800 B | double[6] 数组 |
| **运行时 RAM** | **~2,960 B** | ctx + 栈 |

### 嵌入式兼容性

| 检查项 | 结果 | 说明 |
|--------|------|------|
| 动态内存分配 | ✅ 无 | grep 确认无 malloc/calloc/realloc/free |
| 数学函数 | ⚠️ | sqrt (double)、isfinite。Cortex-M33 无双精度 FPU → 软件模拟 |
| C99 兼容性 | ✅ | stdint.h, stddef.h, math.h, string.h, time.h |
| SF32LB52 SDK 编译 | ❌ **UNVERIFIED** | SDK 不可用，未实际编译 |
| `<time.h>` `clock()` | ⚠️ **P1** | gesture_rt.c 是固件中唯一使用 time.h/clock() 的文件 |

### P1-02：`clock()` 固件兼容性

`gesture_rt.c:2` 包含 `<time.h>`，`gesture_rt.c:7` 调用 `clock()`。固件其他文件均使用 RT-Thread API（`rt_tick_get()`），不使用标准 C `clock()`。

风险：
- RT-Thread 的 C 库（如 newlib/musl）可能不提供 `clock()` 或 `CLOCKS_PER_SEC`
- 嵌入式系统 `clock()` 可能返回 -1（未实现）
- 推理耗时测量在固件上可能无效

影响范围：仅诊断功能（推理耗时），不影响推理正确性。但可能导致编译失败。

---

## 9. PC 测试结果

### 重新运行结果（独立验收）

| 测试套件 | 测试数 | 通过 | 失败 | 命令 |
|----------|--------|------|------|------|
| 原始 PC 测试 | 86 | 86 | 0 | `build_and_run.sh` |
| 实时管道 PC 测试 | 127 | 127 | 0 | `build_and_run_rt.sh` |
| **合计** | **213** | **213** | **0** | |

### 测试覆盖评估

| 测试函数 | 断言数 | 覆盖范围 |
|----------|--------|----------|
| test_abnormal_nan_inf_input | 7 | NaN/±Inf 各轴、首样本、sample_hz |
| test_abnormal_nan_streaming | 1 | 流式 NaN 在推理时被拒 |
| test_reset_clears_window | 9 | reset 清零、sample_hz 保留、新 push |
| test_rt_basic_streaming | 5 | 5 类流式识别 |
| test_rt_window_fill_progress | 77 | 窗口逐步填充 + 满窗触发 |
| test_rt_sample_gap_detection | 8 | 间隔检测 + 超时 reset |
| test_rt_infer_period | 3 | 可配置推理频率 |
| test_rt_diagnostics | 12 | 全诊断字段 |
| test_rt_reset | 7 | reset 清状态 + 不产生 gap |
| test_rt_continuous_stream | 3 | 连续流 123 样本 51 次推理 |
| test_rt_null_safety | 8 | NULL 指针安全 |
| test_rt_all_classes | 5 | 5 类均通过流式识别 |

### 未覆盖项

- 时间戳倒退（非回绕）场景
- 中等间隔异常（31ms~500ms）不 reset 的行为
- 连续 poll 不 push 的重复推理行为
- 多线程并发场景
- 固件 RT-Thread 环境编译
- 真机 IMU 数据验证

---

## 10. 固件构建状态

| 检查项 | 结果 |
|--------|------|
| `$SIFLI_SDK` | 空（未设置） |
| `scons` | 未找到 |
| `arm-none-eabi-gcc` | 未找到 |
| 代码级构建验证 | ✅ Glob('*.c') 自动包含，符号无冲突 |
| 实际固件编译 | ❌ **BLOCKED** |

**结论**：固件构建 **BLOCKED**（SDK 不可用）。代码级验证通过，但无法确认 `<time.h>` `clock()` 在 RT-Thread 环境中的可用性。

---

## 11. 真机验证状态

| 检查项 | 状态 |
|--------|------|
| 固件调用链连接 | ❌ 未连接 |
| 真机 IMU 数据采集 | ❌ 未执行 |
| 轴顺序/符号验证 | ❌ UNVERIFIED |
| 量程饱和测试 | ❌ UNVERIFIED |
| 采样频率实测 | ❌ UNVERIFIED |
| 推理性能测量 | ❌ UNVERIFIED |
| 手势识别准确率 | ❌ UNVERIFIED |

**结论**：真机验证 **BLOCKED**。实时推理模块未接入固件，无法进行真机验证。

---

## 12. P0/P1/P2 问题清单

### P0（阻断）

无。

### P1（重要，建议修复后再接入固件）

| 编号 | 描述 | 影响 | 位置 |
|------|------|------|------|
| P1-01 | 中等间隔异常（~31ms < gap < 500ms）不触发 reset，窗口包含时间不连续样本 | 可能将跨间隔数据组合成有效动作，产生误识别 | gesture_rt.c:49-51 |
| P1-02 | gesture_rt.c 依赖 `<time.h>` `clock()`，RT-Thread 固件环境可用性 UNVERIFIED | 可能编译失败或推理耗时测量无效 | gesture_rt.c:2,7 |
| P1-03 | 固件调用链未连接 — main.c 不调用 gesture_rt 任何函数 | 实时推理在固件中不会运行 | main.c（未修改） |

### P2（次要，延后处理）

| 编号 | 描述 | 影响 | 位置 |
|------|------|------|------|
| P2-01 | poll 不标记窗口已消费，连续 poll 可能重复推理同一窗口 | 重复动作输出 | gesture_rt.c:69-114 |
| P2-02 | 不检查时间戳单调性（非回绕的倒退） | 间接被 gap 检测捕获，但语义不明确 | gesture_rt.c:46 |
| P2-03 | 无并发保护，多线程使用需加锁 | 当前单线程安全，未来扩展受限 | 全模块 |
| P2-04 | memmove O(n) 每样本，可改环形缓冲区 | 性能影响可忽略（~96 KB/s） | gesture_infer.c:52 |
| P2-05 | double sqrt 在 Cortex-M33 软件模拟 | 性能降低，正确性不影响 | gesture_features.c:88,94,104,105 |
| P2-06 | 测试窗口全部来自训练集，无泛化验证 | PC 测试不证明泛化能力 | test_gesture_data.h |
| P2-07 | `mb_gesture_label()` 的 labels 数组可能放 RAM 而非 ROM | 静态 RAM 占用 | gesture_model.c |

---

## 13. Git 与产物保护（R3-07）

| 检查项 | 结果 | 说明 |
|--------|------|------|
| 当前分支 | ✅ | feat/watch-ml-gesture4 |
| HEAD | ✅ | 3a385d0（未提交） |
| main.c 修改 | ✅ 未修改 | git status 不含 main.c |
| 临时构建产物 | ✅ 已清理 | .o/.exe 已删除，.gitignore 覆盖 |
| .gitignore 过度忽略 | ✅ 不过度 | git ls-files 确认无需要入库的 .o/.exe |
| .gitignore 变更范围 | ✅ 仅 +6 行 | *.o *.obj *.exe *.a *.so *.dll |
| 第二阶段报告覆盖 | ✅ 未覆盖 | 全部 untracked，无修改 |
| 第二阶段测试覆盖 | ✅ 未覆盖 | test_gesture_pc.c 仅追加，未覆盖 |
| 不属于本阶段的变更 | ✅ 无 | 仅 .gitignore 修改 + 新增文件 |

### .gitignore 变更

```diff
+*.o
+*.obj
+*.exe
+*.a
+*.so
+*.dll
```

全局通配符，但 `git ls-files '*.o' '*.exe'` 确认仓库中无需要入库的此类文件。不过度忽略。

---

## 14. 最终验收结论

### 分项结论

| 验收项 | 结论 | 说明 |
|--------|------|------|
| 实时推理库功能 | **PASS** | 213/213 PC 测试通过，API 完整 |
| C2 修复（NaN/reset） | **PASS** | 17 项新测试验证 |
| C1 清理（.gitignore） | **PASS** | 构建产物已清理，规则正确 |
| 固件调用链 | **BLOCKED** | main.c 未接线，实时推理不运行 |
| 固件构建 | **BLOCKED** | SDK 不可用，clock() 兼容性未验证 |
| 真机验证 | **BLOCKED** | 无硬件证据，多项 UNVERIFIED |

### 整体结论

**PASS_WITH_LIMITATIONS**

### 依据

1. ✅ 实时推理库 PC 功能全验证通过（213/213）
2. ✅ C2 两个修复正确且有永久测试
3. ✅ Git/产物保护合规
4. ⚠️ **固件调用链未连接**（P1-03）：gesture_rt 模块已实现但 main.c 不调用，实时推理在固件中不会运行
5. ⚠️ **固件构建 BLOCKED**：SDK 不可用，`clock()` 兼容性未验证（P1-02）
6. ⚠️ **真机验证 BLOCKED**：轴顺序/符号/量程/性能均 UNVERIFIED
7. ⚠️ **中等间隔异常风险**（P1-01）：31ms~500ms 间隔不 reset，可能误识别

### 后续必要步骤

1. 修复 P1-01：中等间隔异常处理策略（reset 或标记不连续）
2. 修复 P1-02：将 `clock()` 替换为 RT-Thread `rt_tick_get()` 或提供可移植计时接口
3. 修复 P1-03：在 main.c 主循环中接入 `mb_gesture_rt_push_raw()` + `mb_gesture_rt_poll()`
4. 在 SF32LB52 SDK 环境中实际编译验证
5. 真机验证轴顺序、符号、量程、采样频率、推理性能
6. 采集独立测试集验证泛化能力
