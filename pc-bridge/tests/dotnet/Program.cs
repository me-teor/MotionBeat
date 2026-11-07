using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading.Tasks;
using MotionBeat.Communication;

static class Program
{
    static int checks;
    static void Check(bool value, string name)
    { if (!value) throw new Exception("FAIL: " + name); checks++; Console.WriteLine("PASS: " + name); }
    static BridgeData Ready(int id, long gen = 1)
    { return new BridgeData { device_id = id.ToString("X16"), name = "Watch", ready = true,
        connection_gen = gen, sync = new SyncInfo { quality = "GOOD" } }; }
    static RoomModel ReadyRoom()
    {
        var room = new RoomModel();
        for (int i = 1; i <= 2; i++)
        {
            string id = i.ToString("X16");
            room.DeviceReady(Ready(i), 0);
            room.Apply(id, "JOIN", 0, 0); room.Apply(id, "READY", 0, 0);
        }
        return room;
    }
    static void DomainChecks()
    {
        var room = ReadyRoom();
        string one = 1.ToString("X16"), two = 2.ToString("X16");
        Check(room.Find(one).PlayerId != room.Find(two).PlayerId, "unique player IDs");
        Check(room.Apply(one, "START", 0, 0).RequestGameDecision && room.Phase == RoomPhase.LOBBY,
              "start only requests A's decision");
        Check(!room.Apply(two, "START", 0, 0).RequestGameDecision, "simultaneous start request is idempotent");
        room.PrepareStart(); room.CommitPlaying(1000, 0);
        var sample = new BridgeData { device_id = one, player_id = 1, connection_gen = 1 };
        Check(room.Admit(sample, 1010, 1012, false, out _, out double song) && song == 10, "raw sample maps to music anchor");
        Check(room.Apply(one, "PAUSE", 0, 0).Result == 4, "old round controls rejected");
        room.DeviceReady(Ready(3), 1100); room.Apply(3.ToString("X16"), "JOIN", 0, 0);
        Check(room.Find(3.ToString("X16")).Participation == "WAITING", "mid-round joins wait");
        Check(room.Apply(one, "PAUSE", 1, 0).RequestGameDecision && room.Phase == RoomPhase.PLAYING,
              "pause does not control music itself");
        room.CommitPaused();
        Check(!room.Admit(sample, 1110, 1111, false, out _, out _), "pause rejects input");
        room.PrepareResume(); room.CommitPlaying(2000, 500);
        Check(room.PlayEpoch == 1 && !room.Admit(sample, 1999, 2001, false, out _, out _), "resume rejects old segment samples");
        sample.round_id = 1; sample.play_epoch = 0; sample.event_id = 4;
        Check(!room.Admit(sample, 2010, 2011, true, out _, out _), "old action epoch rejected");
        sample.play_epoch = 1;
        Check(room.Admit(sample, 2010, 2011, true, out _, out _) && !room.Admit(sample, 2010, 2011, true, out _, out _),
              "action IDs are deduplicated");
        room.DeviceOffline(one, 2);
        Check(room.Phase == RoomPhase.PLAYING && room.Find(two).Connected, "one offline player does not pause everyone");
        var restored = Ready(1, 3); restored.recovered = true; restored.offline_duration_ms = 1000;
        room.DeviceReady(restored, 2500);
        Check(room.Find(one).PlayerId == 1 && room.Find(one).Participation == "ACTIVE", "short reconnect preserves membership");
        Check(!room.Admit(sample, 2510, 2511, false, out _, out _), "old connection generation rejected");
        sample.connection_gen = 3;
        Check(room.Admit(sample, 2510, 2511, false, out _, out _), "restored generation admitted");
        room.DeviceOffline(one, 4); restored.connection_gen = 5; restored.offline_duration_ms = 31000;
        room.DeviceReady(restored, 3000);
        Check(!room.Find(one).Joined, "expired reconnect does not silently restore participation");
        room.Apply(one, "JOIN", 0, 0);
        Check(room.Find(one).PlayerId > 2 && room.Find(one).Participation == "WAITING", "expired player rejoins with a fresh ID");
        room.BridgeLost();
        Check(room.Phase == RoomPhase.PAUSED, "bridge loss closes input gate");
        Check(!room.Admit(sample, double.NaN, 3000, false, out _, out _), "nonfinite sample time rejected");
        Check(MotionBeatConnection.ScheduledDspToLocalMs(11, 10, 1000) == 2000, "DSP anchor conversion needs no audio ownership");
        var codec = new UnityBridgeJson();
        string encoded = codec.Serialize(new BridgeEnvelope { kind = "request", @params = room.Snapshot() });
        Check(encoded.Contains("\"params\"") && codec.Deserialize(encoded).@params.players != null,
              "DTO field names round trip through JSON codec shim");
    }

    static async Task IntegrationChecks(int port)
    {
        var client = new MotionBeatClient(new UnityBridgeJson());
        var model = new RoomModel();
        var counts = new Dictionary<string, int>();
        var decisions = new List<string>();
        var opReplies = new List<Task>();
        client.Disconnected += reason => model.BridgeLost();
        client.EventReceived += envelope => {
            BridgeData d = envelope.data;
            if (envelope.name == "device.ready") model.DeviceReady(d, envelope.received_local_ms);
            else if (envelope.name == "device.offline" || envelope.name == "device.closed") model.DeviceOffline(d.device_id, d.connection_gen);
            else if (envelope.name == "imu.sample")
            {
                if (client.ClockSynchronized && model.Admit(d, d.pc_ms + client.BridgeToLocalOffsetMs, MotionBeatClient.NowMs,
                                                           false, out _, out _))
                { counts[d.device_id] = counts.TryGetValue(d.device_id, out int n) ? n + 1 : 1; }
            }
            else if (envelope.name == "player.op")
            {
                OperationDecision decision = model.Apply(d.device_id, d.op, d.round_id, d.play_epoch);
                if (decision.RequestGameDecision) decisions.Add(decision.Operation);
                opReplies.Add(client.RequestAsync("op.result", new BridgeParameters { operation_id = d.operation_id,
                    result = decision.Result, round_id = model.RoundId, play_epoch = model.PlayEpoch }));
            }
        };
        Func<Task, Task> pumpUntil = async task => {
            double deadline = MotionBeatClient.NowMs + 8000;
            while (!task.IsCompleted)
            { if (MotionBeatClient.NowMs > deadline) throw new TimeoutException("Harness task timed out"); client.Pump(); await Task.Delay(5); }
            await task; client.Pump();
        };
        Func<int, Task> pumpFor = async duration => {
            double until = MotionBeatClient.NowMs + duration;
            while (MotionBeatClient.NowMs < until) { client.Pump(); await Task.Delay(5); }
        };
        try
        {
            await client.ConnectAsync(port: port); client.Pump();
            Check(client.ClockSynchronized, "C# to Python clock synchronization");
            await client.RequestAsync("state.snapshot", model.Snapshot());
            BridgeEnvelope scan = await client.RequestAsync("scan.start", new BridgeParameters { seconds = .01 });
            Check(scan.result.devices.Length == 2, "two virtual watches discovered over real TCP");
            foreach (BridgeData found in scan.result.devices)
            {
                BridgeEnvelope connected = await client.RequestAsync("device.connect", new BridgeParameters { discovery_id = found.discovery_id });
                client.Pump(); model.DeviceReady(connected.result, MotionBeatClient.NowMs);
                model.Apply(connected.result.device_id, "JOIN", 0, 0);
                model.Apply(connected.result.device_id, "READY", 0, 0);
            }
            string one = 1.ToString("X16"), two = 2.ToString("X16");
            await client.RequestAsync("state.snapshot", model.Snapshot());
            model.PrepareStart(); await client.RequestAsync("state.snapshot", model.Snapshot());
            model.CommitPlaying(MotionBeatClient.NowMs + 50, 0); await client.RequestAsync("state.snapshot", model.Snapshot());
            await pumpFor(300);
            Check(counts.ContainsKey(one) && counts.ContainsKey(two), "C# admits correctly attributed telemetry from both players");
            await client.RequestAsync("sim.drop_acks", new BridgeParameters { device_id = one, count = 1 });
            await client.RequestAsync("device.feedback", new BridgeParameters { device_id = one, round_id = 1,
                grade = "PERFECT", feedback_id = 1, score = 100 });
            BridgeData a = (await client.RequestAsync("sim.inspect", new BridgeParameters { device_id = one })).result;
            BridgeData b = (await client.RequestAsync("sim.inspect", new BridgeParameters { device_id = two })).result;
            Check(a.feedback_count == 1 && b.feedback_count == 0, "targeted feedback survives a lost ACK without duplicate effect");
            Task press = client.RequestAsync("sim.press", new BridgeParameters { device_id = one, op = "PAUSE" });
            await pumpUntil(press); await Task.WhenAll(opReplies);
            Check(decisions.SequenceEqual(new[] { "PAUSE" }) && model.Phase == RoomPhase.PLAYING,
                  "watch control is delivered once and waits for A's transition");
            model.CommitPaused(); await client.RequestAsync("state.snapshot", model.Snapshot());
            int pausedCount = counts.Values.Sum(); await pumpFor(150);
            Check(counts.Values.Sum() == pausedCount, "paused data cannot enter C's input path");
            model.PrepareResume(); await client.RequestAsync("state.snapshot", model.Snapshot());
            model.CommitPlaying(MotionBeatClient.NowMs + 50, 300); await client.RequestAsync("state.snapshot", model.Snapshot());
            await pumpFor(200);
            Check(counts.Values.Sum() > pausedCount && model.PlayEpoch == 1, "resume opens a fresh input epoch");
            int otherBefore = counts[two]; long gen = model.Find(one).ConnectionGeneration;
            await client.RequestAsync("sim.power", new BridgeParameters { device_id = one, on = false });
            await pumpFor(50);
            await client.RequestAsync("sim.power", new BridgeParameters { device_id = one, on = true, reboot = true });
            double end = MotionBeatClient.NowMs + 5000;
            while ((!model.Find(one).Connected || model.Find(one).ConnectionGeneration <= gen) && MotionBeatClient.NowMs < end)
                await pumpFor(20);
            Check(model.Find(one).Connected && model.Find(one).ConnectionGeneration > gen && counts[two] > otherBefore,
                  "reboot reconnects one member while the other keeps receiving");
            await client.DisconnectAsync(); client.Pump();
            Check(model.Phase == RoomPhase.PAUSED, "TCP loss pauses local admission without controlling audio");
            await Task.Delay(100);
            await client.ConnectAsync(port: port);
            foreach (BridgeData d in client.DevicesAfterAttach) model.DeviceReady(d, MotionBeatClient.NowMs);
            await client.RequestAsync("state.snapshot", model.Snapshot());
            Check(model.Phase == RoomPhase.PAUSED, "same client restores a full paused snapshot without auto-resume");
        }
        finally { await client.DisconnectAsync(); }
    }

    static async Task<int> Main(string[] args)
    {
        try
        {
            DomainChecks();
            if (args.Length == 2 && args[0] == "--port") await IntegrationChecks(int.Parse(args[1]));
            Console.WriteLine("CHECKS_PASSED=" + checks);
            return 0;
        }
        catch (Exception e) { Console.Error.WriteLine(e); return 1; }
    }
}
