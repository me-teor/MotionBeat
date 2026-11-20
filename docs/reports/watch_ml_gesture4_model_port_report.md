# SF32LB52 四方向手势识别模型移植报告

> **阶段**: 第二阶段 — 模型 C 代码移植与 PC 端验证
> **日期**: 2026-11-19
> **分支**: `feat/watch-ml-gesture4`
> **模型版本**: MotionBeat_Gesture4_Model_v1
> **状态**: ✅ PC 端验证通过，待固件集成

---

## 1. 完成事项

| 步骤 | 内容 | 状态 |
|------|------|------|
| 2.1 | 检查模型 C 代码平台依赖 | ✅ 无平台依赖 |
| 2.2 | 迁移 gesture_model/gesture_features 到固件 | ✅ 4 文件已迁移 |
| 2.3 | 设计统一推理接口 gesture_infer.h/c | ✅ 已实现 |
| 2.4 | 建立 PC 端独立测试程序 | ✅ 69 项测试 |
| 2.5 | 特征一致性和分类一致性测试 | ✅ 5/5 类正确 |
| 2.6 | 五分类 + 异常输入测试 | ✅ 全部通过 |
| 2.7 | 资源统计和固件构建检查 | ✅ SCons 自动集成 |
| 2.8 | 输出移植报告 | ✅ 本文档 |

---

## 2. 新增文件

### 2.1 固件源码（`firmware/sf32lb52/src/`）

| 文件 | 行数 | 大小 | 来源 |
|------|------|------|------|
| `gesture_model.h` | 28 | 944 B | 模型包原样迁移 |
| `gesture_model.c` | 316 | 20,782 B | 模型包原样迁移 |
| `gesture_features.h` | 41 | 956 B | 模型包原样迁移 |
| `gesture_features.c` | 112 | 4,152 B | 模型包原样迁移 |
| `gesture_infer.h` | 65 | 1,700 B | **新增** — 统一推理接口 |
| `gesture_infer.c` | 111 | 2,800 B | **新增** — 统一推理实现 |

### 2.2 PC 测试程序（`firmware/sf32lb52/tests/pc_gesture/`）

| 文件 | 用途 |
|------|------|
| `gen_test_data.py` | 从模型包原始 IMU 日志提取测试窗口，生成 C 头文件 |
| `test_gesture_data.h` | 自动生成的嵌入式测试数据（5 类 × 73 样本） |
| `test_gesture_pc.c` | PC 端 C99 独立测试程序（69 项测试） |
| `build_and_run.sh` | 构建和运行脚本 |

---

## 3. 模型架构

| 属性 | 值 |
|------|-----|
| 算法 | RandomForestClassifier |
| 树数量 | 20 |
| 节点总数 | 264 |
| 最大深度 | 4 |
| 类别数 | 5 (NONE=0, UP=1, DOWN=2, LEFT=3, RIGHT=4) |
| 特征维度 | 65 |
| 窗口大小 | 73 样本 |
| 采样率 | 47.61905 Hz (21 ms 周期) |
| 输入单位 | 加速度 g, 陀螺仪 dps |
| 代码标准 | C99, 纯静态内存, 无动态分配 |
| 平台依赖 | 仅 `stdint.h`, `stddef.h`, `math.h` (sqrt) |

---

## 4. 统一推理接口 (gesture_infer)

### 4.1 数据结构

```c
// 推理结果
typedef struct {
    int   class_id;        // 0=NONE, 1=UP, 2=DOWN, 3=LEFT, 4=RIGHT
    float confidence;      // 预测类别的概率
    float probabilities[5]; // 全类别概率分布
} mb_gesture_result_t;

// 流式推理上下文（含滑动窗口缓冲）
typedef struct {
    mb_gesture_imu_sample_t window[73]; // 73 样本环形缓冲
    uint8_t count;                       // 当前样本数
    float   sample_hz;                   // 采样率
} mb_gesture_infer_ctx_t;  // 总计 2,052 字节
```

### 4.2 API

| 函数 | 用途 |
|------|------|
| `mb_gesture_infer_window()` | 一次性推理：传入完整 73 样本窗口 |
| `mb_gesture_infer_init()` | 初始化流式推理上下文 |
| `mb_gesture_infer_push()` | 推入一个样本（模型单位 g/dps） |
| `mb_gesture_infer_push_raw()` | 推入一个样本（固件单位 mg/0.1dps，自动转换单位） |
| `mb_gesture_infer_ready()` | 检查窗口是否已满 |
| `mb_gesture_infer_run()` | 对累积窗口执行推理 |
| `mb_gesture_infer_reset()` | 重置窗口 |
| `mb_gesture_infer_count()` | 获取当前样本数 |
| `mb_gesture_mg_to_g()` | 单位转换：mg → g (÷1000) |
| `mb_gesture_deci_dps_to_dps()` | 单位转换：0.1dps → dps (÷10) |

### 4.3 使用示例（流式）

```c
mb_gesture_infer_ctx_t ctx;
mb_gesture_infer_init(&ctx, 47.61905f);

// 在主循环中每次采样后调用
mb_gesture_infer_push_raw(&ctx, timestamp_ms,
                           ax_mg, ay_mg, az_mg,
                           gx_deci_dps, gy_deci_dps, gz_deci_dps);

// 窗口满后执行推理
if (mb_gesture_infer_ready(&ctx)) {
    mb_gesture_result_t result;
    if (mb_gesture_infer_run(&ctx, &result) == 0) {
        // result.class_id: 0=NONE, 1=UP, 2=DOWN, 3=LEFT, 4=RIGHT
        // result.confidence: 预测置信度
    }
}
```

---

## 5. 测试结果

### 5.1 PC 端测试（69 项全部通过）

```
=== Summary ===
  PASS: 69
  FAIL: 0
  SKIP: 0
  Total: 69
  Result: ALL PASS
```

| 测试组 | 测试数 | 结果 |
|--------|--------|------|
| 模型常量验证 | 4 | ✅ |
| 标签查找 | 7 | ✅ |
| 特征提取（5 类） | 5 | ✅ 无 NaN |
| 分类一致性（5 类） | 5 | ✅ 全部正确 |
| 概率和 ≈ 1.0 | 5 | ✅ |
| 五类别覆盖 | 5 | ✅ |
| 一次性推理接口 | 5 | ✅ |
| 流式推理接口 | 5 | ✅ |
| 流式溢出处理 | 4 | ✅ |
| 原始单位推入 | 2 | ✅ |
| 单位转换 | 5 | ✅ |
| 异常: NULL 指针 | 6 | ✅ 正确返回错误 |
| 异常: 样本数不足 | 2 | ✅ 16 拒绝, 17 接受 |
| 异常: 样本数过多 | 2 | ✅ 129 拒绝, 128 接受 |
| 异常: 零/负采样率 | 2 | ✅ |
| 异常: 推理未就绪 | 2 | ✅ |
| 资源统计 | 1 | ✅ |

### 5.2 模型包自带 C/Python 一致性验证

模型包 `tests/test_c_parity.py` 已验证 95 个窗口：
- 预测不一致: 0
- 最大特征绝对误差: 0.0
- 最大概率绝对误差: 1.02e-7
- 状态: PASS

### 5.3 分类正确性（5 类）

| 输入窗口 | 期望类别 | 预测类别 | 结果 |
|----------|----------|----------|------|
| 静止数据 | NONE (0) | 0 | ✅ |
| 向上挥动 | UP (1) | 1 | ✅ |
| 向下挥动 | DOWN (2) | 2 | ✅ |
| 向左挥动 | LEFT (3) | 3 | ✅ |
| 向右挥动 | RIGHT (4) | 4 | ✅ |

---

## 6. 资源统计

### 6.1 内存占用

| 资源 | 大小 | 说明 |
|------|------|------|
| 模型常量 (ROM) | 8,488 B (8.3 KB) | 264 节点 × 32 B + 20 树根 × 2 B |
| 推理上下文 (RAM) | 2,052 B (2.0 KB) | 73 样本 × 28 B + 1 B count + 4 B hz |
| 特征向量 (栈) | 260 B | 65 × 4 B |
| 概率向量 (栈) | 20 B | 5 × 4 B |
| **ROM 增量** | **~10.5 KB** | 模型常量 + 代码 |
| **RAM 增量** | **~2.3 KB** | 上下文 + 特征 + 概率 |

### 6.2 固件二进制影响

| 指标 | 移植前 | 移植后 | 增量 |
|------|--------|--------|------|
| 二进制大小 | 486,516 B (475 KB) | ~497 KB | +2.2% |

### 6.3 运行时性能估算

| 操作 | 频率 | 估算耗时 (Cortex-M33 @ 48 MHz) |
|------|------|------|
| 特征提取 | 每窗口一次 (~1.5 s) | ~5-10 ms (含 double sqrt) |
| RF 推理 | 每窗口一次 | ~1-2 ms (20 树 × 最多 4 层) |
| 总推理 | ~0.67 Hz | ~6-12 ms |

> **注**: `gesture_features.c` 使用 `double` 精度中间计算。Cortex-M33 仅有单精度 FPU，`double` 运算将软件模拟。不影响正确性，仅影响性能。推理每 1.5 秒执行一次，性能开销可接受。

---

## 7. 固件构建集成

### 7.1 SCons 自动编译

`firmware/sf32lb52/src/SConscript` 使用 `Glob('*.c')` 自动包含目录下所有 .c 文件。新增的 3 个 .c 文件将被自动编译和链接，无需修改构建脚本。

### 7.2 符号命名

所有新增符号使用 `mb_gesture_` 前缀，与现有固件代码（`mb_sample`, `mb_proto`, `mb_ble`, `mb_display`, `mb_fx`）无冲突。

### 7.3 依赖库

| 依赖 | 状态 | 说明 |
|------|------|------|
| `stdint.h` | ✅ | C99 标准头，GCC ARM 工具链内置 |
| `stddef.h` | ✅ | C99 标准头 |
| `math.h` (sqrt) | ✅ | newlib 标准库提供，Cortex-M33 软件模拟 double |
| `string.h` (memset/memmove) | ✅ | newlib 标准库提供 |

---

## 8. 已知限制

1. **Double 精度性能**: 特征提取使用 `double` 中间计算，Cortex-M33 无双精度 FPU，软件模拟较慢。但推理频率低（~0.67 Hz），可接受。**不建议**修改为 `float`，因为这会改变特征值，破坏模型一致性。

2. **PC 测试 ≠ 真机验证**: PC 端测试验证了算法正确性，但未覆盖：
   - 实际 IMU 数据噪声特性
   - 采样抖动（实际 21 ms vs 理论 21 ms）
   - 陀螺仪静态零偏（gx=1.0, gy=-3.1, gz=-1.05 dps）
   - 加速度计量程差异（±2g vs 训练数据量程）
   - RT-Thread 任务调度延迟

3. **采样率匹配**: 固件实测 47.62 Hz (21 ms)，模型训练 47.619 Hz。差异 < 0.01%，可忽略。

4. **单位转换**: 固件提供 mg (int16) 和 0.1 dps (int16)，模型需要 g 和 dps。`gesture_infer_push_raw()` 自动转换，但 int16 → float 转换会引入微小量化误差。

5. **窗口管理**: 当前实现使用 `memmove` 移动窗口（每次 2 KB）。如需更高效率，可改为环形缓冲区，但会增加代码复杂度。

---

## 9. 后续步骤（超出本阶段范围）

| 阶段 | 内容 | 依赖 |
|------|------|------|
| 第三阶段 | 实时 IMU 数据接入 — 在 `main.c` 主循环中调用 `mb_gesture_infer_push_raw()` | 本阶段 ✅ |
| 第四阶段 | 动作识别运行时 — 状态机管理（检测窗口满 → 推理 → 结果分发） | 第三阶段 |
| 第五阶段 | BLE ACTION_EVENT 对接 — 将推理结果通过 `mb_proto` 编码为 ACTION_EVENT (0x2) 发送 | 第四阶段 |
| 第六阶段 | 真机测试 — 在 SF32LB52 开发板上验证端到端手势识别 | 第五阶段 |
| 第七阶段 | 文档交付 — 更新 README、协议文档、固件信息 | 第六阶段 |

---

## 10. 验证命令

```bash
# 编译并运行 PC 测试
bash firmware/sf32lb52/tests/pc_gesture/build_and_run.sh

# 单独编译模型文件（验证语法）
gcc -std=c99 -Wall -Wextra -c firmware/sf32lb52/src/gesture_model.c -I firmware/sf32lb52/src -o /tmp/gesture_model.o
gcc -std=c99 -Wall -Wextra -c firmware/sf32lb52/src/gesture_features.c -I firmware/sf32lb52/src -o /tmp/gesture_features.o
gcc -std=c99 -Wall -Wextra -c firmware/sf32lb52/src/gesture_infer.c -I firmware/sf32lb52/src -o /tmp/gesture_infer.o
```

---

## 附录 A: 文件清单

```
firmware/sf32lb52/src/
├── gesture_model.h      (28 行, 模型接口定义)
├── gesture_model.c      (316 行, 264 节点 RF 推理)
├── gesture_features.h   (41 行, 特征提取接口)
├── gesture_features.c   (112 行, 65 维特征提取)
├── gesture_infer.h      (65 行, 统一推理接口)     ← 新增
└── gesture_infer.c      (111 行, 统一推理实现)     ← 新增

firmware/sf32lb52/tests/pc_gesture/
├── gen_test_data.py     (测试数据生成脚本)         ← 新增
├── test_gesture_data.h  (自动生成, 5 类 × 73 样本) ← 新增
├── test_gesture_pc.c    (69 项 PC 测试)            ← 新增
└── build_and_run.sh     (构建运行脚本)             ← 新增
```
