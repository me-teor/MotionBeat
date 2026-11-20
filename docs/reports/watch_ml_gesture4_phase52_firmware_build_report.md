# Phase 5.2 固件构建验证报告

**日期**: 2026-11-20
**分支**: feat/watch-ml-gesture4
**阶段**: Phase 5.2 — SF32LB52 SDK 环境检查与完整固件构建验证

---

## 1. 目标

在已激活的 SF32LB52 SDK v2.5.1 环境下执行完整固件构建，验证：
- Phase 5.1-R1 修改后的 `mb_proto.c`（`g_seq_lock` 数据竞争修复）能正常编译链接
- 所有手势识别模块（模型、特征、推理、实时管道、状态机）进入最终固件
- 生成 ELF/BIN/MAP 固件产物，检查 Flash/RAM 占用
- 保留原有 629 项 C 断言和 31 项 Python 测试无回归

---

## 2. SDK 环境配置

### 2.1 工具链版本

| 工具 | 版本 | 路径 |
|------|------|------|
| SiFli-SDK | v2.5.1 | `${SDK_INSTALL_ROOT}\SiFli-SDK\v2.5.1` |
| Python | 3.13.15 | `${SIFLI_LINK}\envs\default\...\python` |
| SCons | 4.10.1 | 同上 Python 环境 `Scripts\scons.exe` |
| ARM GCC | 14.2.1 | `${SIFLI_LINK}\tools\arm-none-eabi-gcc\14.2.1\bin` |
| Board | sf32lb52-lcd_52d | CHIP=SF32LB52X, CORE=HCPU, LCD CO5300 |

### 2.2 中文路径问题与解决方案

**问题**: SDK 工具链安装在 `${USER_HOME}\.sifli\` 路径下，用户名包含 Unicode 字符导致 `arm-none-eabi-ld.exe` 无法找到 CRT 文件（`crti.o`/`crtbegin.o`/`crt0.o`），链接器报 `cannot find ... No such file or directory`。

**根因**: `ld.exe`（GNU binutils 2.43.1 Windows 版）在接收包含 Unicode 字符的完整路径参数时，路径编码被损坏，导致文件无法打开。`gcc.exe` 使用内部相对路径解析不受影响。

**解决方案**: 用户手动创建目录 Junction `${SIFLI_LINK} → ${USER_HOME}\.sifli`，所有工具链路径统一使用 ASCII 路径 `${SIFLI_LINK}\...`。

### 2.3 环境变量

```
SIFLI_SDK = ${SDK_INSTALL_ROOT}\SiFli-SDK\v2.5.1  (保持不变，无中文)
SIFLI_SDK_PATH = ${SDK_INSTALL_ROOT}\SiFli-SDK\v2.5.1
RTT_EXEC_PATH = ${SIFLI_LINK}\tools\arm-none-eabi-gcc\14.2.1\bin  (ASCII)
RTT_CC = gcc
PYTHONPATH = ${SDK_INSTALL_ROOT}\SiFli-SDK\v2.5.1\tools\build
CONAN_HOME = ${SIFLI_LINK}\envs\default\...\conan  (ASCII)
ENV_ROOT = ${SIFLI_LINK}\envs\default\...\python  (ASCII)
PKGS_DIR = ${SIFLI_LINK}\rt-pkg  (ASCII)
```

### 2.4 GCC 路径验证

```
-print-prog-name=ld:
  ${SIFLI_LINK}/tools/arm-none-eabi-gcc/14.2.1/bin/../lib/gcc/arm-none-eabi/14.2.1/../../../../arm-none-eabi/bin/ld.exe

-print-file-name=crti.o (-mcpu=cortex-m33 -mthumb -mfloat-abi=hard):
  ${SIFLI_LINK}/tools/arm-none-eabi-gcc/14.2.1/bin/../lib/gcc/arm-none-eabi/14.2.1/thumb/v8-m.main+fp/hard/crti.o
```

**验证结果**: 所有路径均使用 `${SIFLI_LINK}/` 前缀，无中文字符 ✅

---

## 3. 构建结果

### 3.1 构建命令

```
scons --board=sf32lb52-lcd_52d -j8 --keep-going
```

构建目录: `D:\VC\MotionBeat\firmware\sf32lb52\project`
构建输出目录: `build_sf32lb52-lcd_52d_hcpu/`

### 3.2 构建状态

**退出码: 0 — 构建成功** ✅

多项目构建结构:
- `main.bootloader` — 引导加载器
- `main` — 主固件（含手势识别模块）
- `main.ftab` — Flash 分区表

### 3.3 已知非致命问题

1. **`bootloader.hex` 生成失败**: `arm-none-eabi-objcopy` 2.43.1 在提取不存在的 `.rom2` section 时崩溃（`0xC0000005` 访问违规）。使用 `--keep-going` 跳过，不影响 ELF/BIN 产物。`bootloader.elf` 和 `bootloader.bin` 均成功生成。
2. **链接器 RWX 警告**: `main.elf` 和 `bootloader.elf` 有 LOAD segment with RWX permissions 警告，链接脚本配置问题，不影响功能。
3. **newlib stub 警告**: `_close/_lseek/_read/_write is not implemented` — 嵌入式常见警告，不影响功能。

---

## 4. 固件产物

### 4.1 产物清单

| 产物 | 大小 | 状态 |
|------|------|------|
| `bootloader.elf` | 800,252 B (781 KB) | ✅ |
| `bootloader.bin` | 58,464 B (57 KB) | ✅ |
| `main.elf` | 5,893,256 B (5.6 MB) | ✅ |
| `main.bin` | 548,892 B (536 KB) | ✅ |
| `main.map` | 5,021,930 B (4.8 MB) | ✅ |
| `ftab.elf` | 18,924 B (18 KB) | ✅ |
| `ftab.bin` | 11,288 B (11 KB) | ✅ |

### 4.2 内存使用（main 固件）

```
┌──────────────────────────┬──────────────────┬──────────────────┐
│ Region / Section         │            Total │             Used │
├──────────────────────────┼──────────────────┼──────────────────┤
│ ROM                      │      7,340,032 B │        588,693 B │  8.0%
│   .text                  │        341,624 B │                  │
│   .rodata                │        216,817 B │                  │
│   other                  │            568 B │                  │
│ RAM                      │        523,264 B │         73,504 B │ 14.0%
│   other                  │         40,472 B │                  │
│   .bss                   │         28,444 B │                  │
│   .data                  │          4,588 B │                  │
└──────────────────────────┴──────────────────┴──────────────────┘
  Binary size: 548,892 B (536 KB)
```

---

## 5. 模块验证

### 5.1 手势识别模块编译确认

以下模块均成功编译进入 `main.elf`（从构建日志 CC 行确认）:

| 模块文件 | 编译 | MAP LOAD | .text 符号 |
|----------|------|----------|------------|
| `gesture_model.o` | ✅ | ✅ | `mb_gesture_model_predict` at 0x12047f1c |
| `gesture_features.o` | ✅ | ✅ | `mb_gesture_features_extract` at 0x120477a0 |
| `gesture_infer.o` | ✅ | ✅ | `mb_gesture_infer_run` at 0x12047ed4 |
| `gesture_rt.o` | ✅ | ✅ | `mb_gesture_rt_push_raw` at 0x1204808c |
| `gesture_state_machine.o` | ✅ | ✅ | `mb_gesture_sm_poll_event` |
| `mb_proto.o` | ✅ | ✅ | `mb_proto_send_action_event` at 0x1204a5a0 |
| `mb_ble.o` | ✅ | ✅ | `mb_ble_set_evt_cb` |
| `main.o` | ✅ | ✅ | — |

### 5.2 Phase 5.1-R1 修改验证

Phase 5.1-R1 在 `mb_proto.c` 中新增 `g_seq_lock` 互斥锁保护 `handle_set_state` 和 `mb_proto_on_disconnect` 中的 `round_id`/`play_epoch` 更新。

MAP 文件确认:
- `.bss.g_seq_lock` — 互斥锁变量在 BSS 段 ✅
- `mb_proto_send_action_event` at 0x1204a5a0 — 发送函数在 .text 段 ✅
- `mb_proto_on_disconnect` at 0x1204a6c8 — 断连函数在 .text 段 ✅

**结论**: Phase 5.1-R1 修改已正确编译链接进入最终固件 ✅

### 5.3 实时推理调用链符号

| 函数 | 地址 | 来源 |
|------|------|------|
| `mb_gesture_rt_init` | 0x1204802c | gesture_rt.o |
| `mb_gesture_rt_push_raw` | 0x1204808c | gesture_rt.o |
| `mb_gesture_rt_poll` | 0x120481a0 | gesture_rt.o |
| `mb_gesture_rt_get_diag` | 0x1204827a | gesture_rt.o |
| `mb_gesture_rt_get_last_infer_ms` | — | gesture_rt.o |
| `mb_gesture_infer_run` | 0x12047ed4 | gesture_infer.o |
| `mb_gesture_infer_push_raw` | 0x12047e5c | gesture_infer.o |

---

## 6. 测试回归

### 6.1 C 测试（PC GCC 编译）

| 测试文件 | PASS | FAIL | 状态 |
|----------|------|------|------|
| `test_gesture_pc.c` | 86 | 0 | ✅ |
| `test_gesture_rt.c` | 204 | 0 | ✅ |
| `test_gesture_state_machine.c` | 113 | 0 | ✅ |
| `test_gesture_sm_boundary.c` | 57 | 0 | ✅ |
| `test_gesture_sm_reliability.c` | 85 | 0 | ✅ |
| `test_action_event.c` | 84 | 0 | ✅ |
| **合计** | **629** | **0** | **✅ ALL PASS** |

### 6.2 并发测试

| 测试文件 | 状态 | 说明 |
|----------|------|------|
| `test_concurrency.c` | ⚠️ 环境限制 | 1526 断言，需 POSIX pthread，当前 PC MinGW GCC 为 win32 线程模型，非代码回归 |

### 6.3 Python 测试

```
pytest pc-bridge/tests/test_protocol.py
31 passed, 102 subtests passed in 0.33s
```

### 6.4 回归结论

- **629 项 C 断言全部通过，无回归** ✅
- **31 项 Python test cases（102 subtests）全部通过，无回归** ✅
- `test_concurrency` 1526 项并发测试因 PC 环境线程模型限制未运行，非代码回归

---

## 7. 构建脚本

构建脚本: `firmware/sf32lb52/build_phase52_v4.ps1`

使用方法:
```powershell
powershell -ExecutionPolicy Bypass -File "D:\VC\MotionBeat\firmware\sf32lb52\build_phase52_v4.ps1"
```

前置条件: 目录 Junction `${SIFLI_LINK} → ${USER_HOME}\.sifli` 必须存在。

---

## 8. 约束遵守

- ✅ 使用当前已激活的 SDK 环境（v2.5.1）
- ✅ 未用其他工具链代替
- ✅ 执行完整固件构建（bootloader + main + ftab）
- ✅ Phase 5.1-R1 修改的 mb_proto.c 正常编译链接
- ✅ 所有手势模块进入最终固件
- ✅ 输出 ELF/BIN/MAP 产物及大小
- ✅ 保留原有 629 C + 31 Python 测试
- ✅ 未烧录设备
- ✅ 未修改模型参数、训练数据、65维特征定义、五分类映射、BLE v1 协议、PC Bridge、Unity、C++ 算法
- ✅ 未执行 git add/commit/push/merge/reset/restore/clean
- ✅ 未删除旧报告及历史测试证据

---

## 9. 限制与后续

### 9.1 当前限制

1. **`bootloader.hex` 未生成**: `objcopy` 2.43.1 Windows 版在提取不存在 section 时崩溃。ELF 和 BIN 产物完整。如需 HEX 文件，需修复 `objcopy` 或使用其他工具。
2. **`test_concurrency` 未运行**: 需 POSIX pthread 支持的 GCC（如 MSYS2 posix 线程模型）。
3. **真机验证未执行**: 本阶段仅构建验证，未烧录设备。

### 9.2 后续建议

1. 真机烧录验证：使用 `main.bin` 烧录 SF32LB52 设备
2. 真机 BLE ACTION_EVENT 发送验证
3. 坐标轴方向、佩戴方向、量程饱和、陀螺仪零偏等真机验证

---

## 10. 结论

**Phase 5.2 固件构建验证: PASS**

- SF32LB52 完整固件构建成功（退出码 0）
- 所有手势识别模块（模型/特征/推理/实时管道/状态机）编译链接进入 `main.elf`
- Phase 5.1-R1 的 `g_seq_lock` 数据竞争修复已正确进入固件
- 固件产物完整：ELF (5.6 MB) + BIN (536 KB) + MAP (4.8 MB)
- Flash 占用 8.0%（588 KB / 7.3 MB），RAM 占用 14.0%（73 KB / 523 KB）
- 629 项 C 断言 + 31 项 Python 测试全部通过，无回归
- 中文路径问题通过目录 Junction 绕过，工具链路径全部 ASCII

**等待人工审核。**
