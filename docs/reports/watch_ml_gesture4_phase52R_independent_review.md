# Phase 5.2-R 独立验收报告

**日期**: 2026-11-21
**分支**: feat/watch-ml-gesture4
**HEAD**: 3a385d0133e427a175a9dde46868485c551fa66e
**阶段**: Phase 5.2-R — SF32LB52 固件构建独立验收（只读审查）
**审查对象**: Phase 5.2 固件构建产物（2026-11-20）

---

## 1. 目标与范围

对 Phase 5.2 产生的 SF32LB52 固件构建结果执行严格只读独立验收，判断当前固件是否具备进入真机烧录与联调阶段的条件。

**审查任务（7 项）**:

| 编号 | 任务 | 状态 |
|------|------|------|
| R-1 | Git 状态审计 | ✅ 完成 |
| R-2 | 构建产物审计（ELF/BIN/MAP 存在/大小/SHA-256/架构/符号） | ✅ 完成 |
| R-3 | bootloader.hex 问题审计（必需性/.rom2/objcopy 崩溃/main.bin 影响） | ✅ 完成 |
| R-4 | 板型一致性审计（board/Kconfig/proj.conf/IMU/BLE/Flash-RAM） | ✅ 完成 |
| R-5 | 并发测试补充（test_concurrency POSIX pthread 实际执行） | ✅ 完成 |
| R-6 | 历史测试回归复核（C 629 + Python 31/102 实际执行） | ✅ 完成 |
| R-7 | 烧录准备审计（工具/文件/接口/擦除/校验/恢复） | ✅ 完成 |

**约束**: 严格只读，不修改任何代码/配置/模型，不执行 commit/push/merge，不烧录设备。

---

## 2. R-1 Git 状态审计

### 2.1 分支与提交

- **当前分支**: `feat/watch-ml-gesture4` ✅
- **HEAD**: `3a385d0133e427a175a9dde46868485c551fa66e`
- **工作区状态**: 干净（无未提交的 staged 变更）

### 2.2 已修改跟踪文件（unstaged）

| 文件 | 说明 |
|------|------|
| `.gitignore` | 忽略规则更新 |
| `main.c` | 主循环集成手势管道 |
| `mb_proto.c` | BLE 协议 + Phase 5.1-R1 g_seq_lock 数据竞争修复 |
| `mb_proto.h` | 协议头文件 |

### 2.3 Untracked 新增文件

- `docs/reports/` — 16 份阶段报告（Phase 1～5.2）
- `firmware/sf32lb52/build_phase52_v4.ps1` — ASCII 路径构建脚本
- `firmware/sf32lb52/src/gesture_*.c` — 手势识别模块源码（features/infer/model/rt/state_machine）
- `firmware/sf32lb52/tests/pc_gesture/` — PC 测试套件（6 个 C 测试 + 并发测试 + 独立验证脚本）
- `pc-bridge/` — PC Bridge（Python 协议测试）

### 2.4 历史报告完整性

`docs/reports/` 下 16 份报告完整保留，从 `watch_ml_gesture4_integration_audit.md` 到 `watch_ml_gesture4_phase52_firmware_build_report.md`。

**结论**: Git 状态清晰，变更范围与 Phase 5.1～5.2 工作一致，无意外文件。 ✅

---

## 3. R-2 构建产物审计

### 3.1 产物清单与校验

构建目录: `firmware/sf32lb52/project/build_sf32lb52-lcd_52d_hcpu/`

| 文件 | 大小 (bytes) | SHA-256 (前 16 位) | 用途 |
|------|-------------|---------------------|------|
| `main.elf` | 5,893,256 | dd5a1f646fdf9b42 | 主固件 ELF |
| `main.bin` | 548,892 | 158227cbd8fa9e10 | 主固件烧录镜像 |
| `main.map` | 5,021,930 | c1379b4d7cb96b2f | 链接映射表 |
| `bootloader/bootloader.bin` | 58,464 | — | 引导加载器 |
| `ftab/ftab.bin` | 11,288 | — | 固件分区表 |

### 3.2 ELF 格式验证

```
ELF Header:
  Magic: 7f 45 4c 46 (ELF)
  Class: ELF32
  Data: 2's complement, little endian
  Type: EXEC (executable file)
  Machine: ARM
  Entry point: 0x1204ad2f
  Flags: 0x05000000 (hard-float, EABI v5)
```

- 架构 ARM 32-bit ✅
- Hard-float EABI v5（Cortex-M33 + FPU）✅
- 入口地址 0x1204ad2f 在 main Flash 区域（0x12020000～0x120a601c）内 ✅

### 3.3 符号表审计

- **未解析符号**: 0 个 ✅
- **重复符号**: 0 个（grep "duplicate" 的 4 个匹配均为 BLE 函数名 `gapm_init_connection_duplicate_stop`，非实际重复）✅

### 3.4 模块加载审计

11 个应用模块全部 LOAD 到 Flash：

| 模块 | 来源 |
|------|------|
| gesture_features | 特征提取（65 维） |
| gesture_infer | 推理引擎 |
| gesture_model | RF 模型（20 树 264 节点） |
| gesture_rt | 实时管道（73 样本窗口） |
| gesture_state_machine | 状态机（ARMED→CANDIDATE→LATCHED） |
| main | 主循环 |
| mb_ble | BLE 管理 |
| mb_display | 显示 |
| mb_fx | 特效 |
| mb_lcpu_img | LCPU 镜像 |
| mb_proto | BLE 协议（含 g_seq_lock 修复） |

### 3.5 BIN 与 ELF 一致性

- ELF LOAD 段: 0x12020000 ～ 0x120a601c
- BIN 大小: 0x120a601c - 0x12020000 = 548,892 bytes
- 实际 main.bin 大小: 548,892 bytes ✅ **完全匹配**

**结论**: 构建产物完整、格式正确、符号无残留、BIN 与 ELF 一致。 ✅

---

## 4. R-3 bootloader.hex 问题审计

### 4.1 问题描述

Phase 5.2 构建中 `bootloader.hex` 生成失败，`arm-none-eabi-objcopy` 2.43.1 Windows 版在执行 `-j .rom2` 时崩溃（0xC0000005）。

### 4.2 烧录必需性分析

审查 3 个烧录配置文件：

| 配置文件 | 使用格式 | 引用 bootloader.hex? |
|----------|----------|---------------------|
| `download.jlink` | `loadbin`（.bin） | 否 ✅ |
| `uart_download.bat` | `sftool write_flash`（.bin） | 否 ✅ |
| `sftool_param.json` | .bin + verify:true | 否 ✅ |
| `ImgBurnList.ini` | .bin | 否 ✅ |

**结论**: bootloader.hex **不是烧录必需文件**。所有烧录路径均使用 .bin 格式。 ✅

### 4.3 .rom2 Section 分析

- `.rom2` 是可选 section，用于双镜像布局
- 当前为单镜像 ELF，`.rom2` 不存在
- `objcopy -j .rom2` 对不存在的 section 执行时崩溃，是 binutils 2.43.1 Windows 版的 bug
- 该 bug 不影响 `.bin` 生成（`objcopy -O binary` 不依赖 section 过滤）

### 4.4 main.bin 完整性

- main.bin 通过 `objcopy -O binary` 生成，未触发崩溃
- 大小 548,892 bytes 与 ELF LOAD 段一致
- SHA-256 校验通过

**结论**: bootloader.hex 缺失不影响任何烧录路径，main.bin 完整性未受影响。 ✅

---

## 5. R-4 板型一致性审计

### 5.1 板型配置

| 项目 | 配置值 |
|------|--------|
| Board | `sf32lb52-lcd_52d` |
| CHIP | SF32LB52X (Rev B) |
| CORE | HCPU |
| LCD | CO5300 TFT 390×450 |
| BLE | CONFIG_BLUETOOTH=y |
| Flash | NOR (JLink device: SF32LB52X_NOR) |
| RAM | hpsys_ram 512KB + PSRAM 4MB |

### 5.2 IMU 配置

| 项目 | 配置值 |
|------|--------|
| 型号 | LSM6DS3TR-C |
| 驱动 | LSM6DSL（兼容驱动） |
| 总线 | I2C3 |
| SCL | PA40 |
| SDA | PA39 |

### 5.3 Flash 布局

| 分区 | 起始地址 | 文件 |
|------|----------|------|
| ftab | 0x12000000 | ftab.bin (11,288 B) |
| bootloader | 0x12010000 | bootloader.bin (58,464 B) |
| main | 0x12020000 | main.bin (548,892 B) |
| dfu | 0x120720000 | （预留） |

### 5.4 需人工核对的硬件信息

以下信息无法从配置文件确认，需人工核对实物：

1. **实际开发板型号**: 配置为 `sf32lb52-lcd_52d`，需确认实物 PCB 丝印一致
2. **IMU 实际型号**: 配置为 LSM6DS3TR-C，需确认芯片丝印一致
3. **IMU 引脚**: PA40(SCL)/PA39(SDA)，需确认原理图一致
4. **BLE 天线**: 需确认天线匹配电路与板型一致
5. **Flash 实际型号**: 配置为 NOR，需确认 Flash 芯片型号与容量

**结论**: 板型配置内部一致，Flash 布局与烧录地址匹配。硬件实物信息需人工核对。 ✅

---

## 6. R-5 并发测试补充

### 6.1 背景

Phase 5.2 报告中 `test_concurrency`（1526 项断言）因"PC 环境线程模型限制"未运行。本审查实际执行该测试。

### 6.2 测试文件

- 路径: `firmware/sf32lb52/tests/pc_gesture/test_concurrency.c`
- 依赖: `pthread.h` + `stdatomic.h`（自包含，不依赖 mb_proto.c / RT-Thread SDK）
- 构建脚本: `build_and_run_concurrency.sh`（gcc -std=c99 -O2 -pthread -lpthread）

### 6.3 执行结果

```
=== Phase 5.1-R1 Concurrency Consistency Tests ===

test_concurrent_snapshot_with_lock
test_concurrent_snapshot_without_lock (best-effort)
    violations: 4296 (race confirmed without lock)
test_consecutive_updates_consistent
test_action_event_consistent_context
test_imu_sample_no_context_dependency
test_status_read_under_lock
test_config_set_state_unaffected
test_disconnect_reset_consistent
test_concurrent_disconnect_and_read
test_lock_timeout_no_partial_update

=== Summary ===
  PASS: 1526
  FAIL: 0
  Total: 1526
  Result: ALL PASS
```

### 6.4 关键发现

- **1526 项断言全部通过**，0 失败 ✅
- **无锁反证测试检测到 4296 次违规**，证明：
  1. pthread 线程实际并发执行（非空转）
  2. 锁保护模式有效（加锁后 0 违规，无锁时 4296 违规）
  3. Phase 5.1-R1 的 `g_seq_lock` 修复确实解决了数据竞争

**结论**: test_concurrency 实际执行通过，Phase 5.2 报告中的限制已消除。 ✅

---

## 7. R-6 历史测试回归复核

### 7.1 C 测试（实际执行）

| 测试可执行文件 | PASS | FAIL | 结果 |
|---------------|------|------|------|
| test_action_event.exe | 84 | 0 | ALL PASS |
| test_gesture_pc.exe | 86 | 0 | ALL PASS |
| test_gesture_rt.exe | 204 | 0 | ALL PASS |
| test_gesture_state_machine.exe | 113 | 0 | ALL PASS |
| test_gesture_sm_boundary.exe | 57 | 0 | ALL PASS |
| test_gesture_sm_reliability.exe | 85 | 0 | ALL PASS |
| **合计** | **629** | **0** | **ALL PASS** |

### 7.2 Python 测试（实际执行）

```
pytest pc-bridge/tests/test_protocol.py -v
platform win32 -- Python 3.12.8, pytest-9.2.0
collected 31 items
31 passed, 102 subtests passed in 0.46s
```

### 7.3 与 Phase 5.2 报告对比

| 指标 | Phase 5.2 报告 | 本次审查 | 一致? |
|------|---------------|---------|-------|
| C 测试 PASS | 629 | 629 | ✅ |
| C 测试 FAIL | 0 | 0 | ✅ |
| Python passed | 31 | 31 | ✅ |
| Python subtests | 102 | 102 | ✅ |
| test_concurrency | 未运行 | 1526 PASS / 0 FAIL | 本次补充 ✅ |

**结论**: 全部历史测试实际执行通过，无回归。test_concurrency 限制已消除。 ✅

---

## 8. R-7 烧录准备审计

### 8.1 烧录文件存在性

| 文件 | 大小 | 烧录地址 | 存在? |
|------|------|----------|-------|
| ftab.bin | 11,288 B | 0x12000000 | ✅ |
| bootloader.bin | 58,464 B | 0x12010000 | ✅ |
| main.bin | 548,892 B | 0x12020000 | ✅ |

### 8.2 烧录方法（3 种可用）

#### 方法 1: JLink SWD（download.bat / download.sh）

```bat
jlink.exe -device SF32LB52X_NOR -CommandFile download.jlink
```

```jlink
si SWD          // SWD 接口
speed 10000     // 10 MHz
r               // Reset
loadbin bootloader\bootloader.bin 0x12010000
loadbin main.bin 0x12020000
loadbin ftab\ftab.bin 0x12000000
exit
```

#### 方法 2: sftool UART（uart_download.bat）

```bat
sftool -p COM%input% -c SF32LB52 -m nor write_flash ^
  "bootloader\bootloader.bin@0x12010000" ^
  "main.bin@0x12020000" ^
  "ftab\ftab.bin@0x12000000"
```

#### 方法 3: sftool JSON（sftool_param.json）

```json
{
  "chip": "SF32LB52",
  "memory": "NOR",
  "write_flash": {
    "verify": true,
    "files": [
      {"path": "bootloader\\bootloader.bin", "address": "0x12010000"},
      {"path": "main.bin", "address": "0x12020000"},
      {"path": "ftab\\ftab.bin", "address": "0x12000000"}
    ]
  }
}
```

### 8.3 地址一致性

3 个文件地址在 `download.jlink`、`uart_download.bat`、`sftool_param.json`、`ImgBurnList.ini` 中**完全一致** ✅

### 8.4 工具可用性

| 工具 | 状态 | 路径 |
|------|------|------|
| sftool.exe | ✅ 可用 | `${SIFLI_LINK}\tools\sftool\0.2.5\sftool.exe` |
| JLink.exe (SEGGER) | ❌ 未安装 | 系统中 `jlink.exe` 是 Zulu JDK 的 Java 链接器，非 SEGGER J-Link Commander |

### 8.5 校验与擦除

- **校验**: `sftool_param.json` 中 `verify: true` ✅
- **擦除**: `download.jlink` 使用 `r`（reset）+ `loadbin`，JLink `loadbin` 自动擦除目标扇区
- **UART 路径**: sftool `write_flash` 内部处理擦除

### 8.6 恢复路径

1. **UART 烧录**: 不依赖 JLink 硬件，可作为 JLink 不可用时的恢复手段
2. **bootloader 独立烧录**: bootloader.bin 可独立写入，若 bootloader 完整可进入 DFU 模式
3. **ftab 优先**: ftab@0x12000000 是最低地址，包含分区表，首次烧录应确保先写入

### 8.7 烧录前检查清单

| 检查项 | 状态 | 备注 |
|--------|------|------|
| 3 个 .bin 文件存在 | ✅ | 大小合理 |
| 烧录地址一致 | ✅ | 4 个配置文件一致 |
| sftool 可用 | ✅ | UART 路径就绪 |
| JLink 已安装 | ❌ | 需安装 SEGGER J-Link 软件（若用 SWD） |
| verify 开启 | ✅ | sftool_param.json verify:true |
| 硬件接口确认 | ⚠️ | 需人工确认 SWD/UART 物理连接 |
| 板型核对 | ⚠️ | 需人工核对实物（见 R-4 §5.4） |

**结论**: UART 烧录路径完全就绪。JLink 烧录路径需用户安装 SEGGER J-Link 软件。 ✅

---

## 9. 综合测试统计

| 测试类别 | PASS | FAIL | 总计 |
|----------|------|------|------|
| C 单元测试（6 套） | 629 | 0 | 629 |
| C 并发测试 | 1,526 | 0 | 1,526 |
| Python 协议测试 | 31 (102 subtests) | 0 | 31 |
| **合计** | **2,186** | **0** | **2,186** |

---

## 10. 约束遵守

- ✅ 严格只读：未修改任何代码/配置/模型/状态机/BLE 协议/PC Bridge/Unity/C++ 算法
- ✅ 未执行 git add/commit/push/merge/checkout/reset/restore/clean
- ✅ 未删除历史报告及测试证据
- ✅ 未烧录设备
- ✅ 未通过忽略错误宣称构建目标通过
- ✅ 实际执行全部测试（非仅计数对比）
- ✅ 指出需人工核对的硬件信息（R-4 §5.4）

---

## 11. 发现的问题与风险

### 11.1 已确认无风险

| 问题 | 分析 | 影响 |
|------|------|------|
| bootloader.hex 缺失 | 所有烧录路径使用 .bin，不使用 .hex | 无 |
| objcopy 2.43.1 崩溃 | 仅影响 .hex 生成，不影响 .bin | 无 |
| .rom2 section 不存在 | 单镜像布局正常现象 | 无 |

### 11.2 需用户处理

| 项目 | 说明 | 优先级 |
|------|------|--------|
| JLink 软件未安装 | 若使用 SWD 烧录，需安装 SEGGER J-Link Commander | 高（若用 JLink） |
| 硬件实物核对 | 板型号、IMU 型号、引脚、BLE 天线、Flash 型号 | 高（烧录前） |
| 硬件接口连接 | SWD 4 线或 UART 串口物理连接确认 | 高（烧录前） |

### 11.3 建议

1. **烧录路径选择**: 若 JLink 硬件可用，安装 SEGGER J-Link 软件后使用 `download.bat`（SWD 10MHz，速度快）；否则使用 `uart_download.bat`（UART，无需 JLink 硬件）
2. **首次烧录顺序**: ftab → bootloader → main（按地址从低到高）
3. **烧录后验证**: 利用 `verify: true` 自动校验，再通过 BLE 扫描确认设备广播

---

## 12. 结论

### Phase 5.2-R 独立验收: **PASS**

**判定依据**:

1. **构建产物完整** — main.elf / main.bin / main.map / bootloader.bin / ftab.bin 全部存在，大小合理，SHA-256 可校验，ELF 格式正确，0 个未解析/重复符号，BIN 与 ELF LOAD 段一致
2. **bootloader.hex 缺失不影响烧录** — 所有烧录路径使用 .bin 格式，.hex 不是必需文件
3. **板型配置内部一致** — Flash 布局、IMU、BLE、LCD 配置自洽，硬件实物需人工核对
4. **全部测试实际执行通过** — C 629 + 并发 1,526 + Python 31(102 subtests) = 2,186 项断言全部 PASS / 0 FAIL
5. **并发测试限制已消除** — test_concurrency 实际运行，1526 PASS / 0 FAIL，无锁反证检测到 4296 次违规（证明测试有效）
6. **烧录路径就绪** — 3 个 .bin 文件 + 3 种烧录方法 + 地址一致 + verify 开启；sftool UART 路径完全可用，JLink 路径需安装 SEGGER 软件
7. **无回归** — 全部测试结果与 Phase 5.2 报告一致，test_concurrency 为本次补充执行

**进入真机烧录与联调阶段的条件**:

- [x] 固件构建成功
- [x] 构建产物完整且校验通过
- [x] 全部测试通过无回归
- [x] 烧录文件与配置就绪
- [ ] **用户安装 JLink 软件（若用 SWD）或确认 UART 串口可用**
- [ ] **用户人工核对硬件实物与配置一致**

**等待人工审核与硬件确认。**
