using System;
using System.Collections.Generic;
using System.Linq;

namespace MotionBeat.Communication
{
    public enum RoomPhase { LOBBY = 0, READY = 1, PLAYING = 2, PAUSED = 3, RESULT = 4 }

    public sealed class RoomPlayer
    {
        public string DeviceId, Name, Participation = "LEFT";
        public int PlayerId;
        public bool Connected, Joined, Ready, SyncGood;
        public long ConnectionGeneration;
        public double ValidAfterLocalMs;
        internal long OfflineRound;
        internal string BeforeOffline = "ACTIVE";
        internal readonly HashSet<int> ActionIds = new HashSet<int>();
    }

    public sealed class OperationDecision
    {
        public int Result; // Wire AckResult: OK=0, BAD_STATE=1, STALE_CONTEXT=4.
        public bool RequestGameDecision;
        public string Operation;
        public OperationDecision(int result, string op, bool game = false)
        { Result = result; Operation = op; RequestGameDecision = game; }
    }

    // Pure room membership and input admission. A owns all actual game transitions and audio.
    public sealed class RoomModel
    {
        private readonly Dictionary<string, RoomPlayer> players = new Dictionary<string, RoomPlayer>();
        private int nextPlayerId = 1;
        private bool preparingResume;
        private double segmentStart, segmentSongMs, segmentRate = 1;
        public RoomPhase Phase { get; private set; } = RoomPhase.LOBBY;
        public long RoundId { get; private set; }
        public int PlayEpoch { get; private set; }
        public long Revision { get; private set; }
        public string PendingGameOperation { get; private set; }
        public IEnumerable<RoomPlayer> Players { get { return players.Values; } }

        private static string Identity(string id)
        {
            if (id == null || id.Length != 16 || id.Any(c => !Uri.IsHexDigit(c)))
                throw new ArgumentException("device_id must be 16 hex characters");
            return id.ToUpperInvariant();
        }

        public RoomPlayer Find(string id)
        { players.TryGetValue(Identity(id), out RoomPlayer p); return p; }

        public RoomPlayer DeviceReady(BridgeData data, double receivedLocalMs)
        {
            string id = Identity(data.device_id);
            if (!players.TryGetValue(id, out RoomPlayer p))
            { p = new RoomPlayer { DeviceId = id }; players.Add(id, p); }
            if (data.connection_gen < p.ConnectionGeneration) return p;
            bool wasOffline = !p.Connected;
            p.ConnectionGeneration = data.connection_gen;
            p.Connected = data.ready;
            p.SyncGood = data.sync != null && data.sync.quality == "GOOD";
            p.Name = data.name;
            p.ValidAfterLocalMs = receivedLocalMs;
            p.ActionIds.Clear();
            if (wasOffline && p.Joined)
            {
                p.Ready = false;
                if (data.offline_duration_ms > 30000)
                { p.Joined = false; p.Participation = "LEFT"; }
                else if ((Phase == RoomPhase.PLAYING || Phase == RoomPhase.PAUSED || Phase == RoomPhase.READY)
                         && p.OfflineRound != RoundId)
                    p.Participation = "WAITING";
                else p.Participation = p.BeforeOffline;
            }
            return p;
        }

        public void DeviceOffline(string id, long generation)
        {
            RoomPlayer p = Find(id);
            if (p == null || generation < p.ConnectionGeneration) return;
            if (p.Connected)
            { p.BeforeOffline = p.Participation; p.OfflineRound = RoundId; }
            p.Connected = p.Ready = p.SyncGood = false;
            p.ConnectionGeneration = generation;
            if (p.Joined) p.Participation = "OFFLINE";
        }

        public void ExpireMember(string id)
        {
            RoomPlayer p = Find(id);
            if (p == null) return;
            p.Joined = p.Ready = false;
            p.Participation = "LEFT";
            p.ActionIds.Clear();
        }

        private bool CanStart()
        {
            RoomPlayer[] members = players.Values.Where(p => p.Joined && p.Participation == "ACTIVE").ToArray();
            return members.Length > 0 && members.All(p => p.Connected && p.SyncGood && p.Ready);
        }

        public OperationDecision Apply(string deviceId, string operation, long round, int epoch)
        {
            string op = (operation ?? "").ToUpperInvariant();
            RoomPlayer actor = deviceId == null ? null : Find(deviceId);
            bool pc = deviceId == null;
            if (!pc && (actor == null || !actor.Connected || !actor.SyncGood)) return new OperationDecision(1, op);
            if (op == "JOIN")
            {
                if (pc || round != 0 || epoch != 0) return new OperationDecision(4, op);
                if (!actor.Joined)
                {
                    if (nextPlayerId > 65535) return new OperationDecision(1, op);
                    actor.PlayerId = nextPlayerId++;
                    actor.Joined = true; actor.Ready = false;
                    actor.Participation = Phase == RoomPhase.LOBBY ? "ACTIVE" : "WAITING";
                    PendingGameOperation = null;
                }
                return new OperationDecision(0, op);
            }
            if (!pc && !actor.Joined) return new OperationDecision(1, op);
            if (round != RoundId || epoch != PlayEpoch) return new OperationDecision(4, op);
            if (op == "LEAVE")
            {
                if (pc) return new OperationDecision(1, op);
                actor.Joined = actor.Ready = false;
                actor.Participation = "LEFT";
                PendingGameOperation = null;
                return new OperationDecision(0, op);
            }
            if (op == "READY" || op == "UNREADY")
            {
                if (pc || Phase != RoomPhase.LOBBY) return new OperationDecision(1, op);
                actor.Ready = op == "READY";
                PendingGameOperation = null;
                return new OperationDecision(0, op);
            }
            if (!pc && actor.Participation != "ACTIVE") return new OperationDecision(1, op);
            bool allowed = (op == "START" && Phase == RoomPhase.LOBBY && CanStart()) ||
                           (op == "PAUSE" && Phase == RoomPhase.PLAYING) ||
                           (op == "RESUME" && Phase == RoomPhase.PAUSED && players.Values.Any(p => p.Joined && p.Connected && p.SyncGood && p.Participation == "ACTIVE"));
            // Idempotent requests for a state already reached.
            if ((op == "PAUSE" && Phase == RoomPhase.PAUSED) || (op == "RESUME" && Phase == RoomPhase.PLAYING))
                return new OperationDecision(0, op);
            if (!allowed) return new OperationDecision(1, op);
            bool notify = PendingGameOperation != op;
            PendingGameOperation = op;
            return new OperationDecision(0, op, notify);
        }

        public void PrepareStart()
        {
            if (Phase != RoomPhase.LOBBY || !CanStart()) throw new InvalidOperationException("Room is not ready");
            if (RoundId >= uint.MaxValue) throw new InvalidOperationException("Start a new room before round_id wraps");
            RoundId++; PlayEpoch = 0; Phase = RoomPhase.READY;
            preparingResume = false; PendingGameOperation = null;
            ResetActionWindows();
        }

        public void PrepareResume()
        {
            if (Phase != RoomPhase.PAUSED || !players.Values.Any(p => p.Joined && p.Connected && p.SyncGood && p.Participation == "ACTIVE"))
                throw new InvalidOperationException("Cannot resume");
            if (PlayEpoch >= ushort.MaxValue) throw new InvalidOperationException("End round before epoch wraps");
            PlayEpoch++; Phase = RoomPhase.READY; preparingResume = true;
            PendingGameOperation = null; ResetActionWindows();
        }

        public void CancelPreparation()
        {
            if (Phase != RoomPhase.READY) return;
            Phase = preparingResume ? RoomPhase.PAUSED : RoomPhase.LOBBY;
            PendingGameOperation = null;
        }

        public void CommitPlaying(double localAnchorMs, double songMs, double rate = 1)
        {
            if (Phase != RoomPhase.READY || double.IsNaN(localAnchorMs) || double.IsInfinity(localAnchorMs) ||
                double.IsNaN(songMs) || double.IsInfinity(songMs) || songMs < 0 || rate <= 0 || double.IsInfinity(rate) || double.IsNaN(rate))
                throw new InvalidOperationException("A must provide a valid music anchor after preparation");
            segmentStart = localAnchorMs; segmentSongMs = songMs; segmentRate = rate;
            Phase = RoomPhase.PLAYING; PendingGameOperation = null; ResetActionWindows();
        }

        public void CommitPaused()
        {
            if (Phase == RoomPhase.PAUSED) return;
            if (Phase != RoomPhase.PLAYING && Phase != RoomPhase.READY) throw new InvalidOperationException("Not playing");
            Phase = RoomPhase.PAUSED; PendingGameOperation = null; ResetActionWindows();
        }

        public void BridgeLost()
        {
            if (Phase == RoomPhase.PLAYING || Phase == RoomPhase.READY) CommitPaused();
            foreach (RoomPlayer p in players.Values) { p.SyncGood = false; p.ActionIds.Clear(); }
        }

        public void Finish()
        {
            if (Phase != RoomPhase.PLAYING && Phase != RoomPhase.PAUSED) throw new InvalidOperationException("No active round");
            Phase = RoomPhase.RESULT; PendingGameOperation = null; ResetActionWindows();
        }

        public void ReturnToLobby()
        {
            if (Phase == RoomPhase.PLAYING || Phase == RoomPhase.READY) throw new InvalidOperationException("End the active round first");
            Phase = RoomPhase.LOBBY; PendingGameOperation = null;
            foreach (RoomPlayer p in players.Values)
            { p.Ready = false; if (p.Joined) p.Participation = p.Connected ? "ACTIVE" : "OFFLINE"; }
            ResetActionWindows();
        }

        public void ResetActionWindows()
        { foreach (RoomPlayer p in players.Values) p.ActionIds.Clear(); }

        public bool Admit(BridgeData data, double sampleLocalMs, double nowLocalMs, bool action, out RoomPlayer player, out double songMs)
        {
            player = null; songMs = 0;
            if (double.IsNaN(sampleLocalMs) || double.IsInfinity(sampleLocalMs) || double.IsNaN(nowLocalMs) || double.IsInfinity(nowLocalMs)) return false;
            if (Phase != RoomPhase.PLAYING || data == null || string.IsNullOrEmpty(data.device_id)) return false;
            player = Find(data.device_id);
            if (player == null || !player.Joined || !player.Connected || !player.SyncGood || player.Participation != "ACTIVE" ||
                player.ConnectionGeneration != data.connection_gen || player.PlayerId != data.player_id ||
                sampleLocalMs < segmentStart || sampleLocalMs < player.ValidAfterLocalMs ||
                nowLocalMs - sampleLocalMs > 500 || sampleLocalMs - nowLocalMs > 50) return false;
            if (action && (data.round_id != RoundId || data.play_epoch != PlayEpoch || !player.ActionIds.Add(data.event_id))) return false;
            songMs = segmentSongMs + (sampleLocalMs - segmentStart) * segmentRate;
            return true;
        }

        public BridgeParameters Snapshot()
        {
            return new BridgeParameters { revision = ++Revision,
                game = new GameSnapshot { state = Phase.ToString(), round_id = RoundId, play_epoch = PlayEpoch },
                players = players.Values.Where(p => p.Joined).Select(p => new PlayerSnapshot {
                    device_id = p.DeviceId, player_id = p.PlayerId, joined = p.Joined, ready = p.Ready,
                    connected = p.Connected, participation = p.Participation }).ToArray() };
        }
    }
}
