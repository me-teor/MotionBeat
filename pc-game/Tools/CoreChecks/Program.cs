using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using MotionBeat.Tests;

internal static class Program
{
    private static int Main()
    {
        int passed = 0, failed = 0;
        var cases = new List<object>();
        foreach (var test in FlowCases.All().Concat(RhythmCases.All()).Concat(LongNoteCases.All()))
        {
            try
            {
                test.Run(); passed++;
                Console.WriteLine("PASS " + test.Name);
                cases.Add(new { name = test.Name, passed = true, error = (string)null });
            }
            catch (Exception e)
            {
                failed++; Console.WriteLine("FAIL " + test.Name + " / " + e.Message);
                cases.Add(new { name = test.Name, passed = false, error = e.ToString() });
            }
        }
        // 相对 CWD 写会跟着调用者的位置跑：在仓库根目录 `dotnet run --project ...` 时
        // 会在根目录丢一个 Artifacts/。改成始终写回 pc-game/Artifacts/。
        var artifacts = Path.Combine(ProjectRoot(), "Artifacts");
        Directory.CreateDirectory(artifacts);
        File.WriteAllText(Path.Combine(artifacts, "core-checks.json"), JsonSerializer.Serialize(new
        { passed, failed, utc = DateTime.UtcNow, cases }, new JsonSerializerOptions { WriteIndented = true }));
        Console.WriteLine("Core checks: " + passed + " passed, " + failed + " failed.");
        return failed == 0 ? 0 : 1;
    }

    private static string ProjectRoot()
    {
        for (var dir = new DirectoryInfo(AppContext.BaseDirectory); dir != null; dir = dir.Parent)
            if (Directory.Exists(Path.Combine(dir.FullName, "Assets", "MotionBeat")))
                return dir.FullName;
        return Directory.GetCurrentDirectory();
    }
}
