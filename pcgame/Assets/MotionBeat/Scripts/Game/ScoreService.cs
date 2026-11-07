using System;
using System.Collections.Generic;
using MotionBeat.Core;

namespace MotionBeat.Game
{
    public static class ScoreService
    {
        public static IReadOnlyList<RankedScore> Rank(IEnumerable<PlayerScoreSnapshot> players, bool eligible = true)
        {
            var list = new List<PlayerScoreSnapshot>(players);
            list.Sort((a, b) =>
            {
                int c = a.Dnf.CompareTo(b.Dnf); if (c != 0) return c;
                c = b.Score.CompareTo(a.Score); if (c != 0) return c;
                c = b.Perfect.CompareTo(a.Perfect); if (c != 0) return c;
                c = b.MaxCombo.CompareTo(a.MaxCombo); if (c != 0) return c;
                return string.Compare(a.PlayerId, b.PlayerId, StringComparison.Ordinal);
            });
            var result = new List<RankedScore>(); int previousRank = 0;
            PlayerScoreSnapshot previous = null;
            for (int i = 0; i < list.Count; i++)
            {
                var p = list[i]; int? rank = null;
                if (eligible && !p.Dnf)
                {
                    bool tied = previous != null && !previous.Dnf && p.Score == previous.Score &&
                        p.Perfect == previous.Perfect && p.MaxCombo == previous.MaxCombo;
                    previousRank = tied ? previousRank : i + 1; rank = previousRank;
                }
                result.Add(new RankedScore(rank, p)); previous = p;
            }
            return result.AsReadOnly();
        }
    }
}
