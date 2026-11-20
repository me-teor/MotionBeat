# SF32LB52 四方向手势识别模型移植独立验收报告

> **验收日期**: 2026-11-19
> **分支**: `feat/watch-ml-gesture4`
> **HEAD**: `3a385d0`
> **验收范围**: 第二阶段交付物只读审查
> **验收结论**: **PASS_WITH_LIMITATIONS**

---

## 1. 模型移植完整性

### 1.1 文件逐字节对比

将 ZIP 原始 C 文件与移植后固件 C 文件逐字节 diff：

| 文件 | 结果 |
|------|------|
| `gesture_model.h` | IDENTICAL (exit=0) |
| `gesture_model.c` | IDENTICAL (exit=0) |
| `gesture_features.h` | IDENTICAL (exit=0) |
| `gesture_features.c` | IDENTICAL (exit=0) |

**结论**: 4 个模型文件逐字节一致，移植未修改任何原始模型代码。`gesture_infer.h/c` 为新增的统一推理接口，不属于原始模型包。

### 1.2 新增接口审查

`gesture_infer.h/c` 提供：
- 一次性推理 `mb_gesture_infer_window()`
- 流式推理 `mb_gesture_infer_init/push/push_raw/ready/run/reset/count()`
- 单位转换 `mb_gesture_mg_to_g()`, `mb_gesture_deci_dps_to_dps()`

接口设计合理，是对底层模型 API 的封装，未修改模型行为。

---

## 2. 原始模型与 C 模型一致性

### 2.1 验证方法

使用模型包中的 Python 参考实现（`train_gesture.py` 的 `window_features()` + `gesture_rf.joblib` sklearn 模型）作为独立参考，与移植后的 C99 实现逐项比较。

验证脚本：`firmware/sf32lb52/tests/pc_gesture/independent_verify.py`

- 编译移植后 C 代码为共享库
- 对全部 95 个训练窗口分别运行 Python 参考和 C 移植
- 逐项比较 65 维特征、5 类概率、最终预测类别

### 2.2 验证结果

| 指标 | 值 |
|------|-----|
| 检查窗口数 | 95 |
| 预测不一致数 | **0** |
| 最大特征绝对误差 | **0.0** (精确匹配) |
| 最大特征相对误差 | **0.0** (精确匹配) |
| 最大概率绝对误差 | **1.018e-7** (float32 精度极限) |

各类别概率最大绝对误差：

| 类别 | 最大绝对误差 |
|------|------------|
| NONE | 1.19e-8 |
| UP | 8.74e-8 |
| DOWN | 8.63e-8 |
| LEFT | 1.02e-7 |
| RIGHT | 9.20e-8 |

**结论**: 移植后 C 实现与 Python 原始参考实现在 95 个窗口上完全一致。特征精确匹配（0.0 误差），概率差异在 float32 精度范围内（< 1.1e-7）。

### 2.3 模型包自带验证交叉确认

模型包 `evaluation/c_parity_results.json` 记录了独立的 C/Python 一致性验证：
- 95 窗口，0 预测不一致，最大特征误差 0.0，最大概率误差 1.02e-7
- 与本次独立验证结果完全吻合

---

## 3. 65 维特征误差统计

| 统计项 | 值 |
|--------|-----|
| 最大绝对误差 | 0.0 |
| 最大相对误差 | 0.0 |
| 不一致特征索引（>1e-6） | 无 |
| 不一致窗口数 | 0 |

特征提取实现与 Python 训练管线 `window_features()` 逐维度精确匹配。这是因为 C 代码使用 `double` 精度中间计算，与 Python 的 float64 一致。

---

## 4. 五分类一致性

| 窗口 | 期望类别 | C 预测 | Python 预测 | 一致 |
|------|----------|--------|-------------|------|
| NONE (static A, window 0) | 0 | 0 | 0 | ✅ |
| UP (cue 1) | 1 | 1 | 1 | ✅ |
| DOWN (cue 1) | 2 | 2 | 2 | ✅ |
| LEFT (cue 1) | 3 | 3 | 3 | ✅ |
| RIGHT (cue 1) | 4 | 4 | 4 | ✅ |

全部 95 个训练窗口的 C 预测与 Python 预测完全一致（0 不一致）。

---

## 5. 测试数据独立性

### 5.1 数据来源

`gen_test_data.py` 从模型包的原始 IMU 日志 `imu_20261017_201243(1).log` 提取窗口，使用 `training_windows.csv` 标注的窗口边界。

选出的 5 个测试窗口：
- NONE: segment A, window 0, start_ms=114, end_ms=1626 — **训练窗口 #81**
- UP: cue 1, start_ms=30021, end_ms=31533 — **训练窗口 #1**
- DOWN: cue 1, start_ms=31535, end_ms=33047 — **训练窗口 #2**
- LEFT: cue 1, start_ms=90582, end_ms=92094 — **训练窗口 #41**
- RIGHT: cue 1, start_ms=92096, end_ms=93608 — **训练窗口 #42**

### 5.2 数据泄漏分析

**所有 5 个测试窗口均来自训练集。** 模型在这些窗口上训练过，正确分类是预期行为，不构成泛化能力证明。

### 5.3 三种测试类型区分

| 测试类型 | 描述 | 状态 |
|----------|------|------|
| 模型移植一致性测试 | C vs Python 特征/预测逐项比较（95 窗口） | ✅ 完成，0 误差 |
| 模型分类功能测试 | 5 类窗口正确分类 | ✅ 完成，5/5 正确 |
| 模型真实泛化能力测试 | 在未见数据上评估准确率 | ❌ 未执行 |

模型包包含 5 折交叉验证结果（准确率 95-100%），但本次验收未独立复现。

### 5.4 覆盖和边界

- 五种类别覆盖：✅ 全部覆盖
- 重复窗口：✅ 无重复（每类第一个窗口）
- API 边界测试：✅ NULL/过少/过多/零频率/未就绪
- 模型边界测试：❌ 未测试极小动作、过渡状态、高噪声输入

---

## 6. C99 代码质量

### 10 项检查结果

| # | 检查项 | 结果 | 说明 |
|---|--------|------|------|
| 1 | C99 符合性 | ✅ PASS | 仅用 stdint.h/stddef.h/math.h/string.h，无 C11 特性 |
| 2 | 动态内存分配 | ✅ PASS | 无 malloc/calloc/realloc/free，全静态/栈分配 |
| 3 | 数组越界 | ✅ PASS | node_index/feature 均有上界检查，samples[i+1] 在 sample_count 范围内 |
| 4 | 未初始化变量 | ✅ PASS | 所有变量在使用前赋值 |
| 5 | NaN/Infinity 处理 | ⚠️ P2 | sample_hz NaN 已检查；输入样本 NaN 未检查，会传播到特征向量 |
| 6 | 输入窗口长度 | ✅ PASS | 17-128 范围检查，窗口未满时拒绝推理 |
| 7 | 整数溢出/浮点异常 | ✅ PASS | uint16_t steps 上限 16，int16_t 转换安全，无溢出风险 |
| 8 | 隐式类型转换 | ⚠️ P2 | (uint16_t)node->left 依赖模型数据非负，未显式检查 |
| 9 | 线程安全 | ✅ PASS | 无共享可变状态，const 模型数据，caller 提供 ctx 和输出缓冲 |
| 10 | 流式 reset 彻底性 | ⚠️ P2 | reset 仅置 count=0，未清零 window 数组（功能正确，数据残留） |

### API 返回值

| 函数 | 成功 | 错误码 | 调用方可识别 |
|------|------|--------|------------|
| `mb_gesture_extract_features` | 0 | -1/-2/-3/-4 | ✅ |
| `mb_gesture_predict_proba` | 0 | -1/-2/-3 | ✅ |
| `mb_gesture_predict` | 0-4 | -1 | ✅ |
| `mb_gesture_infer_window` | 0 | -1/-2/-3 | ✅ |
| `mb_gesture_infer_run` | 0 | -1/-2 | ✅ |

---

## 7. SCons 集成情况

### 7.1 代码审查

| 检查项 | 结果 | 说明 |
|--------|------|------|
| 模型源文件编入固件 | ✅ | `src/SConscript` Glob('*.c') 包含 3 个 .c 文件 |
| 重复编译 | ✅ 无 | 仅 src/SConscript glob 该目录 |
| PC 测试误编入固件 | ✅ 无 | tests/pc_gesture/ 无 SConscript，不被固件构建引用 |
| 测试 main 冲突 | ✅ 无 | test_gesture_pc.c 的 main() 不在固件编译范围 |
| 平台依赖 | ⚠️ | math.h sqrt() 需 libm，SDK 链接配置未验证 |

### 7.2 实际构建验证

**BLOCKED**: SiFli-SDK v2.5.0 未安装（`$SIFLI_SDK` 为空），scons 和 arm-none-eabi-gcc 均不可用。无法执行实际固件构建命令。

PC 端 gcc 编译通过（C99 -Wall -Wextra 零警告），但不能替代目标硬件构建验证。

---

## 8. Flash/RAM/栈空间统计

### 8.1 精确测量值（PC, x86_64, gcc -O2）

使用 `size` 工具获取目标文件段大小：

| 模块 | text (B) | data (B) | bss (B) |
|------|----------|----------|---------|
| gesture_model.o | 9,380 | 64 | 0 |
| gesture_features.o | 3,276 | 0 | 0 |
| gesture_infer.o | 1,412 | 0 | 0 |
| **合计** | **14,068** | **64** | **0** |

- text 段包含代码 + const 数据（模型常量 8,488 B）
- data 段为 `mb_gesture_label()` 中的 `static const char *labels[]`（64 B，x86_64 指针 8B × 5 + 对齐）

### 8.2 静态估算值（ARM Cortex-M33）

| 资源 | PC 测量 | ARM 估算 | 说明 |
|------|---------|----------|------|
| 模型常量 (ROM) | 8,488 B | 8,488 B | 与架构无关 |
| 代码 (ROM) | 5,580 B | ~4-6 KB | ARM Thumb-2 更紧凑 |
| labels 数据 (RAM) | 64 B | ~20 B | 32 位指针 |
| **总 ROM 增量** | **14.1 KB** | **~13-15 KB** | 代码 + 常量 |
| **静态 RAM** | **64 B** | **~20 B** | labels 数组 |

### 8.3 运行时 RAM

| 资源 | 大小 | 分配方式 |
|------|------|----------|
| `infer_ctx_t` | 2,052 B (2.0 KB) | caller 分配（栈或静态） |
| 特征向量 `features[65]` | 260 B | 栈 |
| 概率向量 `probabilities[5]` | 20 B | 栈 |
| 特征提取局部变量 | ~470 B | 栈（double baseline/sum_sq/min/max_delta） |
| **总运行时 RAM** | **~2.8 KB** | 上下文 + 栈深度 |

### 8.4 单次推理时间

| 平台 | 估算 | 说明 |
|------|------|------|
| PC (x86_64, 3 GHz, 硬件 double FPU) | < 0.1 ms | 实测未计时 |
| ARM Cortex-M33 (48 MHz, 软件 double) | ~5-10 ms | double sqrt 软件模拟主导 |

### 8.5 SF32LB52 真机测量值

**未测量**。需要实际硬件和 SDK 构建后才能获取。

---

## 9. PC 与目标硬件性能区别

| 维度 | PC (x86_64) | SF32LB52 (Cortex-M33) |
|------|-------------|----------------------|
| 时钟频率 | ~3 GHz | 48 MHz |
| 浮点单元 | 硬件 double | 硬件 float, 软件 double |
| 指令集 | 64 位 | 32 位 Thumb-2 |
| sqrt(double) | ~1 cycle | ~500 cycles (软件模拟) |
| 推理耗时 | < 0.1 ms | ~5-10 ms |
| 内存模型 | 虚拟地址 | 平坦地址, 无 MMU |

**关键影响**: `gesture_features.c` 使用 `double` 精度中间计算。Cortex-M33 仅有单精度 FPU，`double` 运算软件模拟，比 `float` 慢约 10-20 倍。不影响正确性（与 Python float64 精确匹配），但推理耗时从 < 0.1 ms 增至 ~5-10 ms。推理频率 ~0.67 Hz（每 73 样本一次），性能可接受。

---

## 10. Git 文件审计

### 10.1 工作区状态

- 分支: `feat/watch-ml-gesture4`
- HEAD: `3a385d0`（从 main 创建分支时的 commit）
- 所有文件均为 untracked（??），未修改任何已跟踪文件

### 10.2 文件分类

**应提交（12 个）**:

| 文件 | 类别 |
|------|------|
| `docs/reports/watch_ml_gesture4_integration_audit.md` | 审计报告（第一阶段） |
| `docs/reports/watch_ml_gesture4_model_port_report.md` | 移植报告（第二阶段） |
| `firmware/sf32lb52/src/gesture_model.h` | 模型接口 |
| `firmware/sf32lb52/src/gesture_model.c` | 模型实现 |
| `firmware/sf32lb52/src/gesture_features.h` | 特征提取接口 |
| `firmware/sf32lb52/src/gesture_features.c` | 特征提取实现 |
| `firmware/sf32lb52/src/gesture_infer.h` | 推理接口（新增） |
| `firmware/sf32lb52/src/gesture_infer.c` | 推理实现（新增） |
| `firmware/sf32lb52/tests/pc_gesture/test_gesture_pc.c` | PC 测试程序 |
| `firmware/sf32lb52/tests/pc_gesture/gen_test_data.py` | 测试数据生成脚本 |
| `firmware/sf32lb52/tests/pc_gesture/build_and_run.sh` | 构建运行脚本 |
| `firmware/sf32lb52/tests/pc_gesture/independent_verify.py` | 独立验证脚本 |

**可提交（2 个，生成文件）**:

| 文件 | 说明 |
|------|------|
| `firmware/sf32lb52/tests/pc_gesture/test_gesture_data.h` | 自动生成，含硬编码临时路径，提交后可脱离 ZIP 运行测试 |
| `firmware/sf32lb52/tests/pc_gesture/independent_verification.json` | 验证结果 JSON |

**不应提交（5 个，构建产物）**:

| 文件 | 大小 | 问题 |
|------|------|------|
| `firmware/sf32lb52/tests/pc_gesture/gesture_model.o` | 10,474 B | .o 构建产物 |
| `firmware/sf32lb52/tests/pc_gesture/gesture_features.o` | 4,172 B | .o 构建产物 |
| `firmware/sf32lb52/tests/pc_gesture/gesture_infer.o` | 2,943 B | .o 构建产物 |
| `firmware/sf32lb52/tests/pc_gesture/test_gesture_pc.o` | 26,479 B | .o 构建产物 |
| `firmware/sf32lb52/tests/pc_gesture/test_gesture_pc.exe` | 116,532 B | 可执行文件 |

### 10.3 .gitignore 覆盖检查

当前 `.gitignore` **未覆盖** `*.o` 和 `*.exe` 模式。如执行 `git add -A`，5 个构建产物将被误提交。

---

## 11. P0/P1/P2 问题清单

### P0（阻断进入第三阶段）

无。

### P1（应在提交前修复）

| ID | 问题 | 修复建议 |
|----|------|----------|
| P1-01 | 5 个构建产物（.o/.exe）在工作区，.gitignore 未覆盖 | 提交前删除，或在 .gitignore 添加 `*.o` / `*.exe` 规则 |
| P1-02 | SCons 实际构建验证 BLOCKED（SDK 未安装） | 在有 SDK 的环境中执行 `scons` 构建验证 |

### P2（建议跟踪）

| ID | 问题 | 修复建议 |
|----|------|----------|
| P2-01 | 测试窗口全部来自训练集，无泛化能力验证 | 收集 held-out 数据或在第三阶段真机测试中验证 |
| P2-02 | 特征提取未检查输入 NaN/Infinity | 添加输入有效性检查或文档约定调用方负责 |
| P2-03 | `mb_gesture_infer_reset()` 未清零 window 数组 | 功能正确，可添加 `memset(ctx->window, 0, ...)` 彻底清除 |
| P2-04 | 流式窗口 memmove O(n) 每样本 | 可改为环形缓冲区优化，当前性能可接受 |
| P2-05 | `gen_test_data.py` 含硬编码临时路径 | 提取为命令行参数或环境变量 |
| P2-06 | double 精度 sqrt 在 Cortex-M33 软件模拟 | 不建议改 float（破坏模型一致性），性能可接受 |
| P2-07 | `mb_gesture_label()` 的 `static const char *labels[]` 可能放入 RAM 而非 ROM | 检查链接脚本，确认 const 数据放入 flash |

---

## 12. 是否允许进入第三阶段

### 结论：**PASS_WITH_LIMITATIONS**

### 允许理由

1. ✅ 移植后 C 实现与 Python 原始参考实现在 95 个训练窗口上完全一致（特征误差 0.0，预测 0 不一致）
2. ✅ 4 个模型文件与 ZIP 原始文件逐字节一致，未修改模型代码
3. ✅ C99 代码质量通过 10 项检查，无 P0/P1 代码问题
4. ✅ 69 项 PC 测试全部通过
5. ✅ SCons 集成代码审查通过（实际构建待 SDK 环境验证）
6. ✅ 资源占用在合理范围（ROM +~15 KB，RAM +~2.8 KB）

### 限制条件

1. ⚠️ **SCons 构建未实际验证**：SDK 不在当前环境，需在有 SiFli-SDK v2.5.0 的环境中执行 `scons` 确认编译链接通过
2. ⚠️ **无泛化能力验证**：测试窗口来自训练集，模型在未见数据上的表现未独立验证（模型包 5 折 CV 准确率 95-100% 可参考）
3. ⚠️ **构建产物需清理**：5 个 .o/.exe 文件不应提交
4. ⚠️ **真机性能未测量**：推理耗时 ~5-10 ms 为估算值，需实际硬件确认

### 进入第三阶段前提

- P1-01：清理构建产物或更新 .gitignore
- P1-02：在有 SDK 的环境中验证 SCons 构建（可并行进行，不阻断第三阶段启动）
