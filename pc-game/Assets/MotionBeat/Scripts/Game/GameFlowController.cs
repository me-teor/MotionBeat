using System;
using System.Collections.Generic;
using MotionBeat.Core;

namespace MotionBeat.Game
{
    /// <summary>Single owner of round state. Call only from the Unity main thread.</summary>
    public sealed class GameFlowController : IDisposable
    {
        private readonly IRoomService room;
        private readonly IPreparationService preparation;
        private readonly List<RoundParticipant> participants = new List<RoundParticipant>();
        private readonly Dictionary<string, LedgerEntry> ledger = new Dictionary<string, LedgerEntry>();
        private const int LedgerCapacity = 4096;
        private bool executing;
        private bool disposed;
        private string reason = "等待连接模拟服务";
        public GameState State { get; private set; } = GameState.Idle;
        public string RoundId { get; private set; }
        public int PhaseId { get; private set; }
        public RoundOutcome Outcome { get; private set; }
        public int RoundsStarted { get; private set; }
        public event Action<StateTransition> Transitioned;
        public event Action<SessionSnapshot> Changed;

        private sealed class LedgerEntry
        {
            public ControlCommand Command;
            public CommandAck Ack;
        }

        public GameFlowController(IRoomService room, IPreparationService preparation)
        {
            this.room = room ?? throw new ArgumentNullException(nameof(room));
            this.preparation = preparation ?? throw new ArgumentNullException(nameof(preparation));
            room.Changed += OnRoomChanged;
        }

        public SessionSnapshot Snapshot() => new SessionSnapshot(State, RoundId, PhaseId, Outcome,
            reason, participants, RoundsStarted);

        public CommandAck Execute(ControlCommand command)
        {
            if (disposed) throw new ObjectDisposedException(nameof(GameFlowController));
            if (command == null || string.IsNullOrWhiteSpace(command.CommandId) || command.CommandId.Length > 128)
                return Reject(command, AckCode.InvalidCommand, "命令缺少有效 commandId");
            if (ledger.TryGetValue(command.CommandId, out var old))
                return old.Command.SamePayload(command) ? old.Ack.Replay() :
                    Reject(command, AckCode.CommandConflict, "同一 commandId 携带了不同内容");
            if (executing) return Reject(command, AckCode.InvalidCommand, "禁止重入状态机");
            if (ledger.Count >= LedgerCapacity)
                return Reject(command, AckCode.CapacityReached, "演示命令账本已满，请重启演示");

            CommandAck ack;
            executing = true;
            try
            {
                ack = ValidateAndApply(command);
                ledger.Add(command.CommandId, new LedgerEntry { Command = command, Ack = ack });
            }
            finally { executing = false; }
            return ack;
        }

        private CommandAck ValidateAndApply(ControlCommand c)
        {
            if (!Enum.IsDefined(typeof(CommandType), c.Type) || !Enum.IsDefined(typeof(CommandSource), c.Source))
                return Reject(c, AckCode.InvalidCommand, "未知命令或来源");
            if (c.ExpectedState != State) return Reject(c, AckCode.InvalidState, "期望状态与当前状态不一致");
            if (!AllowedSource(c)) return Reject(c, AckCode.Forbidden, "此来源没有该操作权限");
            if (c.Source == CommandSource.Player)
            {
                var player = room.GetSnapshot().Find(c.PlayerId);
                if (player == null || !player.Connected)
                    return Reject(c, AckCode.UnknownPlayer, "玩家未连接");
                if (player.ConnectionSessionId != c.ConnectionSessionId)
                    return Reject(c, AckCode.Forbidden, "连接会话已失效");
            }
            if (!string.Equals(c.RoundId, RoundId, StringComparison.Ordinal))
                return Reject(c, AckCode.StaleRound, "旧对局命令已拒绝");

            switch (c.Type)
            {
                case CommandType.Initialize:
                    if (State != GameState.Idle) return WrongState(c);
                    room.ClearReady();
                    Move(GameState.Lobby, "模拟房间已连接"); break;
                case CommandType.SetReady:
                    if (State != GameState.Lobby) return WrongState(c);
                    if (!room.SetReady(c.PlayerId, c.Ready))
                        return Reject(c, AckCode.UnknownPlayer, "无法设置未连接玩家的准备状态");
                    break;
                case CommandType.Start:
                    if (State != GameState.Lobby) return WrongState(c);
                    if (!preparation.IsReady) return Reject(c, AckCode.ResourcesUnavailable, "准备检查未通过");
                    var connected = ConnectedPlayers();
                    if (connected.Count == 0) return Reject(c, AckCode.NotReady, "至少需要一名玩家");
                    foreach (var p in connected)
                        if (!p.Ready) return Reject(c, AckCode.NotReady, "所有已连接玩家需要准备");
                    participants.Clear();
                    foreach (var p in connected) participants.Add(new RoundParticipant(p.PlayerId, p.DisplayName));
                    RoundId = Guid.NewGuid().ToString("N"); PhaseId = 0; Outcome = RoundOutcome.None;
                    Move(GameState.Ready, preparation.IsMock ? "Mock 准备倒计时" : "资源校验通过，准备开始"); break;
                case CommandType.CompletePreparation:
                    if (State != GameState.Ready) return WrongState(c);
                    if (!preparation.IsReady) { ResetToLobby("准备检查失败"); break; }
                    PhaseId++; RoundsStarted++;
                    Move(GameState.Playing, preparation.IsMock ? "Mock 流程已开始" : "音乐播放与判定已开始"); break;
                case CommandType.CancelPreparation:
                    if (State != GameState.Ready) return WrongState(c);
                    ResetToLobby("已取消本次准备"); break;
                case CommandType.Pause:
                    if (State != GameState.Playing) return WrongState(c);
                    if (c.Source == CommandSource.Player && !IsActiveParticipant(c.PlayerId))
                        return Reject(c, AckCode.Forbidden, "待下局玩家不能暂停本局");
                    Move(GameState.Pause, c.Reason ?? "已暂停，输入阶段关闭"); break;
                case CommandType.Resume:
                    if (State != GameState.Pause) return WrongState(c);
                    PhaseId++; Move(GameState.Playing, "继续演示，已开启新的输入阶段"); break;
                case CommandType.Leave:
                    if (State != GameState.Lobby && State != GameState.Ready &&
                        State != GameState.Playing && State != GameState.Pause) return WrongState(c);
                    if (!room.Disconnect(c.PlayerId)) return Reject(c, AckCode.UnknownPlayer, "玩家已离场");
                    break;
                case CommandType.SongFinished:
                    if (State != GameState.Playing) return WrongState(c);
                    Outcome = RoundOutcome.Completed;
                    Move(GameState.Result, preparation.IsMock ? "Mock 歌曲完成事件" : "歌曲播放完成，本局结算"); break;
                case CommandType.EndRound:
                    if (State != GameState.Playing && State != GameState.Pause) return WrongState(c);
                    Outcome = RoundOutcome.Aborted; Move(GameState.Result, "PC 主控提前结束演示"); break;
                case CommandType.ReturnToLobby:
                    if (State != GameState.Result) return WrongState(c);
                    ResetToLobby("已返回大厅，请重新准备"); break;
                case CommandType.ServiceFault:
                    Outcome = string.IsNullOrEmpty(RoundId) ? RoundOutcome.None : RoundOutcome.Aborted;
                    Move(GameState.Error, c.Reason ?? "模拟全局服务故障"); break;
                case CommandType.Recover:
                    if (State != GameState.Error) return WrongState(c);
                    ResetToLobby("模拟服务已恢复，旧局已废弃"); break;
                case CommandType.Shutdown:
                    if (State != GameState.Lobby) return WrongState(c);
                    Move(GameState.Idle, "模拟服务已断开"); break;
                default: return Reject(c, AckCode.InvalidCommand, "未实现命令");
            }
            return new CommandAck(c.CommandId, AckCode.Accepted, State, reason);
        }

        private bool AllowedSource(ControlCommand c)
        {
            switch (c.Type)
            {
                case CommandType.Initialize: case CommandType.CompletePreparation:
                case CommandType.SongFinished: case CommandType.ServiceFault: case CommandType.Recover:
                    return c.Source == CommandSource.System;
                case CommandType.SetReady: case CommandType.Start: case CommandType.Leave:
                    return c.Source == CommandSource.Host || c.Source == CommandSource.Player;
                case CommandType.Pause: return true; // System is used only for local focus-loss handling.
                default: return c.Source == CommandSource.Host;
            }
        }

        private List<PlayerSnapshot> ConnectedPlayers()
        {
            var list = new List<PlayerSnapshot>();
            foreach (var p in room.GetSnapshot().Players) if (p.Connected) list.Add(p);
            return list;
        }

        private bool IsActiveParticipant(string id)
        { foreach (var p in participants) if (p.PlayerId == id && p.Active) return true; return false; }

        private void OnRoomChanged(RoomSnapshot snapshot)
        {
            if (disposed) return;
            bool lost = false;
            if (State == GameState.Ready || State == GameState.Playing || State == GameState.Pause)
            foreach (var participant in participants)
            {
                var p = snapshot.Find(participant.PlayerId);
                if (participant.Active && (p == null || !p.Connected))
                { participant.MarkInactive(); lost = true; }
            }
            if (lost && State == GameState.Ready) { ResetToLobby("准备阶段有玩家离场，已取消倒计时"); return; }
            if (lost && (State == GameState.Playing || State == GameState.Pause))
            {
                bool anyActive = false;
                foreach (var p in participants) anyActive |= p.Active;
                if (!anyActive)
                { Outcome = RoundOutcome.Aborted; Move(GameState.Result, "所有参赛者均已离场"); return; }
                reason = "部分玩家离场，本局其余玩家继续";
            }
            Publish();
        }

        private void ResetToLobby(string message)
        {
            participants.Clear(); RoundId = null; PhaseId = 0; Outcome = RoundOutcome.None;
            // State changes first so a Ready reset notification cannot cancel another preparation.
            Move(GameState.Lobby, message);
            room.ClearReady();
        }

        private void Move(GameState next, string message)
        {
            var from = State; State = next; reason = message;
            room.SetRoundPhase(RoundId, PhaseId, State);
            if (from != next) Transitioned?.Invoke(new StateTransition(from, next, message, RoundId));
            Publish();
        }
        private void Publish() => Changed?.Invoke(Snapshot());
        private CommandAck WrongState(ControlCommand c) => Reject(c, AckCode.InvalidState, "当前状态不允许此操作");
        private CommandAck Reject(ControlCommand c, AckCode code, string message) =>
            new CommandAck(c?.CommandId, code, State, message);

        public void Dispose()
        {
            if (disposed) return;
            disposed = true; room.Changed -= OnRoomChanged;
            Changed = null; Transitioned = null;
        }
    }
}
