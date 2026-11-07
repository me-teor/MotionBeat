using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace MotionBeat.Communication
{
    // Engine independent. Call Pump from Unity Update; callbacks never touch UI on the reader thread.
    public sealed class MotionBeatClient
    {
        private readonly IBridgeJson json;
        private readonly object gate = new object();
        private readonly SemaphoreSlim writes = new SemaphoreSlim(1, 1);
        private readonly SemaphoreSlim lifecycle = new SemaphoreSlim(1, 1);
        private readonly Dictionary<string, TaskCompletionSource<BridgeEnvelope>> pending =
            new Dictionary<string, TaskCompletionSource<BridgeEnvelope>>();
        private readonly ConcurrentQueue<BridgeEnvelope> controls = new ConcurrentQueue<BridgeEnvelope>();
        private readonly ConcurrentQueue<BridgeEnvelope> telemetry = new ConcurrentQueue<BridgeEnvelope>();
        private TcpClient socket;
        private NetworkStream stream;
        private CancellationTokenSource stop;
        private Task reader, clockTask;
        private long requestSequence, generation;
        private int gapPending;
        private volatile bool connected;
        private double clockMeasuredAt;
        public readonly string ControllerId = Guid.NewGuid().ToString("N");
        public bool IsConnected { get { return connected; } }
        public bool ClockSynchronized { get; private set; }
        public double BridgeToLocalOffsetMs { get; private set; }
        public double ClockRttMs { get; private set; }
        public BridgeData[] DevicesAfterAttach { get; private set; } = new BridgeData[0];
        public event Action Connected;
        public event Action<string> Disconnected;
        public event Action<BridgeEnvelope> EventReceived;
        public static double NowMs { get { return Stopwatch.GetTimestamp() * 1000.0 / Stopwatch.Frequency; } }

        public MotionBeatClient(IBridgeJson codec) { json = codec ?? throw new ArgumentNullException(nameof(codec)); }

        public async Task ConnectAsync(string host = "127.0.0.1", int port = 17890)
        {
            if (host != "127.0.0.1") throw new ArgumentException("Only loopback is supported");
            await lifecycle.WaitAsync();
            try
            {
                if (connected) return;
                await CloseTransportAsync();
                while (controls.TryDequeue(out _)) { }
                while (telemetry.TryDequeue(out _)) { }
                long current = ++generation;
                stop = new CancellationTokenSource();
                socket = new TcpClient();
                Task connect = socket.ConnectAsync(host, port);
                if (await Task.WhenAny(connect, Task.Delay(5000)) != connect)
                {
                    socket.Close();
                    try { await connect; } catch { }
                    throw new TimeoutException("Bridge connect timed out");
                }
                await connect;
                stream = socket.GetStream();
                connected = true;
                NetworkStream input = stream;
                CancellationToken cancellation = stop.Token;
                reader = Task.Run(() => ReadLoopAsync(input, current, cancellation));
                BridgeEnvelope attach = await RequestAsync("controller.attach", new BridgeParameters { controller_id = ControllerId });
                DevicesAfterAttach = attach.result.devices ?? new BridgeData[0];
                await SynchronizeClockAsync();
                clockTask = Task.Run(() => RefreshClockAsync(cancellation));
                Enqueue(new BridgeEnvelope { name = "transport.connected", kind = "event" }, true);
            }
            catch
            {
                await CloseTransportAsync();
                throw;
            }
            finally { lifecycle.Release(); }
        }

        public async Task<BridgeEnvelope> RequestAsync(string method, BridgeParameters parameters = null)
        {
            string id = "r" + Interlocked.Increment(ref requestSequence);
            var completion = new TaskCompletionSource<BridgeEnvelope>(TaskCreationOptions.RunContinuationsAsynchronously);
            NetworkStream target;
            CancellationToken cancellation;
            lock (gate)
            {
                if (!connected || stream == null || stop == null) throw new IOException("Bridge disconnected");
                if (pending.Count >= 32) throw new IOException("Too many pending bridge requests");
                pending.Add(id, completion);
                target = stream;
                cancellation = stop.Token;
            }
            try
            {
                var request = new BridgeEnvelope { kind = "request", id = id, method = method,
                                                  @params = parameters ?? new BridgeParameters() };
                byte[] bytes = new UTF8Encoding(false, true).GetBytes(json.Serialize(request) + "\n");
                if (bytes.Length > 16384) throw new InvalidDataException("Request exceeds 16 KiB");
                await writes.WaitAsync(cancellation);
                try { await target.WriteAsync(bytes, 0, bytes.Length, cancellation); }
                finally { writes.Release(); }
                using (var timeout = CancellationTokenSource.CreateLinkedTokenSource(cancellation))
                {
                    Task delay = Task.Delay(5000, timeout.Token);
                    if (await Task.WhenAny(completion.Task, delay) != completion.Task)
                        throw new TimeoutException("Bridge request timed out: " + method);
                    timeout.Cancel();
                    BridgeEnvelope response = await completion.Task;
                    if (!response.ok) throw new IOException((response.error?.code ?? "ERROR") + ": " + response.error?.message);
                    return response;
                }
            }
            finally { lock (gate) { pending.Remove(id); } }
        }

        private async Task ReadLoopAsync(NetworkStream input, long current, CancellationToken cancellation)
        {
            string reason = "Bridge disconnected";
            var utf8 = new UTF8Encoding(false, true);
            var line = new List<byte>(1024);
            byte[] buffer = new byte[4096];
            try
            {
                while (!cancellation.IsCancellationRequested)
                {
                    int count = await input.ReadAsync(buffer, 0, buffer.Length, cancellation);
                    if (count == 0) throw new EndOfStreamException("Bridge closed the connection");
                    for (int i = 0; i < count; i++)
                    {
                        if (line.Count + 1 > 16384) throw new InvalidDataException("Incoming line exceeds 16 KiB");
                        if (buffer[i] != 10) { line.Add(buffer[i]); continue; }
                        double receivedAt = NowMs;
                        BridgeEnvelope message = json.Deserialize(utf8.GetString(line.ToArray()));
                        line.Clear();
                        if (message == null || message.v != 1) throw new InvalidDataException("Invalid bridge envelope");
                        message.received_local_ms = receivedAt;
                        if (message.kind == "response" && message.stage == "result")
                        {
                            TaskCompletionSource<BridgeEnvelope> waiter;
                            lock (gate) { pending.TryGetValue(message.id ?? "", out waiter); }
                            waiter?.TrySetResult(message);
                        }
                        else if (message.kind == "event")
                            Enqueue(message, message.name != "imu.sample" && message.name != "action.event");
                        else if (message.kind == "error") throw new IOException(message.error?.message ?? "Bridge error");
                    }
                }
            }
            catch (Exception error) { reason = error.Message; }
            finally { MarkDisconnected(reason, current); }
        }

        private void Enqueue(BridgeEnvelope message, bool critical)
        {
            if (critical)
            {
                if (controls.Count >= 128) { MarkDisconnected("Control queue overflow", generation); return; }
                controls.Enqueue(message);
            }
            else
            {
                if (telemetry.Count >= 2048)
                {
                    telemetry.TryDequeue(out BridgeEnvelope lost);
                    if (Interlocked.Exchange(ref gapPending, 1) == 0)
                        Enqueue(new BridgeEnvelope { kind = "event", name = "data.gap",
                            data = new BridgeData { device_id = lost?.data?.device_id, reason = "Unity telemetry queue overflow" } }, true);
                }
                telemetry.Enqueue(message);
            }
        }

        public void Pump(int maxMessages = 128)
        {
            for (int i = 0; i < maxMessages; i++)
            {
                if (!controls.TryDequeue(out BridgeEnvelope message) && !telemetry.TryDequeue(out message)) break;
                if (message.name == "data.gap") Interlocked.Exchange(ref gapPending, 0);
                if (message.name == "transport.connected") Connected?.Invoke();
                else if (message.name == "transport.disconnected") Disconnected?.Invoke(message.data?.reason ?? "Disconnected");
                else EventReceived?.Invoke(message);
            }
            if (ClockSynchronized && NowMs - clockMeasuredAt > 30000) ClockSynchronized = false;
        }

        private void MarkDisconnected(string reason, long current)
        {
            bool notify;
            lock (gate)
            {
                if (current != generation) return;
                notify = connected;
                connected = false;
                ClockSynchronized = false;
                stop?.Cancel();
                socket?.Close();
                foreach (var item in pending.Values) item.TrySetException(new IOException(reason));
            }
            if (notify) controls.Enqueue(new BridgeEnvelope { kind = "event", name = "transport.disconnected",
                                                              data = new BridgeData { reason = reason } });
        }

        public async Task SynchronizeClockAsync()
        {
            double best = double.MaxValue, offset = 0;
            for (int i = 0; i < 5; i++)
            {
                double t1 = NowMs;
                BridgeEnvelope response = await RequestAsync("clock.sync", new BridgeParameters { client_t1 = t1 });
                BridgeData d = response.result;
                double t4 = response.received_local_ms;
                double rtt = (t4 - t1) - (d.server_t3 - d.server_t2);
                if (rtt >= 0 && rtt < best && rtt <= 100)
                {
                    best = rtt;
                    offset = ((t1 - d.server_t2) + (t4 - d.server_t3)) / 2;
                }
            }
            if (best == double.MaxValue) { ClockSynchronized = false; throw new IOException("Bridge clock sync failed"); }
            BridgeToLocalOffsetMs = offset;
            ClockRttMs = best;
            clockMeasuredAt = NowMs;
            ClockSynchronized = true;
        }

        private async Task RefreshClockAsync(CancellationToken cancellation)
        {
            try
            {
                while (!cancellation.IsCancellationRequested)
                {
                    await Task.Delay(10000, cancellation);
                    await SynchronizeClockAsync();
                }
            }
            catch (OperationCanceledException) { }
            catch (Exception e) { MarkDisconnected(e.Message, generation); }
        }

        public async Task DisconnectAsync()
        {
            await lifecycle.WaitAsync();
            try { await CloseTransportAsync(); }
            finally { lifecycle.Release(); }
        }

        private async Task CloseTransportAsync()
        {
            MarkDisconnected("Client disconnected", generation);
            if (reader != null) { try { await reader; } catch { } reader = null; }
            if (clockTask != null) { try { await clockTask; } catch { } clockTask = null; }
            stream = null;
            socket = null;
            stop?.Dispose();
            stop = null;
        }
    }
}
