using System;
using System.Collections.Generic;
using System.IO;
using System.Threading.Tasks;
using MotionBeat.Communication;
using MotionBeat.Core;
using MotionBeat.Runtime;
using UnityEngine;

namespace MotionBeat.Adapters
{
    // 把桥接发来的 action.event 转成游戏内的一次动作提交，
    // 并在 AutoDrive 打开时承担「控制器」角色：接入、选设备、按游戏状态下发快照。
    //
    // 桥接只允许一个控制器连接，所以游戏必须是那个控制器；
    // 手势识别在桥接侧完成（algorithms/cpp 的 gesture_service）。
    public sealed class BridgeActionInput : MonoBehaviour
    {
        public MotionBeatConnection Connection;
        public bool AutoDrive = true;
        public int MaxPlayers = 4;
        [Tooltip("同时接入几台手表（每台对应一个 player_id）")]
        public int DeviceSlots = 2;

        public int Accepted { get; private set; }
        public int Rejected { get; private set; }
        public string LastAction { get; private set; }
        public string DeviceId { get; private set; }      // 第一台，兼容旧代码
        public IReadOnlyList<string> DeviceIds => deviceIds;

        private MotionBeatClient subscribed;
        private bool initializing;
        private bool attached;
        private bool ready;
        private float nextRetryAt;
        private float nextHealthCheckAt;
        private long revision;
        private long sentRound;          // 最近一次 state.snapshot 里用的 round_id
        private int sentEpoch = 1;       // 同上的 play_epoch（固定 1）
        private int feedbackSequence;
        private readonly List<string> deviceIds = new List<string>();
        private GameState lastState = (GameState)(-1);
        private string lastRound;
        private int lastPhase = -1;

        private void Update()
        {
            var client = Connection != null ? Connection.Client : null;
            if (client == null) return;
            if (!ReferenceEquals(client, subscribed))
            {
                if (subscribed != null) subscribed.EventReceived -= OnEvent;
                subscribed = client;
                subscribed.EventReceived += OnEvent;
            }
            if (AutoDrive && !initializing && !ready && Time.realtimeSinceStartup >= nextRetryAt)
            { initializing = true; _ = SetupAsync(); }
            if (ready)
            {
                SyncState();
                // 设备掉线后桥接会把连接释放，但适配器不知道；定期确认设备还在，
                // 不在了就退回未就绪状态，重新走扫描/接入。
                if (Time.realtimeSinceStartup >= nextHealthCheckAt)
                {
                    nextHealthCheckAt = Time.realtimeSinceStartup + 5f;
                    _ = CheckDeviceAsync();
                }
            }
        }

        private void OnDestroy()
        {
            if (subscribed != null) subscribed.EventReceived -= OnEvent;
            subscribed = null;
        }

        private async Task SetupAsync()
        {
            try
            {
                var client = Connection.Client;
                await Connection.ConnectAsync();
                // 控制器只有一个位置：只 attach 一次，失败重试时从扫描开始，
                // 否则会一直撞上 "controller is already attached"。
                if (!attached)
                {
                    // MotionBeatClient.RequestAsync 在 ok=false 时直接抛 IOException，
                    // 所以「已经被占用」要在 catch 里识别，而不是看返回值。
                    try
                    {
                        await client.RequestAsync("controller.attach",
                            new BridgeParameters { controller_id = client.ControllerId });
                        attached = true;
                    }
                    catch (Exception ex) when (ex.Message.IndexOf("already attached", StringComparison.OrdinalIgnoreCase) >= 0)
                    {
                        // 上一次 Play 会话的连接还没被桥接回收；当前连接是唯一控制端，继续即可。
                        Debug.Log("控制器已被占用，沿用当前连接继续接入");
                        attached = true;
                    }
                }

                int slots = Mathf.Clamp(DeviceSlots, 1, MaxPlayers);
                var ids = new List<string>();

                // 设备可能已经被桥接连上（此时它不再广播），先复用现有连接，
                // 扫不到不代表没有设备。
                var listed = await client.RequestAsync("device.list", new BridgeParameters());
                var existing = listed?.result?.devices;
                if (existing != null)
                {
                    foreach (var d in existing)
                    {
                        if (ids.Count >= slots) break;
                        if (!string.IsNullOrEmpty(d.device_id) && !ids.Contains(d.device_id)) ids.Add(d.device_id);
                    }
                }

                if (ids.Count < slots)
                {
                    var scan = await client.RequestAsync("scan.start", new BridgeParameters { seconds = 3 });
                    var devices = scan?.result?.devices;
                    if (devices != null)
                    {
                        foreach (var d in devices)
                        {
                            if (ids.Count >= slots) break;
                            // 扫描结果只有 discovery_id（连上之后才有 device_id），
                            // 所以这里不能按 device_id 过滤。
                            if (string.IsNullOrEmpty(d.discovery_id)) continue;
                            if (!string.IsNullOrEmpty(d.device_id) && ids.Contains(d.device_id)) continue;
                            try
                            {
                                var connected = await client.RequestAsync("device.connect",
                                    new BridgeParameters { discovery_id = d.discovery_id });
                                var id = connected?.result?.device_id;
                                if (!string.IsNullOrEmpty(id) && !ids.Contains(id)) ids.Add(id);
                            }
                            catch (Exception ex)
                            {
                                Debug.LogWarning("接入设备失败: " + d.device_id + " / " + ex.Message);
                            }
                        }
                    }
                }

                if (ids.Count == 0)
                {
                    Debug.LogWarning("桥接自动接入：没有发现设备，2 秒后重试");
                    initializing = false; nextRetryAt = Time.realtimeSinceStartup + 2f;
                    return;
                }

                deviceIds.Clear();
                deviceIds.AddRange(ids);
                DeviceId = deviceIds[0];
                ready = true;
                Debug.Log("桥接自动接入完成: " + string.Join(", ", deviceIds));
                AppBootstrap.Instance?.OnBridgeDevices(deviceIds);
            }
            catch (Exception e)
            {
                Debug.LogWarning("桥接自动接入失败: " + e.Message);
                initializing = false;
                nextRetryAt = Time.realtimeSinceStartup + 2f;
            }
        }

        private async Task CheckDeviceAsync()
        {
            try
            {
                var listed = await Connection.Client.RequestAsync("device.list", new BridgeParameters());
                var devices = listed?.result?.devices;
                bool all = devices != null;
                if (all)
                {
                    foreach (var id in deviceIds)
                    {
                        bool found = false;
                        foreach (var d in devices) if (d.device_id == id) { found = true; break; }
                        if (!found) { all = false; break; }
                    }
                }
                if (!all)
                {
                    Debug.LogWarning("设备已断开，重新扫描接入");
                    ready = false; attached = false; deviceIds.Clear(); DeviceId = null;
                    nextRetryAt = Time.realtimeSinceStartup + 1f;
                }
            }
            catch (Exception)
            {
                ready = false; attached = false;
                nextRetryAt = Time.realtimeSinceStartup + 1f;
            }
        }

        // 游戏状态变化时同步给桥接，桥接据此决定是否让设备推流。
        private void SyncState()
        {
            var app = AppBootstrap.Instance;
            if (app == null || app.Flow == null) return;
            if (app.Flow.State == lastState && app.Flow.RoundId == lastRound && app.Flow.PhaseId == lastPhase) return;
            lastState = app.Flow.State;
            lastRound = app.Flow.RoundId;
            lastPhase = app.Flow.PhaseId;
            _ = SendSnapshot(app.Flow.State, app.Flow.RoundId, app.Flow.PhaseId);
        }

        private async Task SendSnapshot(GameState state, string roundId, int phaseId)
        {
            try
            {
                // 固件按 (play_epoch, round_id) 判过期：新值必须不小于旧值。
                // 游戏侧的 RoundId 是每局从 1 开始的字符串，跨会话会比设备记住的小，
                // 因此这里用单调递增的 Unix 秒作为 round_id。
                long round = DateTimeOffset.UtcNow.ToUnixTimeSeconds();
                var participation = state == GameState.Playing ? "ACTIVE" : "WAITING";
                // 游戏侧的 Idle/Pause 与协议枚举不同名（协议没有 IDLE/PAUSE），必须映射。
                var wireState = BridgeStateName(state);
                var request = new BridgeParameters
                {
                    // 桥接侧 snapshot_revision 跨控制器会话保留，本地从 1 开始会撞
                    // "stale snapshot revision"；用毫秒时间戳保证单调递增。
                    revision = DateTimeOffset.UtcNow.ToUnixTimeMilliseconds(),
                    game = new GameSnapshot { state = wireState, round_id = round, play_epoch = 1 },
                    players = Players(participation)
                };
                var response = await Connection.Client.RequestAsync("state.snapshot", request);
                // FEEDBACK 要带同一套 (round_id, play_epoch)，否则设备按 STALE_CONTEXT 丢弃
                sentRound = round;
                sentEpoch = 1;
                var applied = response?.result != null && response.result.applied;
                var errors = response?.result?.errors;
                if (!applied)
                    Debug.LogWarning("state.snapshot 未生效: " + wireState +
                        (errors != null && errors.Length > 0 ? " / " + string.Join(";", errors) : ""));
                else
                    Debug.Log("state.snapshot 生效: " + wireState + " round=" + round);
            }
            catch (Exception e)
            {
                Debug.LogWarning("state.snapshot 失败: " + e.Message);
            }
        }

        /// <summary>
        /// 把一次判定转成 device.feedback 发给设备（屏幕动效 + 鼓点）。
        /// 判定本身不看返回值：反馈失败只影响观感，不能影响计分。
        /// </summary>
        public void SendFeedback(string playerId, string grade, int points)
        {
            if (!ready || Connection == null || Connection.Client == null) return;
            int index = PlayerIndex(playerId);
            if (index < 0 || index >= deviceIds.Count) return;
            var client = Connection.Client;
            var request = new BridgeParameters
            {
                device_id = deviceIds[index],
                round_id = sentRound,
                play_epoch = sentEpoch,
                feedback_id = (++feedbackSequence) & 0xFFFF,
                grade = grade,
                score = points
            };
            _ = SendFeedbackAsync(client, request);
        }

        private static async Task SendFeedbackAsync(MotionBeatClient client, BridgeParameters request)
        {
            try { await client.RequestAsync("device.feedback", request); }
            catch (Exception e) { Debug.LogWarning("device.feedback 失败: " + e.Message); }
        }

        private MotionBeat.Communication.PlayerSnapshot[] Players(string participation)
        {
            var list = new MotionBeat.Communication.PlayerSnapshot[deviceIds.Count];
            for (int i = 0; i < deviceIds.Count; i++)
                list[i] = new MotionBeat.Communication.PlayerSnapshot
                { device_id = deviceIds[i], player_id = i + 1, joined = true, participation = participation };
            return list;
        }

        // "P2" -> 1（deviceIds 下标）
        private static int PlayerIndex(string playerId)
        {
            if (string.IsNullOrEmpty(playerId) || playerId.Length < 2 || playerId[0] != 'P') return -1;
            return int.TryParse(playerId.Substring(1), out var n) ? n - 1 : -1;
        }

        private static string BridgeStateName(GameState state)
        {
            switch (state)
            {
                case GameState.Idle: return "LOBBY";
                case GameState.Lobby: return "LOBBY";
                case GameState.Ready: return "READY";
                case GameState.Playing: return "PLAYING";
                case GameState.Pause: return "PAUSED";
                case GameState.Result: return "RESULT";
                default: return "LOBBY";
            }
        }

        private void OnEvent(BridgeEnvelope envelope)
        {
            if (envelope == null || envelope.kind != "event" || envelope.name != "action.event") return;
            var data = envelope.data;
            if (data == null) return;

            if (data.player_id < 1 || data.player_id > MaxPlayers) { Rejected++; return; }
            if (!TryParse(data.action, out var action)) { Rejected++; return; }

            var app = AppBootstrap.Instance;
            if (app == null) return;

            LastAction = data.action;
            Debug.Log("收到手势: " + data.action + " conf=" + data.confidence + " player=" + data.player_id);
            var result = app.SubmitAction("P" + data.player_id, action);
            if (result == GestureDisposition.Hit || result == GestureDisposition.Holding) Accepted++;
            else Rejected++;
        }

        // 只接受协议里定义的 8 个方向；旋转类动作需要按住语义，暂不从这里提交。
        private static bool TryParse(string value, out ActionCode action)
        {
            switch (value)
            {
                case "UP": action = ActionCode.UP; return true;
                case "DOWN": action = ActionCode.DOWN; return true;
                case "LEFT": action = ActionCode.LEFT; return true;
                case "RIGHT": action = ActionCode.RIGHT; return true;
                case "UP_LEFT": action = ActionCode.UP_LEFT; return true;
                case "UP_RIGHT": action = ActionCode.UP_RIGHT; return true;
                case "DOWN_LEFT": action = ActionCode.DOWN_LEFT; return true;
                case "DOWN_RIGHT": action = ActionCode.DOWN_RIGHT; return true;
                default: action = ActionCode.UP; return false;
            }
        }
    }
}
