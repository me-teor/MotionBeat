using System;
using System.Collections.Generic;
using MotionBeat.Core;

namespace MotionBeat.Game
{
    /// <summary>One immutable chart, independent per-player targets, one commit per note.</summary>
    public sealed class RhythmSession
    {
        private sealed class Player
        {
            public string Id, Name;
            public bool Dnf;
            public bool[] Resolved;
            public bool[] Failed;
            public int ExpiryCursor, Score, Combo, MaxCombo, Perfect, Great, Good, Miss;
            public JudgmentResult Last;
            public int HoldIndex = -1;
            public bool Held, AwaitResume;
            public double ResumeDeadline = double.NaN, StartDelta;
            public ScoreDecision StartDecision;
        }
        private readonly Dictionary<string, Player> players = new Dictionary<string, Player>(StringComparer.Ordinal);
        private readonly HashSet<string> gestures = new HashSet<string>(StringComparer.Ordinal);
        private readonly IScoringPolicy policy;
        private double lastSongMs;
        private readonly List<string> playerIds = new List<string>();
        public IReadOnlyList<string> PlayerIds => playerIds.AsReadOnly();
        public const int ResumeHoldGraceMs = 300;
        public ChartDefinition Chart { get; }
        public ScoreConfig Config { get; }
        public string RoundId { get; }
        public int PhaseId { get; private set; }
        public bool Accepting { get; private set; } = true;
        public RhythmResult Result { get; private set; }
        public event Action<JudgmentResult> Judged;
        public double EndTimeMs => Math.Max(Chart.DurationMs,
            Chart.Notes[Chart.Notes.Count - 1].EndMs + Config.GoodMs + Config.LateAllowanceMs) + 5;

        public RhythmSession(ChartDefinition chart, string roundId, int phaseId,
            IEnumerable<RoundParticipant> participants, IScoringPolicy policy, ScoreConfig config)
        {
            Chart = chart ?? throw new ArgumentNullException(nameof(chart));
            if (chart.Notes.Count == 0 || string.IsNullOrWhiteSpace(roundId)) throw new ArgumentException("Invalid round.");
            RoundId = roundId; PhaseId = phaseId; this.policy = policy ?? throw new ArgumentNullException(nameof(policy));
            Config = config ?? throw new ArgumentNullException(nameof(config));
            foreach (var p in participants)
            {
                playerIds.Add(p.PlayerId);
                players.Add(p.PlayerId, new Player { Id = p.PlayerId, Name = p.DisplayName, Dnf = !p.Active,
                    Resolved = new bool[chart.Notes.Count], Failed = new bool[chart.Notes.Count] });
            }
        }

        public void Pause(double songMs = double.NaN)
        {
            if (ChartValidator.Finite(songMs)) lastSongMs = songMs;
            Accepting = false;
            foreach (var p in players.Values) if (p.HoldIndex >= 0)
            { p.Held = false; p.AwaitResume = true; p.ResumeDeadline = double.NaN; }
        }
        public void Resume(int phaseId, double songMs = double.NaN)
        {
            if (Result != null) return;
            if (ChartValidator.Finite(songMs)) lastSongMs = songMs;
            PhaseId = phaseId; Accepting = true;
            foreach (var p in players.Values) if (p.AwaitResume) p.ResumeDeadline = lastSongMs + ResumeHoldGraceMs;
        }
        public void ApplyParticipants(IEnumerable<RoundParticipant> participants)
        {
            if (Result != null) return;
            foreach (var p in participants) if (players.TryGetValue(p.PlayerId, out var player) && !p.Active)
            { player.Dnf = true; player.HoldIndex = -1; player.Held = false; }
        }

        public NotePlayState NoteState(string playerId, int index)
        {
            if (index < 0 || index >= Chart.Notes.Count || !players.TryGetValue(playerId ?? "", out var p)) return NotePlayState.Inactive;
            if (p.Resolved[index]) return p.Failed[index] ? NotePlayState.Miss : NotePlayState.Hit;
            if (p.Dnf) return NotePlayState.Inactive;
            return p.HoldIndex == index ? NotePlayState.Holding : NotePlayState.Pending;
        }

        public GestureDisposition SetHoldState(PlayerContext context, ActionCode action, bool pressed, double songMs)
        {
            if (Result != null || !Accepting) return GestureDisposition.Paused;
            if (context == null || !ChartValidator.Finite(songMs) || songMs < 0) return GestureDisposition.Invalid;
            if (context.RoundId != RoundId || context.PhaseId != PhaseId) return GestureDisposition.StaleContext;
            if (!players.TryGetValue(context.PlayerId ?? "", out var p) || p.Dnf) return GestureDisposition.InactivePlayer;
            if (p.HoldIndex < 0 || Chart.Notes[p.HoldIndex].Action != action) return GestureDisposition.NoMatch;
            if (songMs < lastSongMs - .001) return GestureDisposition.Invalid;
            lastSongMs = Math.Max(lastSongMs, songMs);
            var note = Chart.Notes[p.HoldIndex];
            if (p.AwaitResume)
            {
                if (double.IsNaN(p.ResumeDeadline)) p.ResumeDeadline = songMs + ResumeHoldGraceMs;
                if (songMs > p.ResumeDeadline) { CommitMiss(p, p.HoldIndex, songMs); return GestureDisposition.HoldBroken; }
                if (!pressed) return GestureDisposition.Holding;
                p.AwaitResume = false; p.Held = true;
            }
            if (!pressed)
            {
                if (p.Held && songMs >= note.EndMs) { CompleteHold(p, songMs); return GestureDisposition.Hit; }
                CommitMiss(p, p.HoldIndex, songMs); return GestureDisposition.HoldBroken;
            }
            p.Held = true;
            if (songMs >= note.EndMs) { CompleteHold(p, songMs); return GestureDisposition.Hit; }
            return GestureDisposition.Holding;
        }

        private void CompleteHold(Player p, double songMs) => Commit(p, p.HoldIndex, p.StartDecision, p.StartDelta, songMs);
        private void CommitMiss(Player p, int index, double songMs)
        {
            var miss = policy.CreateMiss(new NoteContext { Player = new PlayerContext(p.Id, RoundId, PhaseId), NoteId = Chart.Notes[index].Id, Config = Config });
            if (miss == null || !miss.Accept || miss.Grade != Grade.Miss || miss.ScoreDelta != 0)
                throw new InvalidOperationException("Scoring policy returned an invalid Miss.");
            Commit(p, index, miss, double.NaN, songMs);
        }

        public GestureDisposition Submit(GestureEvent gesture, double receivedSongMs)
        {
            if (Result != null || !Accepting) return GestureDisposition.Paused;
            if (gesture == null || string.IsNullOrWhiteSpace(gesture.gestureId) ||
                !ChartValidator.Finite(gesture.eventSongTimeMs) || !ChartValidator.Finite(receivedSongMs) ||
                float.IsNaN(gesture.confidence) || float.IsInfinity(gesture.confidence) || gesture.confidence < 0 || gesture.confidence > 1 ||
                gesture.eventSongTimeMs < 0 || gesture.eventSongTimeMs > receivedSongMs + 1)
                return GestureDisposition.Invalid;
            if (gesture.roundId != RoundId || gesture.phaseId != PhaseId) return GestureDisposition.StaleContext;
            if (!players.TryGetValue(gesture.playerId ?? "", out var player) || player.Dnf) return GestureDisposition.InactivePlayer;
            string key = gesture.playerId + ":" + gesture.gestureId;
            if (gestures.Contains(key)) return GestureDisposition.Duplicate;
            if (gestures.Count >= 32768) return GestureDisposition.Invalid;
            gestures.Add(key);
            if (receivedSongMs - gesture.eventSongTimeMs > Config.LateAllowanceMs) return GestureDisposition.Late;
            if (gesture.confidence < Config.MinConfidence) return GestureDisposition.LowConfidence;
            lastSongMs = Math.Max(lastSongMs, receivedSongMs);
            if (player.HoldIndex >= 0)
            {
                if (!player.AwaitResume && player.Held && receivedSongMs >= Chart.Notes[player.HoldIndex].EndMs)
                    CompleteHold(player, receivedSongMs);
                else return GestureDisposition.NoMatch;
            }
            int selected = -1; double nearest = double.MaxValue;
            for (int i = 0; i < Chart.Notes.Count; i++)
            {
                var note = Chart.Notes[i];
                if (note.TargetMs > gesture.eventSongTimeMs + Config.GoodMs) break;
                if (player.Resolved[i] || note.Action != gesture.action) continue;
                double delta = Math.Abs(gesture.eventSongTimeMs - note.TargetMs);
                if (delta <= Config.GoodMs && delta < nearest) { nearest = delta; selected = i; }
            }
            if (selected < 0) return GestureDisposition.NoMatch;
            var target = Chart.Notes[selected];
            var request = new JudgeRequest { Context = new PlayerContext(player.Id, RoundId, PhaseId), NoteId = target.Id,
                TargetAction = target.Action, Gesture = gesture, DeltaMs = gesture.eventSongTimeMs - target.TargetMs, Config = Config };
            var decision = policy.Evaluate(request);
            if (decision == null || !decision.Accept || decision.ScoreDelta < 0 ||
                (decision.Grade != Grade.Perfect && decision.Grade != Grade.Great && decision.Grade != Grade.Good)) return GestureDisposition.NoMatch;
            if (target.IsHold)
            {
                player.HoldIndex = selected; player.Held = true; player.AwaitResume = false;
                player.StartDecision = new ScoreDecision { Accept = decision.Accept, Grade = decision.Grade, ScoreDelta = decision.ScoreDelta, Reason = decision.Reason };
                player.StartDelta = request.DeltaMs;
                return GestureDisposition.Holding;
            }
            Commit(player, selected, decision, request.DeltaMs, receivedSongMs);
            return GestureDisposition.Hit;
        }

        public void Advance(double songMs)
        {
            if (Result != null || !Accepting || !ChartValidator.Finite(songMs)) return;
            lastSongMs = Math.Max(lastSongMs, songMs);
            foreach (var player in players.Values)
            {
                if (player.Dnf) continue;
                if (player.HoldIndex >= 0)
                {
                    if (player.AwaitResume)
                    {
                        if (double.IsNaN(player.ResumeDeadline)) player.ResumeDeadline = songMs + ResumeHoldGraceMs;
                        if (songMs > player.ResumeDeadline) CommitMiss(player, player.HoldIndex, songMs);
                    }
                    else if (player.Held && songMs >= Chart.Notes[player.HoldIndex].EndMs) CompleteHold(player, songMs);
                }
                while (player.ExpiryCursor < Chart.Notes.Count)
                {
                    int index = player.ExpiryCursor; var note = Chart.Notes[index];
                    if (songMs <= note.TargetMs + Config.GoodMs + Config.LateAllowanceMs) break;
                    player.ExpiryCursor++;
                    if (player.Resolved[index] || player.HoldIndex == index) continue;
                    CommitMiss(player, index, songMs);
                }
            }
        }

        private void Commit(Player p, int index, ScoreDecision decision, double delta, double at)
        {
            if (p.Resolved[index]) return;
            p.Resolved[index] = true;
            p.Failed[index] = decision.Grade == Grade.Miss;
            if (p.HoldIndex == index) { p.HoldIndex = -1; p.Held = false; p.AwaitResume = false; p.StartDecision = null; }
            if (decision.Grade == Grade.Miss) { p.Miss++; p.Combo = 0; }
            else
            {
                p.Score += decision.ScoreDelta; p.Combo++; p.MaxCombo = Math.Max(p.MaxCombo, p.Combo);
                if (decision.Grade == Grade.Perfect) p.Perfect++;
                else if (decision.Grade == Grade.Great) p.Great++;
                else p.Good++;
            }
            p.Last = new JudgmentResult(p.Id, Chart.Notes[index].Id, decision.Grade, decision.ScoreDelta, delta, at);
            Judged?.Invoke(p.Last);
        }

        public IReadOnlyList<PlayerScoreSnapshot> Scores()
        {
            if (Result != null)
            {
                var frozen = new List<PlayerScoreSnapshot>(); foreach (var r in Result.Rankings) frozen.Add(r.Player);
                return frozen.AsReadOnly();
            }
            var result = new List<PlayerScoreSnapshot>();
            foreach (var p in players.Values) result.Add(new PlayerScoreSnapshot(p.Id, p.Name, p.Score, p.Combo, p.MaxCombo,
                p.Perfect, p.Great, p.Good, p.Miss, p.Dnf, 100.0 * p.Score / (Chart.Notes.Count * 1000), p.Last));
            return result.AsReadOnly();
        }
        public IReadOnlyList<RankedScore> Rankings() => Result?.Rankings ?? ScoreService.Rank(Scores());
        public RhythmResult Finish(RoundOutcome outcome)
        {
            if (Result != null) return Result;
            Accepting = false;
            foreach (var p in players.Values) { p.HoldIndex = -1; p.Held = false; }
            var ranking = ScoreService.Rank(Scores(), outcome == RoundOutcome.Completed);
            Result = new RhythmResult(RoundId, Chart.ChartId, Config.Version, outcome, ranking);
            return Result;
        }
    }
}
