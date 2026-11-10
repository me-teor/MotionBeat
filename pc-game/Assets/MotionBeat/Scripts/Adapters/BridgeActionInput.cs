using System;
using MotionBeat.Communication;
using MotionBeat.Core;
using MotionBeat.Runtime;
using UnityEngine;

namespace MotionBeat.Adapters
{
    // 把桥接发来的 action.event 转成游戏内的一次动作提交。
    //
    // 手势识别在桥接侧完成（algorithms/cpp 的 gesture_service），这里只做映射：
    //   event.data.player_id -> "P{n}"，event.data.action -> ActionCode。
    // 不持有游戏状态、不计算分数，判不判由 RhythmSession 决定。
    public sealed class BridgeActionInput : MonoBehaviour
    {
        public MotionBeatConnection Connection;
        public int MaxPlayers = 4;

        public int Accepted { get; private set; }
        public int Rejected { get; private set; }
        public string LastAction { get; private set; }

        private MotionBeatClient subscribed;

        private void Update()
        {
            var client = Connection != null ? Connection.Client : null;
            if (client == null || ReferenceEquals(client, subscribed)) return;
            if (subscribed != null) subscribed.EventReceived -= OnEvent;
            subscribed = client;
            subscribed.EventReceived += OnEvent;
        }

        private void OnDestroy()
        {
            if (subscribed != null) subscribed.EventReceived -= OnEvent;
            subscribed = null;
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
