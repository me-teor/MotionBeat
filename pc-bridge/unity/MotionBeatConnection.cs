using System;
using System.Threading.Tasks;
using UnityEngine;

namespace MotionBeat.Communication
{
    public sealed class UnityBridgeJson : IBridgeJson
    {
        public string Serialize(BridgeEnvelope message) { return JsonUtility.ToJson(message); }
        public BridgeEnvelope Deserialize(string value) { return JsonUtility.FromJson<BridgeEnvelope>(value); }
    }

    // Put this on an existing GameObject in A's project. No UI or audio is created.
    public sealed class MotionBeatConnection : MonoBehaviour
    {
        public string Host = "127.0.0.1";
        public int Port = 17890;
        public bool AutoConnect = true;
        public int MessagesPerFrame = 128;
        private MotionBeatClient client;
        public MotionBeatClient Client { get { return client ?? (client = new MotionBeatClient(new UnityBridgeJson())); } }
        public event Action<string> ConnectionError;

        private async void Start()
        { if (AutoConnect) { try { await ConnectAsync(); } catch (Exception e) { ConnectionError?.Invoke(e.Message); } } }
        private void Update() { client?.Pump(MessagesPerFrame); }
        private async void OnDestroy()
        { if (client != null) { try { await client.DisconnectAsync(); } catch (Exception e) { Debug.LogWarning(e.Message); } } }
        public Task ConnectAsync() { return Client.ConnectAsync(Host, Port); }
        public Task DisconnectAsync() { return Client.DisconnectAsync(); }

        // A supplies the two DSP observations; this method only converts clocks.
        public static double ScheduledDspToLocalMs(double scheduledDspSeconds, double observedDspSeconds, double localObservationMs)
        {
            double result = localObservationMs + (scheduledDspSeconds - observedDspSeconds) * 1000;
            if (double.IsNaN(result) || double.IsInfinity(result)) throw new ArgumentException("Invalid audio clock observation");
            return result;
        }
    }
}
