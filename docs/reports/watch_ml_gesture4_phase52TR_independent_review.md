# Phase 5.2-T-R：仓库可移植性独立验收报告

| 项目 | 值 |
|------|-----|
| 阶段 | Phase 5.2-T-R（独立验收） |
| 分支 | `feat/watch-ml-gesture4` |
| HEAD | `f133e8aac3d4a486125fee986983f1664b66497d` |
| 远程同步 | 是（`origin/feat/watch-ml-gesture4`） |
| 验收对象 | Phase 5.2-T 交付物 |
| 验收性质 | 只读独立验证，不重新实现 |
| 日期 | 2026-11-21 |
| 结论 | **PASS_WITH_LIMITATIONS** |

---

## 1. 验收范围

独立验证 Phase 5.2-T（仓库可移植性与路径清理）的 5 项交付：

1. T01：报告中的绝对路径清理（12 处）
2. T02：测试代码可移植性（2 个 Python 脚本）
3. T03：构建脚本整理（6 → 1）
4. T04：测试回归（2225 PASS）
5. T05：Git 安全审计

**不重新实现已有功能，不修改生产代码、测试断言、历史文件。**

---

## 2. Git 状态确认（验收任务 1）

```
分支: feat/watch-ml-gesture4
HEAD: f133e8aac3d4a486125fee986983f1664b66497d
远程: origin/feat/watch-ml-gesture4（已同步）

modified（4 个 tracked 文件）:
  docs/reports/watch_ml_gesture4_phase52R_independent_review.md
  docs/reports/watch_ml_gesture4_phase52_firmware_build_report.md
  firmware/sf32lb52/tests/pc_gesture/gen_test_data.py
  firmware/sf32lb52/tests/pc_gesture/independent_verify.py

untracked（2 个新文件）:
  docs/reports/watch_ml_gesture4_phase52T_repository_cleanup_report.md
  firmware/sf32lb52/build_phase52.ps1
```

**确认**：分支正确，HEAD 与 T 报告记录一致，无意外分支切换或合并。✅

---

## 3. Phase 5.2-T 报告阅读（验收任务 2）

报告路径：`docs/reports/watch_ml_gesture4_phase52T_repository_cleanup_report.md`

报告结构完整，包含：
- Git 初始状态（6 个 untracked 构建脚本）
- T01-T05 五项任务详情
- Git 变更清单（4 modified + 1 untracked + 5 deleted）
- 未修改范围确认（9 项禁止修改项全部保留）
- 剩余问题（3 项，均为低/信息级）

**确认**：报告内容与实际 Git 状态一致。✅

---

## 4. build_phase52.ps1 独立检查（验收任务 3）

文件路径：`firmware/sf32lb52/build_phase52.ps1`（174 行）

### 4.1 可移植性要求逐项验证

| 要求 | 实现位置 | 验证结果 |
|------|----------|----------|
| SDK 路径通过环境变量配置 | L14 `$env:SIFLI_SDK_ROOT` | ✅ |
| SDK 缺失时清晰错误提示 + exit 1 | L15-19 | ✅ |
| SDK 路径存在性验证 | L20-23 | ✅ |
| 工具链路径通过环境变量配置 | L25 `$env:SIFLI_LINK` | ✅ |
| Junction 缺失时清晰错误提示 | L26-36 | ✅ |
| 板型可配置 | L38 `$env:BOARD` 默认 `sf32lb52-lcd_52d` | ✅ |
| 并行数可配置 | L39 `$env:JOBS` 默认 8 | ✅ |
| 环境哈希自动推断 | L43-55 从目录结构推断 | ✅ |
| 关键路径存在性验证 | L70-82（4 个关键路径） | ✅ |
| 项目路径动态计算 | L124 `$MyInvocation.MyCommand.Path` | ✅ |
| 构建退出码保留 | L174 `exit $buildResult` | ✅ |
| 产物检查（7 个） | L154-172（bootloader/main/ftab） | ✅ |
| `--keep-going` 标志 | L140 | ✅ |

### 4.2 个人路径扫描

扫描 `build_phase52.ps1` 全文：

| 模式 | 匹配数 | 说明 |
|------|--------|------|
| `流星` | 0 | 无个人用户名 |
| `D:\VC\MotionBeat` | 0 | 无项目硬编码路径（功能代码） |
| `C:\Users` | 0 | 无用户目录硬编码（功能代码） |

**注**：L17 和 L28 的帮助文本中包含示例路径（`e.g. D:\software\...` 和 `e.g. C:\sifli_link`），这是用户提示而非功能代码路径，属于合理的可移植性辅助。

**结论**：`build_phase52.ps1` 满足全部可移植性要求。✅

### 4.3 未验证项

- **未实际执行构建**：本验收为只读性质，不执行固件构建。T 报告亦将此列为低级剩余问题。构建脚本的正确性仅通过代码审查验证。

---

## 5. Python 测试脚本路径可移植性（验收任务 4）

### 5.1 gen_test_data.py

文件路径：`firmware/sf32lb52/tests/pc_gesture/gen_test_data.py`（157 行）

**diff 验证**：
- 删除：`MODEL_ROOT = Path(r"C:\Users\流星\AppData\Local\Temp\tmp.GW8uL1Dan3\MotionBeat_Gesture4_Model_v1")`
- 新增：`MOTIONBEAT_MODEL_ROOT` 环境变量检查 + `sys.exit(1)` + 明确错误提示
- 新增：`_SCRIPT_DIR = Path(__file__).resolve().parent` 和 `_PROJECT_ROOT = _SCRIPT_DIR.parents[3]`
- `OUTPUT_HEADER` 从 `Path(__file__).parent` 改为 `_SCRIPT_DIR`（语义等价）

**关键发现**：原硬编码路径指向 `AppData\Local\Temp\tmp.GW8uL1Dan3\`（临时目录），即使在本机重启后也不存在。这是一个严重的可移植性缺陷，Phase 5.2-T 正确修复。

### 5.2 independent_verify.py

文件路径：`firmware/sf32lb52/tests/pc_gesture/independent_verify.py`（214 行）

**diff 验证**：
- 删除：`MODEL_ROOT = Path(r"C:\Users\流星\...\MotionBeat_Gesture4_Model_v1")`（同上临时目录）
- 删除：`PORTED_SRC = Path(r"D:\VC\MotionBeat\firmware\sf32lb52\src")`
- 删除：`out_path = Path(r"D:\VC\MotionBeat\...\independent_verification.json")`
- 新增：环境变量检查 + 动态路径计算
- `PORTED_SRC` 改为 `_PROJECT_ROOT / "firmware" / "sf32lb52" / "src"`
- `out_path` 改为 `_SCRIPT_DIR / "independent_verification.json"`

### 5.3 环境变量缺失行为验证

两个脚本在 `MOTIONBEAT_MODEL_ROOT` 缺失时：
1. 输出 `ERROR: Environment variable MOTIONBEAT_MODEL_ROOT is not set.`
2. 输出 `       Point it to the MotionBeat_Gesture4_Model_v1 package root.`
3. `sys.exit(1)`

**结论**：其他电脑克隆仓库后，设置 `MOTIONBEAT_MODEL_ROOT` 即可运行，无需修改代码。✅

### 5.4 测试逻辑保留确认

两个脚本的 diff 仅涉及路径获取方式，未修改：
- `gen_test_data.py`：`parse_log` / `extract_window` / `generate_header` 逻辑
- `independent_verify.py`：ctypes 加载 / 特征比对 / 预测比对 / 概率比对逻辑

**结论**：测试逻辑完整保留，仅路径获取方式改变。✅

---

## 6. 删除脚本引用检查（验收任务 5）

### 6.1 文件系统确认

```
$ ls firmware/sf32lb52/build_phase52*
firmware/sf32lb52/build_phase52.ps1
```

5 个删除脚本确认不存在：
- `build_phase52.bat` ✅ 已删除
- `build_phase52.sh` ✅ 已删除
- `build_phase52_v2.ps1` ✅ 已删除
- `build_phase52_v3.ps1` ✅ 已删除
- `build_phase52_v4.ps1` ✅ 已删除

### 6.2 引用扫描

扫描全仓库 `build_phase52*` 模式：30 处匹配，**全部位于 `docs/reports/` 历史报告 Markdown 文件中**：

| 文件 | 匹配数 | 性质 |
|------|--------|------|
| `phase52T_repository_cleanup_report.md` | 26 | T 报告本身（记录删除操作） |
| `phase52_firmware_build_report.md` | 2 | 历史构建证据（记录 v4 曾用于构建） |
| `phase52R_independent_review.md` | 2 | 历史验收证据（记录 v4 路径） |

**确认**：
- 无任何代码文件（`.c`、`.h`、`.py`）引用已删除脚本
- 无任何构建系统文件（`SConscript`、`CMakeLists.txt`、`Makefile`）引用
- 无任何 CI 配置引用
- 历史报告中的引用是审计证据，应保留

**结论**：删除操作安全，无悬挂引用。✅

---

## 7. 测试回归验证（验收任务 6）

### 7.1 C 单元测试（6 套）

| 测试套件 | PASS | FAIL | 结果 |
|----------|------|------|------|
| test_action_event | 84 | 0 | ✅ |
| test_gesture_pc | 86 | 0 | ✅ |
| test_gesture_rt | 204 | 0 | ✅ |
| test_gesture_state_machine | 113 | 0 | ✅ |
| test_gesture_sm_boundary | 57 | 0 | ✅ |
| test_gesture_sm_reliability | 85 | 0 | ✅ |
| **小计** | **629** | **0** | ✅ |

### 7.2 C 并发测试

| 测试套件 | PASS | FAIL | 结果 |
|----------|------|------|------|
| test_concurrency | 1526 | 0 | ✅ |

### 7.3 Python 测试

| 测试套件 | tests | subtests | FAIL | 结果 |
|----------|-------|----------|------|------|
| test_protocol.py | 31 | 102 | 0 | ✅ |
| test_e2e_action_event.py | 39 | 34 | 0 | ✅ |
| **小计** | **70** | **136** | **0** | ✅ |

### 7.4 总计

| 类别 | 通过数 |
|------|--------|
| C 单元测试 | 629 |
| C 并发测试 | 1526 |
| Python 测试 | 70（136 subtests） |
| **合计** | **2225 PASS / 0 FAIL** |

**与 Phase 5.2-S-R 基线一致**：2225 PASS / 0 FAIL ✅

---

## 8. 测试断言弱化检查（验收任务 7）

### 8.1 Git diff 文件范围

`git diff --name-only` 输出：
```
docs/reports/watch_ml_gesture4_phase52R_independent_review.md
docs/reports/watch_ml_gesture4_phase52_firmware_build_report.md
firmware/sf32lb52/tests/pc_gesture/gen_test_data.py
firmware/sf32lb52/tests/pc_gesture/independent_verify.py
```

**关键确认**：
- 无任何 `test_*.c` 文件修改
- 无任何 `test_*.py` 文件修改
- 无任何 `test_*.exe` 文件修改
- 修改的 `gen_test_data.py` 和 `independent_verify.py` 是**测试数据生成器和独立验证工具**，不是测试断言文件

### 8.2 断言数对比

| 测试套件 | Phase 5.2-S-R 断言数 | Phase 5.2-T-R 断言数 | 变化 |
|----------|---------------------|---------------------|------|
| C 单元（6 套） | 629 | 629 | 0 |
| C 并发 | 1526 | 1526 | 0 |
| Python | 70 (136 sub) | 70 (136 sub) | 0 |
| **合计** | **2225** | **2225** | **0** |

**结论**：测试断言未被弱化、未被减少、预期结果未被修改。✅

---

## 9. 安全审计重新执行（验收任务 8）

### 9.1 Secret Scan

扫描范围：全仓库 `*.py`、`*.ps1`、`*.sh`、`*.bat`、`*.c`、`*.h`、`*.json`、`*.yml`、`*.yaml`

扫描模式：`(api_key|secret|password|token|bearer|authorization)\s*[=:]\s*['"][a-zA-Z0-9]{16,}`

**结果**：0 匹配 ✅

### 9.2 Local Path Scan

扫描范围：全仓库 `*.py`、`*.ps1`、`*.sh`、`*.c`、`*.h`

扫描模式：`C:\Users\` 和 `D:\VC\`

**结果**：1 匹配 ⚠️

| 文件 | 行 | 内容 | 来源 |
|------|-----|------|------|
| `algorithms/tests/verify_plus1_minus1.py` | 9 | `os.chdir(r"D:\VC\MotionBeat")` | commit `36750d9`（C7.4.6 阶段） |

**分析**：
- 该文件最后修改于 commit `36750d9`（`fix(algorithms): finalize C7.3-C7.4.6 integration examples`）
- `git diff HEAD` 显示该文件无未提交修改
- **这是预先存在的硬编码路径，不是 Phase 5.2-T 引入**
- Phase 5.2-T 的清理范围是 `firmware/` 和 `pc-bridge/`，`algorithms/` 不在范围内
- T 报告中 Local Path Scan 声明 0 匹配，其扫描范围隐含为 `firmware/` 和 `pc-bridge/`

**在 Phase 5.2-T 声明范围内**：0 匹配 ✅
**全仓库范围**：1 匹配（预先存在，非 T 引入）⚠️

### 9.3 Binary Scan

扫描范围：所有 untracked 文件

```
firmware/sf32lb52/build_phase52.ps1                                  Unicode text, UTF-8 (with BOM) text
docs/reports/watch_ml_gesture4_phase52T_repository_cleanup_report.md Unicode text, UTF-8 text
```

**结果**：0 个二进制文件 ✅（无 ELF、PE32、.exe、.bin、.elf 等）

### 9.4 git diff --check

```
EXIT=0
```

仅 LF/CRLF 警告（Windows 环境正常），无空白错误。✅

### 9.5 安全审计汇总

| 检查项 | T 声明范围 | 全仓库范围 | 结果 |
|--------|-----------|-----------|------|
| Secret Scan | 0 | 0 | ✅ |
| Local Path Scan | 0 | 1（预先存在） | ⚠️ |
| Binary Scan | 0 | 0 | ✅ |
| git diff --check | EXIT=0 | EXIT=0 | ✅ |

---

## 10. Git diff 和文件变更范围（验收任务 9）

### 10.1 diff 统计

```
 4 files changed, 52 insertions(+), 22 deletions(-)
```

与 T 报告第 7.4 节声明一致。✅

### 10.2 变更文件分类

| 文件 | 类型 | 变更量 | 性质 |
|------|------|--------|------|
| `phase52R_independent_review.md` | 报告 | 2 行 | 路径占位符替换 |
| `phase52_firmware_build_report.md` | 报告 | 32 行 | 路径占位符替换 |
| `gen_test_data.py` | 工具 | +20/-2 | 环境变量 + 动态路径 |
| `independent_verify.py` | 工具 | +20/-2 | 环境变量 + 动态路径 |
| `build_phase52.ps1` | 新增 | 174 行 | 可移植构建脚本 |
| `phase52T_repository_cleanup_report.md` | 新增 | 329 行 | T 阶段报告 |

### 10.3 未修改范围确认

| 禁止修改项 | git diff 中出现 | 状态 |
|------------|----------------|------|
| Random Forest 模型 | 否 | ✅ |
| 65 维特征 | 否 | ✅ |
| 五分类映射 | 否 | ✅ |
| 状态机行为 | 否 | ✅ |
| BLE v1 协议 | 否 | ✅ |
| PC Bridge | 否 | ✅ |
| Unity | 否 | ✅ |
| 测试断言文件（test_*.c/test_*.py） | 否 | ✅ |
| 固件源码（firmware/sf32lb52/src/） | 否 | ✅ |

**结论**：变更范围严格限于路径清理和构建脚本整理，未触及业务逻辑。✅

---

## 11. 历史报告完整性确认（验收任务 10）

`docs/reports/` 目录现有 20 个报告文件：

| # | 报告文件 | 阶段 |
|---|----------|------|
| 1 | watch_ml_gesture4_integration_audit.md | 集成审计 |
| 2 | watch_ml_gesture4_model_port_report.md | 模型移植 |
| 3 | watch_ml_gesture4_model_port_review.md | 模型移植验收 |
| 4 | watch_ml_gesture4_phase31_R4_review.md | Phase 3.1 R4 |
| 5 | watch_ml_gesture4_phase31_integration_report.md | Phase 3.1 集成 |
| 6 | watch_ml_gesture4_phase41_R5_review.md | Phase 4.1 R5 |
| 7 | watch_ml_gesture4_phase41_event_reliability_report.md | Phase 4.1 事件可靠性 |
| 8 | watch_ml_gesture4_phase4_action_state_machine_report.md | Phase 4 状态机 |
| 9 | watch_ml_gesture4_phase4_independent_review.md | Phase 4 独立验收 |
| 10 | watch_ml_gesture4_phase50_ble_protocol_audit.md | Phase 5.0 BLE 协议 |
| 11 | watch_ml_gesture4_phase51_ble_tx_report.md | Phase 5.1 BLE TX |
| 12 | watch_ml_gesture4_phase51_independent_review.md | Phase 5.1 独立验收 |
| 13 | watch_ml_gesture4_phase51_r1_race_fix_report.md | Phase 5.1 R1 竞态修复 |
| 14 | watch_ml_gesture4_phase52R_independent_review.md | Phase 5.2R 独立验收 |
| 15 | watch_ml_gesture4_phase52SR_preflash_review.md | Phase 5.2-S-R 烧录前审计 |
| 16 | watch_ml_gesture4_phase52S_pc_e2e_integration_report.md | Phase 5.2-S PC 端到端 |
| 17 | watch_ml_gesture4_phase52T_repository_cleanup_report.md | Phase 5.2-T 仓库清理 |
| 18 | watch_ml_gesture4_phase52_firmware_build_report.md | Phase 5.2 固件构建 |
| 19 | watch_ml_gesture4_realtime_imu_report.md | 实时 IMU |
| 20 | watch_ml_gesture4_realtime_imu_review.md | 实时 IMU 验收 |

**确认**：
- 所有历史报告完整保留，无删除
- Phase 5.2-T 仅修改了 2 个报告中的路径占位符（技术证据保留）
- 新增 1 个 T 阶段报告
- 审计链条完整：Phase 3.1 → 4 → 4.1 → 5.0 → 5.1 → 5.2 → 5.2R → 5.2S → 5.2-S-R → 5.2T → 5.2-T-R

✅

---

## 12. 重点检查项汇总

| 重点检查项 | 结果 | 说明 |
|------------|------|------|
| `MOTIONBEAT_MODEL_ROOT` 缺失时清晰错误提示 | ✅ | 两个 Python 脚本均有 `sys.exit(1)` + 明确提示 |
| 项目内部路径基于 `Path(__file__)` 计算 | ✅ | `_SCRIPT_DIR` + `_PROJECT_ROOT` |
| 构建脚本不依赖个人用户名 | ✅ | 无 `流星`、无 `C:\Users` 功能路径 |
| 无硬编码 SDK 安装路径 | ✅ | 通过 `${SIFLI_SDK_ROOT}` 环境变量 |
| 构建失败正确返回非零退出码 | ✅ | `exit $buildResult`（L174） |
| 未意外上传 SDK/工具链/固件二进制 | ✅ | Binary Scan 0 个二进制文件 |

---

## 13. 发现的问题

### 13.1 P0（阻断性）

无。

### 13.2 P1（高优先级）

无。

### 13.3 P2（低优先级 / 信息）

| ID | 问题 | 级别 | 说明 |
|----|------|------|------|
| P2-1 | `algorithms/tests/verify_plus1_minus1.py:9` 硬编码 `os.chdir(r"D:\VC\MotionBeat")` | 低 | **预先存在**（commit `36750d9`，C7.4.6 阶段），非 Phase 5.2-T 引入。不在 T 阶段清理范围内。建议未来阶段清理 `algorithms/` 目录可移植性。 |
| P2-2 | `build_phase52.ps1` 未实际执行验证 | 低 | T 报告已声明。本验收为只读性质，仅通过代码审查验证可移植性。建议在下次固件构建时实际执行。 |
| P2-3 | `MOTIONBEAT_MODEL_ROOT` 环境变量未写入 README | 低 | T 报告已声明。脚本错误提示中已说明用途。 |
| P2-4 | T 报告 Local Path Scan 范围未显式声明 | 信息 | T 报告 6.2 节未明确扫描目录范围，隐含为 `firmware/` 和 `pc-bridge/`。建议未来报告显式声明扫描范围。 |

---

## 14. 与 T 报告声明对比

| T 报告声明 | 独立验证结果 | 一致性 |
|-----------|-------------|--------|
| 4 files changed, 52 insertions(+), 22 deletions(-) | `git diff --stat` 确认 | ✅ 一致 |
| 2225 PASS / 0 FAIL | 实际执行 2225 PASS / 0 FAIL | ✅ 一致 |
| Secret Scan 0 匹配 | 独立扫描 0 匹配 | ✅ 一致 |
| Local Path Scan 0 匹配 | T 范围内 0，全仓库 1（预先存在） | ⚠️ 基本一致 |
| Binary Scan 0 个 | 独立扫描 0 个 | ✅ 一致 |
| git diff --check EXIT=0 | 独立执行 EXIT=0 | ✅ 一致 |
| 5 个脚本已删除 | 文件系统确认 5 个不存在 | ✅ 一致 |
| 测试断言未修改 | git diff 确认无 test_* 文件 | ✅ 一致 |
| 历史报告保留 | 20 个报告完整存在 | ✅ 一致 |

---

## 15. 结论

### 15.1 验收结论

**PASS_WITH_LIMITATIONS**

### 15.2 结论依据

**PASS 部分**（Phase 5.2-T 声明目标全部达成）：

1. ✅ 报告绝对路径清理：12 处替换为环境变量占位符，技术证据保留
2. ✅ 测试代码可移植性：2 个脚本从硬编码改为环境变量 + 动态计算
3. ✅ 构建脚本整理：6 个重复脚本合并为 1 个可移植版本
4. ✅ 测试回归：2225 PASS / 0 FAIL，与基线一致
5. ✅ 安全审计（声明范围内）：无密钥、无个人路径、无二进制文件
6. ✅ 测试断言未弱化
7. ✅ 历史报告完整保留
8. ✅ 变更范围严格限于路径清理，未触及业务逻辑

**LIMITATIONS 部分**：

1. ⚠️ `algorithms/tests/verify_plus1_minus1.py:9` 存在预先硬编码路径（非 T 引入，不在 T 范围内）
2. ⚠️ `build_phase52.ps1` 未实际执行构建验证（只读验收性质）
3. ⚠️ `MOTIONBEAT_MODEL_ROOT` 环境变量未写入 README

### 15.3 进入下一阶段的建议

- **允许进入 Phase 5.3**：Phase 5.2-T 的声明目标全部达成，不存在阻断性问题
- **建议在 Phase 5.3 或后续阶段处理**：
  1. 清理 `algorithms/tests/verify_plus1_minus1.py` 的硬编码路径（P2-1）
  2. 在实际固件构建时执行 `build_phase52.ps1` 验证（P2-2）
  3. 将 `MOTIONBEAT_MODEL_ROOT` 写入 README 或 AGENTS.md（P2-3）

---

## 16. 审计签名

| 项目 | 值 |
|------|-----|
| 审计性质 | 独立只读验收 |
| 审计范围 | Phase 5.2-T 全部交付物 |
| 验收日期 | 2026-11-21 |
| 验收结论 | PASS_WITH_LIMITATIONS |
| P0 问题 | 0 |
| P1 问题 | 0 |
| P2 问题 | 4（均为低/信息级） |
| 阻断下一阶段 | 否 |

**完成后停止，等待人工审核。**
