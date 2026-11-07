using System;
using MotionBeat.Core;

namespace MotionBeat.Simulation
{
    /// <summary>Replaceable keyboard-practice policy. Not C's approved final algorithm.</summary>
    public sealed class ProposalScoringPolicy : IScoringPolicy
    {
        public ScoreDecision Evaluate(JudgeRequest r)
        {
            if (r == null || r.Gesture == null || r.Config == null || r.Gesture.action != r.TargetAction ||
                float.IsNaN(r.Gesture.confidence) || r.Gesture.confidence < r.Config.MinConfidence)
                return new ScoreDecision { Grade = Grade.Ignore, Reason = "动作或识别质量不合格" };
            double delta = Math.Abs(r.DeltaMs);
            if (double.IsNaN(delta) || double.IsInfinity(delta) || delta > r.Config.GoodMs)
                return new ScoreDecision { Grade = Grade.Ignore, Reason = "超出判定窗口" };
            Grade grade = delta <= r.Config.PerfectMs ? Grade.Perfect : delta <= r.Config.GreatMs ? Grade.Great : Grade.Good;
            return new ScoreDecision { Accept = true, Grade = grade, ScoreDelta = grade == Grade.Perfect ? 1000 : grade == Grade.Great ? 700 : 400 };
        }
        public ScoreDecision CreateMiss(NoteContext note) => new ScoreDecision { Accept = true, Grade = Grade.Miss, ScoreDelta = 0 };
    }
}
