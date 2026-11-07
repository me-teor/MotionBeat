using System;
using System.Collections.Generic;
using System.IO;

using MotionBeat.Core;

namespace MotionBeat.Game
{
    public static class ChartValidator
    {
        public static bool TryCreate(ChartSample sample, double durationMs, ISet<ActionCode> supported,
            out ChartDefinition chart, out string error)
        {
            chart = null; error = null;
            if (sample == null || sample.schemaVersion != 1) return Fail("谱面版本无效，仅支持 schemaVersion 1", out error);
            if (string.IsNullOrWhiteSpace(sample.songId) || string.IsNullOrWhiteSpace(sample.chartId) || string.IsNullOrWhiteSpace(sample.title))
                return Fail("谱面缺少 songId、chartId 或 title", out error);
            if (!Finite(durationMs) || durationMs <= 0) return Fail("音频时长无效", out error);
            if (sample.notes == null || sample.notes.Length == 0 || sample.notes.Length > 5000)
                return Fail("目标数量应在 1 至 5000 之间", out error);
            var notes = new List<ChartNote>(); var ids = new HashSet<string>(StringComparer.Ordinal);
            double previous = -1, previousEnd = -1;
            foreach (var note in sample.notes)
            {
                if (note == null || string.IsNullOrWhiteSpace(note.noteId) || !ids.Add(note.noteId))
                    return Fail("目标 ID 缺失或重复", out error);
                double target = (double)note.timeMs + sample.offsetMs;
                if (note.timeMs < 0 || target < 0 || target > durationMs || target <= previous)
                    return Fail("目标时间必须严格递增，且应用 offsetMs 后位于音频范围内", out error);
                if (!Enum.TryParse<ActionCode>(note.action, false, out var action) || (!Enum.IsDefined(typeof(ActionCode), action) || action.ToString() != note.action))
                    return Fail("未知动作码：" + note.action, out error);
                if (supported != null && !supported.Contains(action)) return Fail("当前输入不支持动作：" + action, out error);
                bool rotation = action == ActionCode.CIRCLE_CW || action == ActionCode.CIRCLE_CCW;
                if (rotation ? note.durationMs < 200 || note.durationMs > 8000 : note.durationMs != 0)
                    return Fail("旋转长音符需要 200—8000 ms 持续时间；方向音符 durationMs 必须为 0", out error);
                double end = target + note.durationMs;
                if (end > durationMs || target < previousEnd)
                    return Fail("长音符尾部超出音频范围，或与后续音符重叠", out error);
                previous = target; previousEnd = end;
                notes.Add(new ChartNote(note.noteId, target, action, note.durationMs));
            }
            chart = new ChartDefinition(sample.songId, sample.chartId, sample.title, sample.difficulty, durationMs, notes);
            return true;
        }

        public static string ResolveAudioPath(string chartDirectory, string relativeAudio)
        {
            if (string.IsNullOrWhiteSpace(relativeAudio) || Path.IsPathRooted(relativeAudio))
                throw new ArgumentException("audioFile 必须是曲目文件夹内的相对路径");
            var directory = Path.GetFullPath(chartDirectory).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            var resolved = Path.GetFullPath(Path.Combine(directory, relativeAudio));
            if (!resolved.StartsWith(directory + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("音频路径不能离开谱面所在文件夹");
            return resolved;
        }

        public static bool Finite(double value) => !double.IsNaN(value) && !double.IsInfinity(value);
        private static bool Fail(string message, out string error) { error = message; return false; }
    }
}
