# 合成谱面示例

这些 JSON 来自 `tools/beatmap/make_demo.py`：48 秒、120 BPM 的纯合成点击信号，点击强度随段落变化。不是用户歌曲，也不是人工确认的音乐结构标签。

从仓库根目录重建音频和谱面：

```powershell
python tools/beatmap/make_demo.py --out-dir work/beatmap-demo
```

固定 NumPy WAV 后端、BPM 120、seed 7、downbeat phase 0、无半拍填充。当前示例 easy / normal / hard 为 33 / 45 / 58 个动作。

- `click_120bpm.<difficulty>.json`：默认四方向公开谱面。
- `click_120bpm.normal.meta.json`：normal 的可选编排信息。
- `click_120bpm.normal.c5.json`：normal 的 C5 字段适配数据，仍需要外部加载器。

测试会重新合成并逐文件检查 JSON 一致性。WAV 和 CSV 不提交到仓库，可以用上述命令生成。播放对应合成 WAV 才能检查示例时间轴；不要将这份谱面套到其他音乐上。
