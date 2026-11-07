using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using MotionBeat.Core;
using MotionBeat.Game;
using UnityEngine;
using UnityEngine.Networking;

namespace MotionBeat.Runtime
{
    public sealed class SongLibrary : IPreparationService, IDisposable
    {
        public sealed class Entry { public string Path, Title; }
        private readonly List<Entry> entries = new List<Entry>();
        private int generation;
        public IReadOnlyList<Entry> Entries => entries.AsReadOnly();
        public int SelectedIndex { get; private set; }
        public bool Loading { get; private set; }
        public string Error { get; private set; }
        public ChartDefinition Chart { get; private set; }
        public AudioClip Clip { get; private set; }
        public bool IsReady => !Loading && Chart != null && Clip != null && Error == null;
        public bool IsMock => false;
        public string Description => Loading ? "正在校验谱面与音频…" : Error ?? (Chart == null ? "未选择歌曲" : Chart.Title);
        public event Action Changed;

        public IEnumerator Reload(string root)
        {
            entries.Clear();
            try
            {
                if (Directory.Exists(root))
                    foreach (string path in Directory.GetFiles(root, "chart.json", SearchOption.AllDirectories))
                        entries.Add(new Entry { Path = path, Title = new DirectoryInfo(System.IO.Path.GetDirectoryName(path)).Name });
                entries.Sort((a, b) => string.CompareOrdinal(a.Path, b.Path));
            }
            catch (Exception e) { Error = e.Message; }
            if (entries.Count == 0) { Clear(); Loading = false; Error = "曲库中没有 chart.json"; Changed?.Invoke(); yield break; }
            yield return Select(Math.Min(SelectedIndex, entries.Count - 1));
        }

        public IEnumerator Select(int index)
        {
            int ticket = ++generation;
            Clear(); Loading = true; Error = null; SelectedIndex = index; Changed?.Invoke();
            ChartSample sample = null; string audioPath = null; AudioType type = AudioType.UNKNOWN;
            try
            {
                if (index < 0 || index >= entries.Count) throw new InvalidDataException("歌曲索引无效");
                string path = entries[index].Path;
                sample = JsonUtility.FromJson<ChartSample>(File.ReadAllText(path));
                if (sample == null) throw new InvalidDataException("谱面内容为空");
                audioPath = ChartValidator.ResolveAudioPath(System.IO.Path.GetDirectoryName(path), sample.audioFile);
                if (!File.Exists(audioPath)) throw new FileNotFoundException("缺少音频文件", sample.audioFile);
                using (var sha = SHA256.Create()) using (var stream = File.OpenRead(audioPath))
                {
                    string hash = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
                    if (!string.Equals(hash, sample.audioHash, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("音频 SHA256 与谱面不一致");
                }
                switch (System.IO.Path.GetExtension(audioPath).ToLowerInvariant())
                {
                    case ".wav": type = AudioType.WAV; break;
                    case ".ogg": type = AudioType.OGGVORBIS; break;
                    case ".mp3": type = AudioType.MPEG; break;
                    default: throw new InvalidDataException("支持 WAV / OGG / MP3 音频");
                }
            }
            catch (Exception e) { Error = e.Message; }
            if (Error != null) { Loading = false; Changed?.Invoke(); yield break; }
            using (var request = UnityWebRequestMultimedia.GetAudioClip(new Uri(audioPath).AbsoluteUri, type))
            {
                yield return request.SendWebRequest();
                if (ticket != generation) yield break;
                try
                {
                    if (request.result != UnityWebRequest.Result.Success) throw new InvalidDataException(request.error);
                    var clip = DownloadHandlerAudioClip.GetContent(request);
                    if (clip == null) throw new InvalidDataException("音频解码失败");
                    Clip = clip;
                    if (!ChartValidator.TryCreate(sample, clip.length * 1000.0,
                        new HashSet<ActionCode> { ActionCode.UP, ActionCode.DOWN, ActionCode.LEFT, ActionCode.RIGHT, ActionCode.CIRCLE_CW, ActionCode.CIRCLE_CCW },
                        out var chart, out var error)) throw new InvalidDataException(error);
                    Chart = chart; entries[index].Title = chart.Title;
                }
                catch (Exception e) { Clear(); Error = e.Message; }
            }
            Loading = false; Changed?.Invoke();
        }
        private void Clear() { Chart = null; if (Clip != null) UnityEngine.Object.Destroy(Clip); Clip = null; }
        public void Dispose() { generation++; Clear(); Changed = null; }
    }
}
