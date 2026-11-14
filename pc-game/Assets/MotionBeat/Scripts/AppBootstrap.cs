using System;
using System.Collections.Generic;
using System.IO;
using MotionBeat.Adapters;
using MotionBeat.Communication;
using MotionBeat.Core;
using MotionBeat.Game;
using MotionBeat.Simulation;
using UnityEngine;

namespace MotionBeat.Runtime
{
    public sealed class AppBootstrap : MonoBehaviour
    {
        public static AppBootstrap Instance { get; private set; }
        public MockRoomService Room { get; private set; }
        public SongLibrary Songs { get; private set; }
        public IPreparationService Preparation => Songs;
        public MusicPlayback Music { get; private set; }
        public RhythmSession Rhythm { get; private set; }
        public GameFlowController Flow { get; private set; }
        public event Action Updated;
        public IReadOnlyList<string> RecentEvents => events.AsReadOnly();
        public CommandAck LastAck { get; private set; }
        public string LastMessage { get; private set; } = "曲库加载中；点击连接练习房间";
        public float CountdownRemaining => Flow.State == GameState.Ready ? Mathf.Max(0, readyUntil - Time.realtimeSinceStartup) : 0;
        private readonly List<string> events = new List<string>();
        private float readyUntil;
        private ControlCommand lastCommand;
        private bool initialized;
        private int gestureSequence;
        private BridgeActionInput bridgeInput;
        private readonly bool[,] virtualHeld = new bool[4, 2];
        [Header("桥接输入")]
        [SerializeField] private bool useBridgeInput = false;
        [SerializeField] private string bridgeHost = "127.0.0.1";
        [SerializeField] private int bridgePort = 17890;

        [RuntimeInitializeOnLoadMethod(RuntimeInitializeLoadType.SubsystemRegistration)]
        private static void ResetStatics() { Instance = null; }
        // 接入真实手环：桥接侧已完成手势识别，这里只负责把 action.event 交给 RhythmSession。
        private void AttachBridgeInput(string envBridge)
        {
            var host = bridgeHost;
            var port = bridgePort;
            if (!string.IsNullOrEmpty(envBridge) && envBridge != "1" &&
                !envBridge.Equals("on", StringComparison.OrdinalIgnoreCase))
            {
                var parts = envBridge.Split(':');
                host = parts[0];
                if (parts.Length > 1 && int.TryParse(parts[1], out var parsed)) port = parsed;
            }
            var go = new GameObject("BridgeInput");
            go.transform.SetParent(transform, false);
            var connection = go.AddComponent<MotionBeatConnection>();
            connection.Host = host; connection.Port = port; connection.AutoConnect = true;
            connection.ConnectionError += message => Log("桥接连接失败: " + message);
            var input = go.AddComponent<BridgeActionInput>();
            input.Connection = connection;
            bridgeInput = input;
            Log("桥接输入已启用: " + host + ":" + port);
        }

        public static AppBootstrap Ensure() => Instance != null ? Instance : new GameObject("MotionBeat App").AddComponent<AppBootstrap>();
        private void Awake()
        {
            if (Instance != null && Instance != this) { Destroy(gameObject); return; }
            Instance = this; DontDestroyOnLoad(gameObject);
            Room = new MockRoomService(); Songs = new SongLibrary();
            Music = new MusicPlayback(gameObject.AddComponent<AudioSource>());
            Flow = new GameFlowController(Room, Songs);
            Flow.Transitioned += OnTransition; Flow.Changed += OnSessionChanged;
            Songs.Changed += OnSongsChanged;
            initialized = true; Application.targetFrameRate = 60;
            StartCoroutine(Songs.Reload(Path.Combine(Application.streamingAssetsPath,"Songs")));
            Log("玩家轨道练习 / 临时评分 proposal-v2-hold / 房间与设备为 Mock");
            // 场景里只有 BootstrapEntry，AppBootstrap 是运行时 Ensure() 出来的，
            // 序列化开关在无头/脚本启动时改不到，因此也接受环境变量：
            //   MOTIONBEAT_BRIDGE=127.0.0.1:17890
            var envBridge = Environment.GetEnvironmentVariable("MOTIONBEAT_BRIDGE");
            if (useBridgeInput || !string.IsNullOrEmpty(envBridge)) AttachBridgeInput(envBridge);
        }
        public void ReloadSongs()
        {
            if (Flow.State != GameState.Idle && Flow.State != GameState.Lobby) return;
            Music.Reset(); Room.ClearReady();
            StartCoroutine(Songs.Reload(Path.Combine(Application.streamingAssetsPath,"Songs")));
        }
        public void SelectSong(int direction)
        {
            if ((Flow.State != GameState.Idle && Flow.State != GameState.Lobby) || Songs.Loading || Songs.Entries.Count == 0) return;
            Music.Reset(); Room.ClearReady();
            int index = (Songs.SelectedIndex + direction + Songs.Entries.Count) % Songs.Entries.Count;
            StartCoroutine(Songs.Select(index));
        }
        private void OnSongsChanged() { LastMessage = Songs.Description; Updated?.Invoke(); }
        private void Update()
        {
            if (!initialized || Instance != this) return;
            if (Flow.State == GameState.Ready && Time.realtimeSinceStartup >= readyUntil)
                Send(CommandType.CompletePreparation, CommandSource.System);
            if (Flow.State != GameState.Playing || Rhythm == null) return;
            for (int p = 0; p < 4; p++)
            {
                string player = "P" + (p + 1);
                for (int a = 0; a < 4; a++)
                    if (Input.GetKeyDown(PracticeKeyboard.Taps[p, a])) SubmitAction(player, PracticeKeyboard.TapActions[a]);
                for (int a = 0; a < 2; a++)
                {
                    if (Input.GetKeyDown(PracticeKeyboard.Rotations[p, a])) SubmitAction(player, PracticeKeyboard.RotationActions[a]);
                    Rhythm.SetHoldState(new PlayerContext(player, Flow.RoundId, Flow.PhaseId), PracticeKeyboard.RotationActions[a],
                        Input.GetKey(PracticeKeyboard.Rotations[p, a]) || virtualHeld[p, a], Music.SongMs);
                }
            }
            Rhythm.Advance(Music.SongMs);
            if (Music.SongMs >= Rhythm.EndTimeMs) Send(CommandType.SongFinished,CommandSource.System);
        }
        public GestureDisposition SubmitAction(string playerId, ActionCode action)
        {
            if (Flow.State != GameState.Playing || Rhythm == null) return GestureDisposition.Paused;
            double now = Music.SongMs;
            return Rhythm.Submit(new GestureEvent { gestureId = "key-"+(++gestureSequence),playerId=playerId,
                roundId=Flow.RoundId,phaseId=Flow.PhaseId,eventSongTimeMs=now,action=action,confidence=1,
                algorithmVersion="keyboard-v1" },now);
        }
        public GestureDisposition SetVirtualHold(string playerId, ActionCode action, bool pressed)
        {
            int player;
            if (playerId == null || playerId.Length != 2 || playerId[0] != 'P' ||
                !int.TryParse(playerId.Substring(1), out player) || player < 1 || player > 4)
                return GestureDisposition.Invalid;
            int direction = action == ActionCode.CIRCLE_CW ? 0 : action == ActionCode.CIRCLE_CCW ? 1 : -1;
            if (direction < 0) return GestureDisposition.Invalid;
            bool wasPressed = virtualHeld[player - 1, direction];
            virtualHeld[player - 1, direction] = pressed && Flow.State == GameState.Playing;
            if (pressed && !wasPressed) return SubmitAction(playerId, action);
            if (!pressed && Flow.State == GameState.Playing && Rhythm != null)
                return Rhythm.SetHoldState(new PlayerContext(playerId, Flow.RoundId, Flow.PhaseId), action,
                    Input.GetKey(PracticeKeyboard.Rotations[player - 1, direction]), Music.SongMs);
            return Flow.State == GameState.Playing ? GestureDisposition.Holding : GestureDisposition.Paused;
        }
        private void ClearVirtualHolds() { Array.Clear(virtualHeld, 0, virtualHeld.Length); }
        private void OnApplicationFocus(bool focused)
        {
            if (!focused && initialized && Flow.State == GameState.Playing)
                Send(CommandType.Pause,CommandSource.System,reason:"PC 窗口失焦，已暂停音乐与判定");
        }
        public void Connect()
        {
            if (Flow.State != GameState.Idle) return;
            bool any=false; foreach(var p in Room.GetSnapshot().Players) any |= p.Connected;
            if(!any) Room.AddNextPlayer();
            Send(CommandType.Initialize,CommandSource.System);
        }
        public void AddPlayer()
        {
            if (Flow.State == GameState.Idle || Flow.State == GameState.Error) return;
            var p=Room.AddNextPlayer(); LastMessage=p==null ? "模拟容量上限为 4 人" : p.DisplayName+" 已加入模拟房间";
            Log(LastMessage); Updated?.Invoke();
        }
        public void ToggleReady(string playerId)
        {
            var p=Room.GetSnapshot().Find(playerId);
            if(p!=null) Send(CommandType.SetReady,CommandSource.Player,playerId,!p.Ready);
        }
        public void DisconnectPlayer(string playerId) { Room.Disconnect(playerId); LastMessage=playerId+" 模拟断连"; Log(LastMessage); Updated?.Invoke(); }
        public CommandAck Send(CommandType type,CommandSource source=CommandSource.Host,string playerId=null,bool ready=false,string reason=null)
        {
            var p=Room.GetSnapshot().Find(playerId);
            lastCommand=new ControlCommand(Guid.NewGuid().ToString("N"),type,source,Flow.State,playerId,p?.ConnectionSessionId,Flow.RoundId,ready,reason);
            return Submit(lastCommand);
        }
        public CommandAck ReplayLast() => lastCommand==null ? null : Submit(lastCommand);
        private CommandAck Submit(ControlCommand command)
        {
            LastAck=Flow.Execute(command);
            LastMessage=(LastAck.IsReplay?"重复命令已去重 / ":"")+LastAck.Code+" / "+LastAck.Message;
            Log(LastMessage); Updated?.Invoke(); return LastAck;
        }
        private void OnTransition(StateTransition t)
        {
            if(t.To==GameState.Ready) readyUntil=Time.realtimeSinceStartup+3;
            if(t.To==GameState.Playing)
            {
                if(t.From==GameState.Pause) { Rhythm.Resume(Flow.PhaseId, Music.SongMs); Music.Resume(); }
                else
                {
                    Rhythm=new RhythmSession(Songs.Chart,Flow.RoundId,Flow.PhaseId,Flow.Snapshot().Participants,
                        new ProposalScoringPolicy(),new ScoreConfig("proposal-v2-hold"));
                    // 每次判定都回一次设备反馈（屏幕光斑 + 鼓点），连击由设备自己数
                    Rhythm.Judged+=OnJudged;
                    ClearVirtualHolds();
                    Music.Play(Songs.Clip);
                }
            }
            if(t.To==GameState.Pause) { Music.Pause(); Rhythm?.Pause(Music.SongMs); ClearVirtualHolds(); }
            if(t.To==GameState.Result || t.To==GameState.Error)
            {
                if(Rhythm!=null) { Rhythm.ApplyParticipants(Flow.Snapshot().Participants); Rhythm.Finish(Flow.Outcome); }
                Music.Stop();
                ClearVirtualHolds();
            }
            if(t.To==GameState.Lobby || t.To==GameState.Idle) { Music.Reset(); Rhythm=null; ClearVirtualHolds(); }
            Log(t.From+" → "+t.To+" / "+t.Reason);
        }
        // 桥接接入了哪几台手表，就让房间里对应几个玩家（P1、P2……），
        // 这样快照里的 players 才有真实的 device_id，桥接才能按玩家分设备推状态。
        public void OnBridgeDevices(IReadOnlyList<string> deviceIds)
        {
            if(deviceIds==null) return;
            for(int i=0;i<deviceIds.Count;i++)
            {
                var p=Room.Join(deviceIds[i],"玩家 "+(i+1));
                if(p==null) Log("桥接设备 "+deviceIds[i]+" 未能加入房间（容量已满？）");
                else Log("桥接设备 "+p.PlayerId+" ← "+deviceIds[i]);
            }
            Updated?.Invoke();
        }

        // 判定 → 设备反馈。桥接侧的 device.feedback 只负责转发，判定与计分不受影响。
        private void OnJudged(JudgmentResult judgment)
        {
            if(bridgeInput==null||judgment==null) return;
            string grade;
            switch(judgment.Grade)
            {
                case Grade.Perfect: grade="PERFECT"; break;
                case Grade.Great: grade="GREAT"; break;
                case Grade.Good: grade="GOOD"; break;
                default: grade="MISS"; break;
            }
            bridgeInput.SendFeedback(judgment.PlayerId,grade,judgment.ScoreDelta);
        }
        private void OnSessionChanged(SessionSnapshot snapshot) { Rhythm?.ApplyParticipants(snapshot.Participants); Updated?.Invoke(); }
        private void Log(string message)
        {
            events.Add(DateTime.Now.ToString("HH:mm:ss")+"  "+message);
            if(events.Count>30) events.RemoveAt(0); Debug.Log("[MotionBeat] "+message);
        }
        private void OnDestroy()
        {
            if(Instance!=this) return;
            initialized=false;
            if(Flow!=null) { Flow.Transitioned-=OnTransition; Flow.Changed-=OnSessionChanged; Flow.Dispose(); }
            Songs.Changed-=OnSongsChanged; Music.Reset(); Songs.Dispose(); Updated=null; Instance=null;
        }
    }
}
