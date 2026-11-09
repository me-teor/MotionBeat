using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;

namespace MotionBeat.Core
{
    public enum GameState { Idle, Lobby, Ready, Playing, Pause, Result, Error }
    public enum CommandType
    {
        Initialize, SetReady, Start, CompletePreparation, CancelPreparation,
        Pause, Resume, Leave, SongFinished, EndRound, ReturnToLobby,
        ServiceFault, Recover, Shutdown
    }
    public enum CommandSource { Host, Player, System }
    public enum AckCode
    {
        Accepted, InvalidCommand, InvalidState, Forbidden, UnknownPlayer,
        NotReady, ResourcesUnavailable, StaleRound, CommandConflict, CapacityReached
    }
    public enum RoundOutcome { None, Completed, Aborted }
    public enum ActionCode { UP, DOWN, LEFT, RIGHT, UP_LEFT, UP_RIGHT, DOWN_LEFT, DOWN_RIGHT, CIRCLE_CW, CIRCLE_CCW }
    public enum Grade { Perfect, Great, Good, Miss, Ignore }

    public sealed class ControlCommand
    {
        public string CommandId { get; }
        public CommandType Type { get; }
        public CommandSource Source { get; }
        public GameState ExpectedState { get; }
        public string PlayerId { get; }
        public string ConnectionSessionId { get; }
        public string RoundId { get; }
        public bool Ready { get; }
        public string Reason { get; }

        public ControlCommand(string commandId, CommandType type, CommandSource source,
            GameState expectedState, string playerId = null, string connectionSessionId = null,
            string roundId = null, bool ready = false, string reason = null)
        {
            CommandId = commandId; Type = type; Source = source; ExpectedState = expectedState;
            PlayerId = playerId; ConnectionSessionId = connectionSessionId;
            RoundId = roundId; Ready = ready; Reason = reason;
        }

        public bool SamePayload(ControlCommand other) => other != null && Type == other.Type &&
            Source == other.Source && ExpectedState == other.ExpectedState && PlayerId == other.PlayerId &&
            ConnectionSessionId == other.ConnectionSessionId && RoundId == other.RoundId &&
            Ready == other.Ready && Reason == other.Reason;
    }

    public sealed class CommandAck
    {
        public string CommandId { get; }
        public bool Accepted => Code == AckCode.Accepted;
        public AckCode Code { get; }
        public GameState State { get; }
        public string Message { get; }
        public bool IsReplay { get; }

        public CommandAck(string commandId, AckCode code, GameState state, string message, bool replay = false)
        { CommandId = commandId; Code = code; State = state; Message = message; IsReplay = replay; }
        public CommandAck Replay() => new CommandAck(CommandId, Code, State, Message, true);
    }

    public sealed class PlayerSnapshot
    {
        public string PlayerId { get; }
        public string DeviceId { get; }
        public string DisplayName { get; }
        public string ConnectionSessionId { get; }
        public bool Connected { get; }
        public bool Ready { get; }
        public PlayerSnapshot(string playerId, string deviceId, string displayName, string sessionId,
            bool connected, bool ready)
        {
            PlayerId = playerId; DeviceId = deviceId; DisplayName = displayName;
            ConnectionSessionId = sessionId; Connected = connected; Ready = ready;
        }
    }

    public sealed class RoomSnapshot
    {
        public int Revision { get; }
        public IReadOnlyList<PlayerSnapshot> Players { get; }
        public RoomSnapshot(int revision, IEnumerable<PlayerSnapshot> players)
        { Revision = revision; Players = new List<PlayerSnapshot>(players).AsReadOnly(); }
        public PlayerSnapshot Find(string playerId)
        {
            foreach (var p in Players) if (p.PlayerId == playerId) return p;
            return null;
        }
    }

    public sealed class RoundParticipant
    {
        public string PlayerId { get; }
        public string DisplayName { get; }
        public bool Active { get; private set; }
        public RoundParticipant(string playerId, string displayName)
        { PlayerId = playerId; DisplayName = displayName; Active = true; }
        public RoundParticipant Copy() => new RoundParticipant(PlayerId, DisplayName) { Active = Active };
        public void MarkInactive() { Active = false; }
    }

    public sealed class SessionSnapshot
    {
        public GameState State { get; }
        public string RoundId { get; }
        public int PhaseId { get; }
        public RoundOutcome Outcome { get; }
        public string Reason { get; }
        public IReadOnlyList<RoundParticipant> Participants { get; }
        public int RoundsStarted { get; }
        public SessionSnapshot(GameState state, string roundId, int phaseId, RoundOutcome outcome,
            string reason, IEnumerable<RoundParticipant> participants, int roundsStarted)
        {
            State = state; RoundId = roundId; PhaseId = phaseId; Outcome = outcome;
            Reason = reason; RoundsStarted = roundsStarted;
            var copy = new List<RoundParticipant>();
            foreach (var p in participants) copy.Add(p.Copy());
            Participants = copy.AsReadOnly();
        }
    }

    public sealed class StateTransition
    {
        public GameState From { get; }
        public GameState To { get; }
        public string Reason { get; }
        public string RoundId { get; }
        public StateTransition(GameState from, GameState to, string reason, string roundId)
        { From = from; To = to; Reason = reason; RoundId = roundId; }
    }

    // Logical DTOs for A/C/D. No BLE wire layout or serializer is implied.
    [Serializable]
    public sealed class ImuFrame
    {
        public int protocolVersion = 1;
        public string playerId;
        public string deviceId;
        public string connectionSessionId;
        public uint sequence;
        public string frameId;
        public long sampleTimeMs;
        public double ax, ay, az;       // m/s^2, after adapter conversion
        public double gx, gy, gz;       // rad/s, after adapter conversion
    }

    [Serializable]
    public sealed class GestureEvent
    {
        public string gestureId, playerId, roundId;
        public int phaseId;
        public double eventSongTimeMs;
        public ActionCode action;
        public float confidence;
        public string algorithmVersion;
    }

    public sealed class PlayerContext
    {
        public string PlayerId { get; }
        public string RoundId { get; }
        public int PhaseId { get; }
        public PlayerContext(string playerId, string roundId, int phaseId)
        { PlayerId = playerId; RoundId = roundId; PhaseId = phaseId; }
    }

    [Serializable]
    public sealed class ChartSample
    {
        public int schemaVersion;
        public string songId, chartId, title, audioFile, audioHash, difficulty;
        public int offsetMs;
        public NoteSample[] notes;
    }
    [Serializable]
    public sealed class NoteSample { public string noteId; public int timeMs; public string action; public int durationMs; }

    public sealed class ScoreConfig
    {
        public string Version { get; }
        public int PerfectMs { get; }
        public int GreatMs { get; }
        public int GoodMs { get; }
        public int LateAllowanceMs { get; }
        public float MinConfidence { get; }
        public ScoreConfig(string version, int perfectMs = 120, int greatMs = 220, int goodMs = 350,
            int lateAllowanceMs = 120, float minConfidence = 0.70f)
        {
            if (string.IsNullOrWhiteSpace(version) || perfectMs < 0 || greatMs <= perfectMs || goodMs <= greatMs ||
                lateAllowanceMs < 0 || float.IsNaN(minConfidence) || minConfidence < 0 || minConfidence > 1)
                throw new ArgumentException("Invalid scoring configuration.");
            Version = version; PerfectMs = perfectMs; GreatMs = greatMs; GoodMs = goodMs;
            LateAllowanceMs = lateAllowanceMs; MinConfidence = minConfidence;
        }
    }
    public sealed class JudgeRequest
    {
        public PlayerContext Context;
        public string NoteId;
        public ActionCode TargetAction;
        public GestureEvent Gesture;
        public double DeltaMs;
        public ScoreConfig Config;
    }
    public sealed class NoteContext { public PlayerContext Player; public string NoteId; public ScoreConfig Config; }
    public sealed class ScoreDecision
    {
        public bool Accept;
        public Grade Grade;
        public int ScoreDelta;
        public string Reason;
    }
    public sealed class JudgmentFeedback
    {
        public string RoundId, JudgmentId, PlayerId, NoteId;
        public int PhaseId, ScoreDelta, TotalScore, Combo;
        public Grade Grade;
    }
}
