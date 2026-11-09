# algorithms

动作分割 → 手势识别 → 节奏评分的实现，以及配套的采集/标注/评测工具链。

## 两份实现，别搞混

| 位置 | 语言 | 状态 |
| --- | --- | --- |
| `cpp/` | C++17 | **唯一的算法实现**：预处理、分割、特征、分类、判定、回放、评测 |
| `src/motionbeat_algorithms/` | Python | 空壳（各模块 0 字节），当前无任何代码引用；Python 侧只承担工具链 |

也就是说 `pytest algorithms/tests` 通过 458 项 **不代表算法有测试覆盖**——那 458 项测的是
`tools/` 下的适配器、标注契约、数据集清单、坐标配置与 SHA-256 比对；算法本身的覆盖在
`cpp/tests/`（10 个 ctest 目标）。

## 构建与测试

```bash
# C++ 核心
cmake -S cpp -B ../build -DCMAKE_BUILD_TYPE=Release
cmake --build ../build -j
ctest --test-dir ../build --output-on-failure

# Python 工具链（需要先构建 replay_tool）
pip install -e ".[test]"
MOTIONBEAT_REPLAY_TOOL="$(cd .. && pwd)/build/replay_tool" pytest tests -q
```

## 工具链入口

| 脚本 | 用途 |
| --- | --- |
| `tools/dc_offline_adapter.py` | 把 D 组 TCP 录制的 `d_tcp_v1` 流转成标准 CSV + manifest |
| `tools/validate_ground_truth.py` | 校验真实采集标注（时间单调、标签取值域、切分为 test 时校验 SHA-256） |
| `tools/run_validated_evaluation.py` | 端到端：适配 → 导出标注 → 调 `replay_tool` → 产出指标与 provenance |
| `tools/annotate.py` | 交互式标注（需要 matplotlib） |
| `tools/dataset_manifest.py` | 数据集清单创建/校验 |
| `tools/coordinate_config.py` | 坐标系配置的解析与校验 |
| `tools/gyro_bias_estimator.py`、`startup_warmup_filter.py` | 陀螺零偏与启动暖机的离线标定 |

标准数据契约见 `data/README.md` 与 `cpp/docs/C7.4.6-S-interface-summary.md`。

## 已知缺口

- 判定窗口只有 C++ 侧一份（`cpp/include/motionbeat/rhythm_judge.hpp`，120/220/350 ms），
  Unity 侧是另一份（50/100/180 ms），没有共享参数源；`configs/default.yaml` 仍是空文件。
- `cpp/include/motionbeat/calibration.hpp` 与 `cpp/src/calibration.cpp` 是空文件（未实现）。
