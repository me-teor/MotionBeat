using System;
using System.Collections.Generic;

namespace MotionBeat.Core
{
    public sealed class ChartNote
    {
        public string Id { get; }
        public double TargetMs { get; }
        public ActionCode Action { get; }
        public int DurationMs { get; }
        public double EndMs => TargetMs + DurationMs;
        public bool IsHold => DurationMs > 0;
        public ChartNote(string id, double targetMs, ActionCode action, int durationMs = 0)
        { Id = id; TargetMs = targetMs; Action = action; DurationMs = durationMs; }
    }

    public sealed class ChartDefinition
    {
        public string SongId { get; }
        public string ChartId { get; }
        public string Title { get; }
        public string Difficulty { get; }
        public double DurationMs { get; }
        public IReadOnlyList<ChartNote> Notes { get; }
        public ChartDefinition(string songId, string chartId, string title, string difficulty,
            double durationMs, IEnumerable<ChartNote> notes)
        {
            SongId = songId; ChartId = chartId; Title = title; Difficulty = difficulty; DurationMs = durationMs;
            Notes = new List<ChartNote>(notes).AsReadOnly();
        }
    }

    public sealed class JudgmentResult
    {
        public string PlayerId { get; }
        public string NoteId { get; }
        public Grade Grade { get; }
        public int ScoreDelta { get; }
        public double DeltaMs { get; }
        public double AtSongMs { get; }
        public JudgmentResult(string playerId, string noteId, Grade grade, int scoreDelta, double deltaMs, double atSongMs)
        { PlayerId = playerId; NoteId = noteId; Grade = grade; ScoreDelta = scoreDelta; DeltaMs = deltaMs; AtSongMs = atSongMs; }
    }

    public sealed class PlayerScoreSnapshot
    {
        public string PlayerId { get; }
        public string DisplayName { get; }
        public int Score { get; }
        public int Combo { get; }
        public int MaxCombo { get; }
        public int Perfect { get; }
        public int Great { get; }
        public int Good { get; }
        public int Miss { get; }
        public bool Dnf { get; }
        public double Accuracy { get; }
        public JudgmentResult LastJudgment { get; }
        public PlayerScoreSnapshot(string playerId, string name, int score, int combo, int maxCombo,
            int perfect, int great, int good, int miss, bool dnf, double accuracy, JudgmentResult last)
        {
            PlayerId = playerId; DisplayName = name; Score = score; Combo = combo; MaxCombo = maxCombo;
            Perfect = perfect; Great = great; Good = good; Miss = miss; Dnf = dnf; Accuracy = accuracy; LastJudgment = last;
        }
    }

    public sealed class RankedScore
    {
        public int? Rank { get; }
        public PlayerScoreSnapshot Player { get; }
        public RankedScore(int? rank, PlayerScoreSnapshot player) { Rank = rank; Player = player; }
    }

    public sealed class RhythmResult
    {
        public string RoundId { get; }
        public string ChartId { get; }
        public string ScoreConfigVersion { get; }
        public RoundOutcome Outcome { get; }
        public IReadOnlyList<RankedScore> Rankings { get; }
        public RhythmResult(string roundId, string chartId, string version, RoundOutcome outcome, IEnumerable<RankedScore> rankings)
        { RoundId = roundId; ChartId = chartId; ScoreConfigVersion = version; Outcome = outcome; Rankings = new List<RankedScore>(rankings).AsReadOnly(); }
    }

    public enum GestureDisposition { Hit, NoMatch, LowConfidence, Duplicate, StaleContext, InactivePlayer, Paused, Late, Invalid, Holding, HoldBroken }
    public enum NotePlayState { Pending, Holding, Hit, Miss, Inactive }
}
