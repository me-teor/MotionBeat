using System;
using System.Linq;
using System.Threading.Tasks;
using UnityEngine;

namespace MotionBeat.Communication
{
    // D's room adapter. A subscribes to requests and explicitly commits game state.
    public sealed class RoomManager : MonoBehaviour
    {
        public MotionBeatConnection Connection;
        public RoomModel Model { get; } = new RoomModel();
        public event Action MembersChanged;
        public event Action<string> GameControlRequested;
        public event Action<string> CommunicationFailure;
        public event Action<string, string> InputReset;
        public event Action<RoomPlayer, BridgeData, double> ImuReceived;
        public event Action<RoomPlayer, BridgeData, double> ActionReceived;
        private MotionBeatClient client;

        private void OnEnable()
        {
            if (Connection == null) Connection = GetComponent<MotionBeatConnection>();
            if (Connection == null) throw new InvalidOperationException("MotionBeatConnection component required");
            client = Connection.Client;
            client.Connected += OnConnected;
            client.Disconnected += OnDisconnected;
            client.EventReceived += OnEvent;
            if (client.IsConnected) OnConnected();
        }
        private void OnDisable()
        {
            if (client == null) return;
            client.Connected -= OnConnected;
            client.Disconnected -= OnDisconnected;
            client.EventReceived -= OnEvent;
        }

        private async void OnConnected()
        {
            try
            {
                foreach (BridgeData d in client.DevicesAfterAttach) Model.DeviceReady(d, MotionBeatClient.NowMs);
                await PublishSnapshotAsync();
                MembersChanged?.Invoke();
                InputReset?.Invoke(null, "bridge connected");
            }
            catch (Exception e) { Report(e); }
        }
        private void OnDisconnected(string reason)
        {
            Model.BridgeLost();
            InputReset?.Invoke(null, "bridge disconnected");
            CommunicationFailure?.Invoke(reason); // A must freeze its music/game flow here.
        }
        private void Report(Exception error)
        { CommunicationFailure?.Invoke(error.Message); }

        private async void OnEvent(BridgeEnvelope message)
        {
            BridgeData d = message.data;
            try
            {
                if (message.name == "device.ready")
                {
                    Model.DeviceReady(d, message.received_local_ms);
                    InputReset?.Invoke(d.device_id, "device ready or recovered");
                    await PublishSnapshotAsync();
                    MembersChanged?.Invoke();
                }
                else if (message.name == "device.offline" || message.name == "device.closed")
                {
                    Model.DeviceOffline(d.device_id, d.connection_gen);
                    if (message.name == "device.closed" && d.reason == "reconnect expired") Model.ExpireMember(d.device_id);
                    InputReset?.Invoke(d.device_id, "device offline");
                    await PublishSnapshotAsync();
                    MembersChanged?.Invoke();
                }
                else if (message.name == "device.degraded" || message.name == "data.gap")
                {
                    InputReset?.Invoke(d?.device_id, d?.reason ?? "data gap");
                }
                else if (message.name == "player.op") await RemoteOperationAsync(d);
                else if (message.name == "imu.sample" || message.name == "action.event")
                {
                    if (!client.IsConnected || !client.ClockSynchronized) return;
                    bool action = message.name == "action.event";
                    double sampleLocal = d.pc_ms + client.BridgeToLocalOffsetMs;
                    if (Model.Admit(d, sampleLocal, MotionBeatClient.NowMs, action, out RoomPlayer player, out double songMs))
                    {
                        if (action) ActionReceived?.Invoke(player, d, songMs);
                        else ImuReceived?.Invoke(player, d, songMs);
                    }
                }
            }
            catch (Exception e) { Report(e); }
        }

        private async Task RemoteOperationAsync(BridgeData data)
        {
            OperationDecision decision = Model.Apply(data.device_id, data.op, data.round_id, data.play_epoch);
            // Confirm the room's decision promptly, before waiting for device state fanout.
            await client.RequestAsync("op.result", new BridgeParameters { operation_id = data.operation_id,
                result = decision.Result, round_id = Model.RoundId, play_epoch = Model.PlayEpoch });
            if (decision.Result == 0)
            {
                if (decision.RequestGameDecision) GameControlRequested?.Invoke(decision.Operation);
                if (data.op == "JOIN" || data.op == "READY" || data.op == "UNREADY" || data.op == "LEAVE")
                { await PublishSnapshotAsync(); MembersChanged?.Invoke(); }
            }
        }

        public async Task PublishSnapshotAsync()
        {
            BridgeEnvelope response = await client.RequestAsync("state.snapshot", Model.Snapshot());
            if (!response.result.applied)
                throw new InvalidOperationException("Device state not applied: " + string.Join(", ", response.result.errors ?? new string[0]));
        }

        private async Task LocalMembershipAsync(string id, string op)
        {
            OperationDecision decision = Model.Apply(id, op, op == "JOIN" ? 0 : Model.RoundId, op == "JOIN" ? 0 : Model.PlayEpoch);
            if (decision.Result != 0) throw new InvalidOperationException("Room operation rejected: " + op);
            await PublishSnapshotAsync(); MembersChanged?.Invoke();
        }
        public Task JoinAsync(string deviceId) { return LocalMembershipAsync(deviceId, "JOIN"); }
        public Task SetReadyAsync(string deviceId, bool ready) { return LocalMembershipAsync(deviceId, ready ? "READY" : "UNREADY"); }
        public Task LeaveAsync(string deviceId) { return LocalMembershipAsync(deviceId, "LEAVE"); }
        public void RequestGameOperation(string op)
        {
            OperationDecision decision = Model.Apply(null, op, Model.RoundId, Model.PlayEpoch);
            if (decision.Result != 0) throw new InvalidOperationException("Game request rejected: " + op);
            if (decision.RequestGameDecision) GameControlRequested?.Invoke(decision.Operation);
        }

        // Call these from A's existing GameManager after it decides the transition.
        public async Task PrepareStartAsync()
        { Model.PrepareStart(); InputReset?.Invoke(null, "new round"); await PublishSnapshotAsync(); }
        public async Task PrepareResumeAsync()
        { Model.PrepareResume(); InputReset?.Invoke(null, "resume epoch"); await PublishSnapshotAsync(); }
        public async Task CommitPlayingAsync(double localAnchorMs, double songMs, double playbackRate = 1)
        { Model.CommitPlaying(localAnchorMs, songMs, playbackRate); await PublishSnapshotAsync(); }
        public async Task CommitPausedAsync()
        { Model.CommitPaused(); InputReset?.Invoke(null, "paused"); await PublishSnapshotAsync(); }
        public async Task CancelPreparationAsync()
        { Model.CancelPreparation(); InputReset?.Invoke(null, "preparation cancelled"); await PublishSnapshotAsync(); }
        public async Task FinishAsync()
        { Model.Finish(); InputReset?.Invoke(null, "round finished"); await PublishSnapshotAsync(); }
        public async Task ReturnToLobbyAsync()
        { Model.ReturnToLobby(); InputReset?.Invoke(null, "lobby"); await PublishSnapshotAsync(); }

        // A/C supplies the verdict and points. This component never calculates or totals them.
        public Task<BridgeEnvelope> SendFeedbackAsync(int playerId, int feedbackId, string grade, int points)
        {
            RoomPlayer player = Model.Players.FirstOrDefault(p => p.PlayerId == playerId && p.Joined);
            if (player == null) throw new ArgumentException("Unknown playerId");
            return client.RequestAsync("device.feedback", new BridgeParameters { device_id = player.DeviceId,
                round_id = Model.RoundId, play_epoch = Model.PlayEpoch, feedback_id = feedbackId,
                grade = grade, score = points });
        }
    }
}
