# Part E：乐句式音乐谱面生成器

版本 `2.1.0`。在原有 Part E v2 编排实现上，增加仓库兼容配置、严格校验、C5 适配数据与可复现测试。

## 1. 编排方法

- 音频分析取得 BPM、节拍时刻、onset 强度及 RMS。
- 默认以 4 拍为小节、8 拍为乐句，选取可重复、可镜像的动作动机。
- 用相对能量与位置启发式划分前奏、主歌、推进、副歌、间歇、终段、尾声。
- 根据难度筛选动机位置；留白不写入公开 JSON，不新增 `REST` / `HOLD` 动作。
- `--fills` 显式开启后，只在推进/终段加入有限半拍填充。
- 最后限制连续横向动作不超过 4 个、同动作连续不超过 2 个、事件间隔至少 0.14 秒。
- 不足 8 拍的末尾保留为独立短乐句，不将其合并成 9–11 拍再遗漏尾拍。

这些约束提供可解释的编排基础，不意味着玩家已经觉得好玩，也不意味着 0.14 秒适合所有身体动作。趣味性与疲劳度仍要真人跟跳验证。

## 2. 安装

推荐 Python 3.10+；完整后端与测试依赖均在独立文件中：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r tools/beatmap/requirements-test.txt
.venv\Scripts\python.exe -m unittest discover -s tools/beatmap -v
```

只使用 PCM WAV 保底路径时，仅需 NumPy：

```powershell
python -m pip install "numpy>=1.26,<3"
python tools/beatmap/beatmap_tool.py music.wav --backend numpy-wav
```

完整依赖用版本范围约束兼容性，不冒充锁定文件。同一输入的可复现性还依赖后端、依赖版本、参数及 seed；审计时请记录 `python -m pip freeze`。

## 3. 命令示例

以下命令都从仓库根目录运行。路径有空格时用引号包围：

```powershell
# 无版权音乐的合成示例：48 秒、120 BPM、变化的点击强度
python tools/beatmap/make_demo.py --out-dir work/beatmap-demo

# 固定后端，便于跨环境复核
python tools/beatmap/beatmap_tool.py work/beatmap-demo/click_120bpm.wav --backend numpy-wav --bpm 120 --seed 7

# 正式 WAV / FLAC / MP3 分析；格式支持还取决于系统解码后端
python tools/beatmap/beatmap_tool.py "assets/music/my song.flac" --backend librosa

# easy / normal / hard；按需开启局部填充
python tools/beatmap/beatmap_tool.py music.wav --difficulty easy
python tools/beatmap/beatmap_tool.py music.wav --difficulty hard --fills --csv

# 手动修正节奏及第 1 拍相位，整体时间偏移以秒计
python tools/beatmap/beatmap_tool.py music.wav --bpm 128 --downbeat-phase 2 --offset -0.05

# 自定义输出与 C5 适配数据（仅四方向）
python tools/beatmap/beatmap_tool.py music.wav --out assets/beatmaps/stage1.json --c5-out stage1.c5.json --csv stage1.csv

# 标准输出只有 JSON；分析日志写入 stderr，不产生文件
python tools/beatmap/beatmap_tool.py music.wav --print

# 只写公开谱面，不写 meta；不会删除已有 meta 文件
python tools/beatmap/beatmap_tool.py music.wav --no-meta

# 实验六动作配置：当前 C5 不支持，禁止与 --c5-out 同用
python tools/beatmap/beatmap_tool.py music.wav --action-profile extended
```

### 参数边界

- `--backend auto`：尝试 librosa；只有缺失依赖且输入为 WAV 才退回 NumPy。解码等运行错误不会被静默隐藏。
- `--backend numpy-wav`：仅支持未压缩 PCM WAV（8/16/24/32-bit，支持多声道均值转单声道）。
- `--bpm`：20–400 的有限数值；自动估计不使用该参数。
- `--sr`：8000–96000 的整数，默认 22050。
- `--offset`：有限秒数；偏移后超出歌曲范围的节拍被裁掉，不足两个节拍则报错。
- 静音、缺失音频、非法 JSON 类型、NaN/Infinity、重复或逆序时间会被拒绝。
- 输出路径不能重合、不能覆盖输入音频；写出错误返回非零状态，不显示 Python traceback。
- 多文件输出不是事务写入：后续文件写入失败时，之前成功写出的文件可能仍然存在，应检查退出码。

## 4. 文件与输出位置

| 文件 | 作用 |
|---|---|
| `beatmap_tool.py` | 音频分析、动机编排、校验、CLI、C5 适配 |
| `make_demo.py` | 生成合成 WAV、三档谱面及 normal 的辅助文件 |
| `chart.schema.json` | 默认四方向 `chart.v1` |
| `chart.extended.schema.json` | 实验六动作 `chart.extended.v1` |
| `c5.schema.json` | C5 目标适配 JSON |
| `test_*.py` | 核心、输入、CLI、音频后端及对接测试 |

路径相对于**当前工作目录**，不是相对于工具目录：

- 默认：`charts/song.json`、`charts/song.meta.json`。
- `--out stage1.json`：`charts/stage1.json`。
- `--meta-out meta.json` / `--c5-out targets.json` 裸文件名：放在公开谱面旁边。
- `--csv`：`csv/<公开谱面名>.csv`；`--csv edits.csv`：`csv/edits.csv`。
- 包含目录的路径按给定路径处理；输出会创建父目录。默认输出会覆盖已有同名文件，批量生成时应指定独立文件名。

公开 JSON 仅含歌曲绝对秒数与动作。可选 meta 单独保存来源、配置、分析后端、乐句、段落、事件动机及质量指标；meta 与谱面逐条对齐。

默认配置将 `CIRCLE_CW` 动机位置映射为 `UP`、`CIRCLE_CCW` 映射为 `DOWN`，再做连续动作修复。meta 的 `original_action` 保留映射前动作；公开谱面及 `event_meta.action` 才是最终目标。这是兼容编排策略，不是声称设备已能识别圆形动作。

## 5. 测试与边界

```powershell
python -m unittest discover -s tools/beatmap -v
python -m py_compile tools/beatmap/beatmap_tool.py tools/beatmap/make_demo.py
```

未安装 librosa / jsonschema 时，相关完整后端验收用例会显式 skip，其余测试继续执行。完整验收安装 `requirements-test.txt` 后执行，不应把 skip 当作通过。

- 不内置 BeatNet/downbeat 模型；相位估计不是可靠音乐小节标签。
- 段落标签是启发式，不是音乐语义识别；短歌曲可能没有完整段落层次。
- 8 拍乐句从估计的第 1 拍开始，之前的弱起节拍可能不出动作；不足 4 拍时从第 0 拍开始。
- 评分 timing window、BLE 时钟同步、IMU 识别、多人房间及排行榜未修改。
- C5 适配 JSON 不是现成 C++ JSON 加载器；详见 `INTERFACE.md`。
- 仓库示例只提交合成音频对应的 JSON，不提交用户歌曲、密码、Token、虚拟环境或测试日志。
