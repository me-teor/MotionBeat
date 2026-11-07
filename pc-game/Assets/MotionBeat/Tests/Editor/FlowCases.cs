using System;
using System.Collections.Generic;
using MotionBeat.Core;
using MotionBeat.Game;
using MotionBeat.Simulation;

namespace MotionBeat.Tests
{
    public sealed class FlowCase
    {
        public string Name { get; }
        public Action Run { get; }
        public FlowCase(string name, Action run) { Name = name; Run = run; }
    }

    // Shared by Unity/NUnit and the offline .NET harness; one source of test behavior.
    public static class FlowCases
    {
        public static IEnumerable<FlowCase> All()
        {
            yield return Case("InitialStateIsIdle", f => Eq(GameState.Idle, f.Flow.State), initialize: false);
            yield return Case("InitializeEntersLobby", f => Eq(GameState.Lobby, f.Flow.State));
            yield return Case("ServiceReconnectRequiresFreshReady", f => { f.ReadyAll(); f.Send(CommandType.Shutdown); f.Send(CommandType.Initialize, CommandSource.System); Yes(!f.Room.GetSnapshot().Find("P1").Ready); Eq(AckCode.NotReady, f.Send(CommandType.Start).Code); });
            yield return Case("NoPlayerCannotStart", f => Eq(AckCode.NotReady, f.Send(CommandType.Start).Code), addPlayer: false);
            yield return Case("UnreadyPlayerCannotStart", f => Eq(AckCode.NotReady, f.Send(CommandType.Start).Code));
            yield return Case("MissingResourcesCannotStart", f => { f.ReadyAll(); f.Prep.IsReady = false; Eq(AckCode.ResourcesUnavailable, f.Send(CommandType.Start).Code); });
            yield return Case("AllPlayersMustBeReady", f => { f.ReadyAll(); f.Room.AddNextPlayer(); Eq(AckCode.NotReady, f.Send(CommandType.Start).Code); });
            yield return Case("StartCreatesReadySnapshot", f => { f.ReadyAll(); Yes(f.Send(CommandType.Start).Accepted); Eq(GameState.Ready, f.Flow.State); Eq(1, f.Flow.Snapshot().Participants.Count); Yes(!string.IsNullOrEmpty(f.Flow.RoundId)); });
            yield return Case("DuplicateStartDoesNotCreateSecondRound", f => { f.ReadyAll(); var c = f.Command(CommandType.Start); f.Flow.Execute(c); string id = f.Flow.RoundId; Yes(f.Flow.Execute(c).IsReplay); Eq(id, f.Flow.RoundId); Eq(GameState.Ready, f.Flow.State); });
            yield return Case("ConflictingCommandIdIsRejected", f => { var c = f.Command(CommandType.Start); f.Flow.Execute(c); var altered = new ControlCommand(c.CommandId, CommandType.Pause, c.Source, c.ExpectedState); Eq(AckCode.CommandConflict, f.Flow.Execute(altered).Code); });
            yield return Case("RejectedCommandIsAlsoIdempotent", f => { var c = f.Command(CommandType.Start); Eq(AckCode.NotReady, f.Flow.Execute(c).Code); f.ReadyAll(); var ack = f.Flow.Execute(c); Yes(ack.IsReplay); Eq(AckCode.NotReady, ack.Code); Eq(GameState.Lobby, f.Flow.State); });
            yield return Case("InvalidExpectedStateIsRejected", f => { var c = new ControlCommand("wrong-state", CommandType.Start, CommandSource.Host, GameState.Playing); Eq(AckCode.InvalidState, f.Flow.Execute(c).Code); });
            yield return Case("MissingCommandIdIsRejected", f => Eq(AckCode.InvalidCommand, f.Flow.Execute(null).Code));
            yield return Case("PlayerCannotInjectSystemCommands", f => Eq(AckCode.Forbidden, f.Send(CommandType.ServiceFault, CommandSource.Player, "P1").Code));
            yield return Case("UnknownPlayerCannotControl", f => Eq(AckCode.UnknownPlayer, f.Send(CommandType.Start, CommandSource.Player, "unknown").Code));
            yield return Case("StaleConnectionIsRejected", f => { var p = f.Room.GetSnapshot().Find("P1"); var c = new ControlCommand("stale", CommandType.Start, CommandSource.Player, GameState.Lobby, "P1", "old-session"); Eq(AckCode.Forbidden, f.Flow.Execute(c).Code); });
            yield return Case("OldRoundCommandIsRejected", f => { f.Play(); var c = new ControlCommand("old-round", CommandType.Pause, CommandSource.Host, GameState.Playing, roundId: "previous"); Eq(AckCode.StaleRound, f.Flow.Execute(c).Code); Eq(GameState.Playing, f.Flow.State); });
            yield return Case("HostCannotCompletePreparation", f => { f.ReadyAll(); f.Send(CommandType.Start); Eq(AckCode.Forbidden, f.Send(CommandType.CompletePreparation).Code); });
            yield return Case("PreparationStartsExactlyOnce", f => { f.ReadyAll(); f.Send(CommandType.Start); var c = f.Command(CommandType.CompletePreparation, CommandSource.System); f.Flow.Execute(c); f.Flow.Execute(c); Eq(1, f.Flow.RoundsStarted); Eq(1, f.Flow.PhaseId); });
            yield return Case("CancelPreparationClearsRound", f => { f.ReadyAll(); f.Send(CommandType.Start); f.Send(CommandType.CancelPreparation); Eq(GameState.Lobby, f.Flow.State); Eq(null, f.Flow.RoundId); Yes(!f.Room.GetSnapshot().Find("P1").Ready); });
            yield return Case("LatePreparationCannotStartCancelledRound", f => { f.ReadyAll(); f.Send(CommandType.Start); var c = f.Command(CommandType.CompletePreparation, CommandSource.System); f.Send(CommandType.CancelPreparation); Yes(!f.Flow.Execute(c).Accepted); Eq(0, f.Flow.RoundsStarted); });
            yield return Case("ResourceFailureDuringPreparationReturnsToLobby", f => { f.ReadyAll(); f.Send(CommandType.Start); f.Prep.IsReady = false; f.Send(CommandType.CompletePreparation, CommandSource.System); Eq(GameState.Lobby, f.Flow.State); });
            yield return Case("PauseAndHostResumeAdvancePhase", f => { f.Play(); f.Send(CommandType.Pause); Eq(GameState.Pause, f.Flow.State); Eq(1, f.Flow.PhaseId); f.Send(CommandType.Resume); Eq(GameState.Playing, f.Flow.State); Eq(2, f.Flow.PhaseId); });
            yield return Case("PlayerCanPauseButCannotResume", f => { f.Play(); Yes(f.Send(CommandType.Pause, CommandSource.Player, "P1").Accepted); Eq(AckCode.Forbidden, f.Send(CommandType.Resume, CommandSource.Player, "P1").Code); Eq(GameState.Pause, f.Flow.State); });
            yield return Case("DuplicatePauseDoesNotReenterState", f => { f.Play(); int n = 0; f.Flow.Transitioned += t => { if (t.To == GameState.Pause) n++; }; var c = f.Command(CommandType.Pause); f.Flow.Execute(c); f.Flow.Execute(c); Eq(1, n); });
            yield return Case("NewPauseWhilePausedIsRejected", f => { f.Play(); f.Send(CommandType.Pause); Eq(AckCode.InvalidState, f.Send(CommandType.Pause).Code); });
            yield return Case("PlayerCanStartWhenEveryoneReady", f => { f.ReadyAll(); Yes(f.Send(CommandType.Start, CommandSource.Player, "P1").Accepted); Eq(GameState.Ready, f.Flow.State); });
            yield return Case("PlayerCannotEndEveryoneRound", f => { f.Play(); Eq(AckCode.Forbidden, f.Send(CommandType.EndRound, CommandSource.Player, "P1").Code); });
            yield return Case("TwoPlayerDisconnectDoesNotStopRound", f => { f.Room.AddNextPlayer(); f.Play(); f.Room.Disconnect("P1"); Eq(GameState.Playing, f.Flow.State); Yes(!f.Flow.Snapshot().Participants[0].Active); Yes(f.Flow.Snapshot().Participants[1].Active); });
            yield return Case("LastPlayerDisconnectAbortsRound", f => { f.Play(); f.Room.Disconnect("P1"); Eq(GameState.Result, f.Flow.State); Eq(RoundOutcome.Aborted, f.Flow.Outcome); });
            yield return Case("DisconnectWhileReadyCancelsPreparation", f => { f.ReadyAll(); f.Send(CommandType.Start); f.Room.Disconnect("P1"); Eq(GameState.Lobby, f.Flow.State); Eq(null, f.Flow.RoundId); });
            yield return Case("LateJoinerIsNotParticipant", f => { f.Play(); f.Room.AddNextPlayer(); Eq(1, f.Flow.Snapshot().Participants.Count); Eq(AckCode.Forbidden, f.Send(CommandType.Pause, CommandSource.Player, "P2").Code); });
            yield return Case("ReconnectionDoesNotRestoreRoundEligibility", f => { f.Room.AddNextPlayer(); f.Play(); f.Room.Disconnect("P1"); f.Room.Join("MOCK-001", "玩家 1"); Yes(!f.Flow.Snapshot().Participants[0].Active); Eq(GameState.Playing, f.Flow.State); });
            yield return Case("OwnLeaveKeepsOtherPlayerPlaying", f => { f.Room.AddNextPlayer(); f.Play(); Yes(f.Send(CommandType.Leave, CommandSource.Player, "P1").Accepted); Eq(GameState.Playing, f.Flow.State); Yes(f.Room.GetSnapshot().Find("P2").Connected); });
            yield return Case("PausedLastPlayerLeaveAbortsRound", f => { f.Play(); f.Send(CommandType.Pause); f.Send(CommandType.Leave, CommandSource.Player, "P1"); Eq(GameState.Result, f.Flow.State); });
            yield return Case("FinishCreatesCompletedFlowResult", f => { f.Play(); f.Send(CommandType.SongFinished, CommandSource.System); Eq(GameState.Result, f.Flow.State); Eq(RoundOutcome.Completed, f.Flow.Outcome); });
            yield return Case("ManualEndCreatesAbortedResult", f => { f.Play(); f.Send(CommandType.EndRound); Eq(RoundOutcome.Aborted, f.Flow.Outcome); });
            yield return Case("ResultSnapshotSurvivesLaterDisconnect", f => { f.Play(); f.Send(CommandType.SongFinished, CommandSource.System); f.Room.Disconnect("P1"); Yes(f.Flow.Snapshot().Participants[0].Active); });
            yield return Case("NewRoundUsesNewIdAndFreshReadyState", f => { f.Play(); string old = f.Flow.RoundId; f.Send(CommandType.SongFinished, CommandSource.System); f.Send(CommandType.ReturnToLobby); Yes(!f.Room.GetSnapshot().Find("P1").Ready); f.ReadyAll(); f.Send(CommandType.Start); Yes(old != f.Flow.RoundId); });
            yield return Case("FaultRecoversWithoutResumingOldRound", f => { f.Play(); f.Send(CommandType.ServiceFault, CommandSource.System); Eq(GameState.Error, f.Flow.State); Eq(RoundOutcome.Aborted, f.Flow.Outcome); f.Send(CommandType.Recover, CommandSource.System); Eq(GameState.Lobby, f.Flow.State); Eq(null, f.Flow.RoundId); });
            yield return Case("DuplicateDeviceDoesNotDuplicatePlayer", f => { f.Room.Join("MOCK-001", "duplicate"); Eq(1, f.Room.GetSnapshot().Players.Count); });
            yield return Case("CapacityBlocksFifthActivePlayer", f => { for (int i = 0; i < 3; i++) f.Room.AddNextPlayer(); Eq(null, f.Room.Join("extra", "extra")); });
            yield return Case("CapacityAlsoBlocksReconnectAsFifthPlayer", f => { f.Room.Disconnect("P1"); for (int i = 0; i < 4; i++) f.Room.Join("other" + i, "other"); Eq(null, f.Room.Join("MOCK-001", "old")); });
            yield return Case("SnapshotMutationsCannotChangeInternalParticipants", f => { f.Play(); f.Flow.Snapshot().Participants[0].MarkInactive(); Yes(f.Flow.Snapshot().Participants[0].Active); });
            yield return Case("DisposeRemovesRoomSubscription", f => { f.Play(); int n = 0; f.Flow.Changed += _ => n++; f.Flow.Dispose(); f.Room.Disconnect("P1"); Eq(0, n); });
            yield return Case("TenRoundsHaveExactlyTenStartTransitions", f => { int count = 0; f.Flow.Transitioned += t => { if (t.From == GameState.Ready && t.To == GameState.Playing) count++; }; for (int i = 0; i < 10; i++) { f.Play(); f.Send(CommandType.SongFinished, CommandSource.System); f.Send(CommandType.ReturnToLobby); } Eq(10, count); Eq(10, f.Flow.RoundsStarted); });
        }

        private static FlowCase Case(string name, Action<Fixture> run, bool initialize = true, bool addPlayer = true) =>
            new FlowCase(name, () => { using (var fixture = new Fixture(initialize, addPlayer)) run(fixture); });
        private static void Yes(bool condition) { if (!condition) throw new InvalidOperationException("Expected true."); }
        private static void Eq<T>(T expected, T actual)
        { if (!EqualityComparer<T>.Default.Equals(expected, actual)) throw new InvalidOperationException("Expected " + expected + ", actual " + actual); }

        private sealed class Fixture : IDisposable
        {
            public readonly MockRoomService Room = new MockRoomService();
            public readonly MockPreparationService Prep = new MockPreparationService();
            public readonly GameFlowController Flow;
            public Fixture(bool initialize, bool addPlayer)
            {
                Flow = new GameFlowController(Room, Prep);
                if (addPlayer) Room.AddNextPlayer();
                if (initialize) Send(CommandType.Initialize, CommandSource.System);
            }
            public ControlCommand Command(CommandType type, CommandSource source = CommandSource.Host, string player = null, bool ready = false)
            {
                var p = Room.GetSnapshot().Find(player);
                return new ControlCommand(Guid.NewGuid().ToString("N"), type, source, Flow.State,
                    player, p?.ConnectionSessionId, Flow.RoundId, ready);
            }
            public CommandAck Send(CommandType type, CommandSource source = CommandSource.Host, string player = null, bool ready = false) =>
                Flow.Execute(Command(type, source, player, ready));
            public void ReadyAll()
            {
                foreach (var p in Room.GetSnapshot().Players)
                    if (p.Connected) Yes(Send(CommandType.SetReady, CommandSource.Player, p.PlayerId, true).Accepted);
            }
            public void Play()
            {
                ReadyAll(); Yes(Send(CommandType.Start).Accepted);
                Yes(Send(CommandType.CompletePreparation, CommandSource.System).Accepted);
            }
            public void Dispose() { Flow.Dispose(); }
        }
    }
}
