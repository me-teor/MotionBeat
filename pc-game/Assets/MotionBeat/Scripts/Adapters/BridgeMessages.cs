using System;

namespace MotionBeat.Communication
{
    // Public fields keep these DTOs compatible with Unity JsonUtility.
    [Serializable] public class BridgeEnvelope
    {
        public int v = 1;
        public string kind, id, method, stage, name;
        public bool ok;
        public BridgeParameters @params;
        public BridgeData data, result;
        public BridgeError error;
        [NonSerialized] public double received_local_ms;
    }
    [Serializable] public class BridgeError { public string code, message; }
    [Serializable] public class BridgeParameters
    {
        public string controller_id, discovery_id, device_id, mode = "RAW_IMU", state, grade, operation_id, op;
        public int sample_hz = 50, range_profile, player_id, feedback_id, score, result, play_epoch, count;
        public long round_id, revision;
        public double client_t1, seconds = 2;
        public bool stream, on, reboot;
        public GameSnapshot game;
        public PlayerSnapshot[] players;
    }
    [Serializable] public class GameSnapshot
    {
        public string state = "LOBBY";
        public long round_id;
        public int play_epoch;
    }
    [Serializable] public class PlayerSnapshot
    {
        public string device_id, participation;
        public int player_id;
        public bool joined, ready, connected;
    }
    [Serializable] public class SyncInfo
    {
        public string quality;
        public double rtt_ms, offset_ms, measured_pc_ms;
    }
    [Serializable] public class BridgeData
    {
        public string device_id, discovery_id, address, name, reason, controller_id, operation_id, op, action;
        public string participation, quality;
        public bool ready, closed, state_applied, recovered, applied, simulated, powered, clock_reply;
        public int player_id, play_epoch, seq, event_id, confidence, feedback_id, feedback_count;
        public long connection_gen, round_id, revision, boot_id;
        public double pc_ms, received_pc_ms, server_ms, offline_since_ms, offline_duration_ms;
        public double client_t1, server_t2, server_t3, latency_p95_ms;
        public int[] acc_mg;
        public double[] gyro_dps;
        public SyncInfo sync;
        public BridgeData[] devices;
        public string[] errors;
    }
    public interface IBridgeJson
    {
        string Serialize(BridgeEnvelope message);
        BridgeEnvelope Deserialize(string json);
    }
}
