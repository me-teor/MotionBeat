# Part E：谱面生成验收计划与本地记录

## 范围与责任边界

本次仅集成 Part E 音频分析、乐句/动机编排、谱面契约、C5 目标适配、示例与测试；不修改固件、BLE Bridge、Unity 游戏或 C5 评分窗口。自动化成功不代表硬件联调或玩家趣味性验收成功。

默认契约为四方向 `chart.v1`。实验六动作使用独立 schema，禁止导出到当前 C5。具体时间轴、枚举与加载层职责见 [接口说明](../../tools/beatmap/INTERFACE.md)。

## 可复现的自动验收

从仓库根目录执行：

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r tools/beatmap/requirements-test.txt
$env:PYTHONUTF8 = "1"
.venv\Scripts\python.exe -m unittest discover -s tools/beatmap -v
.venv\Scripts\python.exe -m py_compile tools/beatmap/beatmap_tool.py tools/beatmap/make_demo.py
```

仅 NumPy 的独立环境安装 `numpy>=1.26,<3`，再运行同一测试命令；完整后端与 schema 验收会显式跳过，不能将跳过记为通过。依赖范围不是锁定版本，记录环境时另运行 `python -m pip freeze`。

| 验收项 | 自动化覆盖与预期 |
|---|---|
| 谱面结构 | 非空数组；仅 time/action；四方向；有限非负、严格递增时间 |
| 实验动作隔离 | 独立六动作 schema/meta 标记；C5 拒绝圆形动作 |
| 乐句与留白 | 4 拍动机、8 拍乐句；末尾短乐句不丢尾拍；留白不新增 REST |
| 动作修复 | 相同动作最多连续 2 次，横向最多连续 4 次，间隔至少 0.14 秒 |
| 可复现性 | 固定 seed/后端/参数；合成示例与提交的 JSON 逐项一致 |
| 难度 | 固定合成案例 easy/normal/hard 事件数依次增加；不推断任意歌曲严格递增 |
| 音频后端 | PCM 8/16/24/32-bit 与双声道解码；librosa 自动 BPM；FLAC 手动 BPM |
| 输入安全 | NaN/Infinity、静音、错误类型、非法参数、输出路径冲突与覆盖输入拒绝 |
| CLI | 默认/自定义路径、无 meta、纯 JSON stdout、错误非零退出无 traceback |
| C5 转换 | 唯一整数 ID；歌曲绝对秒到 half-up 毫秒；整数边界与量化碰撞拒绝 |
| Schema | 本地 Draft 2020-12 校验四方向、六动作和 C5 输出 |

合成演示无需用户歌曲，生成命令：

```powershell
python tools/beatmap/make_demo.py --out-dir work/beatmap-demo
```

48 秒 / 120 BPM / 96 个点击节拍 / seed 7 / numpy-wav / fills 关闭；提交的 easy、normal、hard 事件数分别为 **33、45、58**。用户歌曲、虚拟环境及日志不提交仓库。

## 本地执行记录（2026-11-07，Windows，Python 3.12）

- 完整 Part E 环境：**44 项通过，0 跳过**。包括 librosa 与 JSON Schema 验收。
- NumPy-only 环境：**41 项通过，3 项显式跳过**（2 项 librosa、1 项 schema）。
- 现有 C++ 算法回归：Visual Studio 2022 / Release 构建成功，CTest **10/10 通过**。未修改算法源码。
- 现有 Python 算法默认回归：运行 **111 项，1 项显式跳过**，其余通过（未设置回放工具时，C++ 互操作测试类跳过）。
- 开启 `MOTIONBEAT_REPLAY_TOOL` 后实际运行 **114 项**，出现 **2 failures / 3 errors**：现有回放工具在中文路径下写出/打印 GBK 字节，而 Python 与溯源验证按 UTF-8 读取。失败集中于 `test_sha256_interop`；本 PR 未修改 `algorithms/`，不将此项描述为通过，需单独处理。
- C5 运行时补充检查：将导出的 normal 示例 45 条目标显式物化为 `BeatNote` 并链接当前 C++ 库；`BeatMap.valid()` 成功，45 个模拟准时动作均 Accepted/Perfect，总分 45000。这是结构/评分 smoke test，不是 JSON 加载或真实设备测试。
- 用户本地真实歌曲：librosa 自动检测约 129.20 BPM、79 拍、37.2 秒，normal 生成 33 条动作；公开谱面、meta 与 C5 导出一致，最小间隔 0.418 秒。歌曲与对应本地输出不提交，尚未人工听拍/跟跳验收。
- 以上均为本地结果，不是 GitHub CI 的运行结果。
- `.github/workflows/beatmap-tests.yml` 配置 Ubuntu/Windows × minimal/full 四组合；本地尚未推送，**远端 CI 尚未运行**。

初次额外算法验证遇到缺少 matplotlib，以及 Windows SDK 本地缓存访问限制；补足独立环境依赖/所需权限后再执行，不能把环境失败描述成产品用例通过。

## 需要设备 / 玩家参与的人工验收（尚未执行）

记录 commit、固件版本、IMU 固定方式、左右手配置、歌曲和谱面、玩家、难度及时间同步配置。

1. **加载与计时**：游戏加载顶层数组，删除 meta 后仍能加载；按歌曲播放位置计时。暂停/恢复不得跳时；真实播放的首条目标与导出的绝对毫秒对齐。
2. **动作与评分**：四方向逐项识别；错误方向、重复 event_id、过早/过晚动作按现有 C5 行为处理。圆形实验谱面必须拒绝。
3. **弱起/变速复核**：人工听拍并检查 phase、BPM、offset；自动检测不可靠时用手工参数修正。常速假设不等于支持全部变速歌曲。
4. **趣味性**：同一歌曲三档各至少一次真人试玩，记录动作规律可理解性、留白是否自然、动机重复是否枯燥、填充是否过密；收集反馈，不虚构体验结论。
5. **疲劳与安全**：站位空间、横向连串、动作幅度及疲劳感；0.14 秒仅为技术约束，不是身体动作安全保证。随时允许退出。
6. **多人/设备压力**：BLE 断连、重连、长时间运行、延迟与不同设备同步；这些需要其他模块共同验收，不能由谱面单元测试代替。

## 已知限制

- 不内置 BeatNet；段落名称和 downbeat 相位使用启发式，不能视为可靠音乐语义标签。
- C5 适配 JSON 仍需要外部加载器映射字符串并构造 BeatMap；不提供 Unity/BLE 加载与时钟同步。
- 多文件输出非事务写入；后续写出失败可能留下先前文件，应检查退出码并复核输出。
- 自动生成不能证明玩法“更好玩”；需人工听拍、跟跳和实际评分校准。
