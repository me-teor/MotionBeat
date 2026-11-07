using System;
using System.Collections.Generic;
using MotionBeat.Core;

namespace MotionBeat.Simulation
{
    public sealed class MockRoomService : IRoomService
    {
        private readonly List<PlayerSnapshot> players = new List<PlayerSnapshot>();
        private int revision;
        public const int MaxPlayers = 4; // Configured demo capacity, not measured BLE capacity.
        public event Action<RoomSnapshot> Changed;
        public string CurrentRoundId { get; private set; }
        public int CurrentPhaseId { get; private set; }
        public GameState CurrentState { get; private set; }

        public RoomSnapshot GetSnapshot() => new RoomSnapshot(revision, players);

        public PlayerSnapshot Join(string deviceId, string displayName)
        {
            if (string.IsNullOrWhiteSpace(deviceId)) throw new ArgumentException(nameof(deviceId));
            int connected = 0;
            foreach (var p in players) if (p.Connected) connected++;
            for (int i = 0; i < players.Count; i++)
            {
                var existing = players[i];
                if (existing.DeviceId != deviceId) continue;
                if (existing.Connected) return existing;
                if (connected >= MaxPlayers) return null;
                players[i] = new PlayerSnapshot(existing.PlayerId, deviceId, existing.DisplayName,
                    Guid.NewGuid().ToString("N"), true, false);
                Publish(); return players[i];
            }
            if (connected >= MaxPlayers) return null;
            var created = new PlayerSnapshot("P" + (players.Count + 1), deviceId, displayName,
                Guid.NewGuid().ToString("N"), true, false);
            players.Add(created); Publish(); return created;
        }

        public PlayerSnapshot AddNextPlayer()
        {
            for (int i = 1; i <= MaxPlayers; i++)
            {
                string id = "MOCK-" + i.ToString("000");
                bool connected = false;
                foreach (var p in players) if (p.DeviceId == id && p.Connected) connected = true;
                if (!connected) return Join(id, "玩家 " + i);
            }
            return null;
        }

        public bool SetReady(string playerId, bool ready)
        {
            for (int i = 0; i < players.Count; i++)
            {
                var p = players[i];
                if (p.PlayerId != playerId || !p.Connected) continue;
                if (p.Ready == ready) return true;
                players[i] = new PlayerSnapshot(p.PlayerId, p.DeviceId, p.DisplayName, p.ConnectionSessionId, true, ready);
                Publish(); return true;
            }
            return false;
        }

        public bool Disconnect(string playerId)
        {
            for (int i = 0; i < players.Count; i++)
            {
                var p = players[i];
                if (p.PlayerId != playerId || !p.Connected) continue;
                players[i] = new PlayerSnapshot(p.PlayerId, p.DeviceId, p.DisplayName, p.ConnectionSessionId, false, false);
                Publish(); return true;
            }
            return false;
        }

        public void ClearReady()
        {
            bool changed = false;
            for (int i = 0; i < players.Count; i++)
            {
                var p = players[i];
                if (!p.Ready) continue;
                players[i] = new PlayerSnapshot(p.PlayerId, p.DeviceId, p.DisplayName, p.ConnectionSessionId, p.Connected, false);
                changed = true;
            }
            if (changed) Publish();
        }

        public void SetRoundPhase(string roundId, int phaseId, GameState state)
        { CurrentRoundId = roundId; CurrentPhaseId = phaseId; CurrentState = state; }
        private void Publish() { revision++; Changed?.Invoke(GetSnapshot()); }
    }

    public sealed class MockPreparationService : IPreparationService
    {
        public bool IsReady { get; set; } = true;
        public bool IsMock => true;
        public string Description => "流程占位资源：尚未加载音频、谱面或正式算法";
    }
}
