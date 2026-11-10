using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using MotionBeat.Core;
using MotionBeat.Game;
using NUnit.Framework;
using UnityEngine;

namespace MotionBeat.Tests
{
    // 校验 StreamingAssets/Songs 下每一份随包谱面：能被 ChartValidator 接受，
    // 且 audioHash 与同目录 music.wav 一致。新增曲目时这条会自动覆盖到。
    public sealed class ChartAssetTests
    {
        private static readonly HashSet<ActionCode> Supported = new HashSet<ActionCode>
        {
            ActionCode.UP, ActionCode.DOWN, ActionCode.LEFT, ActionCode.RIGHT,
            ActionCode.CIRCLE_CW, ActionCode.CIRCLE_CCW
        };

        private static string SongsRoot => Path.Combine(Application.streamingAssetsPath, "Songs");

        [Test]
        public void EveryShippedChartPassesValidation()
        {
            var root = SongsRoot;
            Assert.That(Directory.Exists(root), Is.True, "缺少 StreamingAssets/Songs");
            var charts = 0;
            foreach (var dir in Directory.GetDirectories(root))
            {
                var chartPath = Path.Combine(dir, "chart.json");
                if (!File.Exists(chartPath)) continue;
                charts++;
                var sample = JsonUtility.FromJson<ChartSample>(File.ReadAllText(chartPath));
                Assert.That(sample, Is.Not.Null, chartPath);

                var audio = Path.Combine(dir, sample.audioFile);
                Assert.That(File.Exists(audio), Is.True, $"{dir} 缺少 {sample.audioFile}");

                var durationMs = WavDurationMs(audio);
                Assert.That(durationMs, Is.GreaterThan(0), $"{audio} 读取时长失败");

                Assert.That(ChartValidator.TryCreate(sample, durationMs, Supported, out _, out var error),
                    Is.True, $"{chartPath}: {error}");

                Assert.That(sample.audioHash, Is.EqualTo(Sha256(audio)),
                    $"{chartPath} 的 audioHash 与实际音频不一致");
            }
            Assert.That(charts, Is.GreaterThanOrEqualTo(2), "随包谱面数量异常");
        }

        private static double WavDurationMs(string path)
        {
            using var stream = File.OpenRead(path);
            using var reader = new BinaryReader(stream);
            if (new string(reader.ReadChars(4)) != "RIFF") return 0;
            reader.ReadUInt32();
            if (new string(reader.ReadChars(4)) != "WAVE") return 0;
            var rate = 0;
            var channels = 0;
            var bits = 0;
            while (stream.Position + 8 <= stream.Length)
            {
                var id = new string(reader.ReadChars(4));
                var size = reader.ReadUInt32();
                if (id == "fmt ")
                {
                    reader.ReadUInt16();            // audio format
                    channels = reader.ReadUInt16();
                    rate = (int)reader.ReadUInt32();
                    reader.ReadUInt32();            // byte rate
                    reader.ReadUInt16();            // block align
                    bits = reader.ReadUInt16();
                    stream.Seek(size - 16, SeekOrigin.Current);
                }
                else if (id == "data")
                {
                    if (rate <= 0 || channels <= 0 || bits <= 0) return 0;
                    var frames = size / (channels * (bits / 8));
                    return frames * 1000.0 / rate;
                }
                else
                {
                    stream.Seek(size, SeekOrigin.Current);
                }
            }
            return 0;
        }

        private static string Sha256(string path)
        {
            using var sha = SHA256.Create();
            using var stream = File.OpenRead(path);
            var hash = sha.ComputeHash(stream);
            var text = new StringBuilder(hash.Length * 2);
            foreach (var b in hash) text.Append(b.ToString("x2"));
            return text.ToString();
        }
    }
}
