"""把桥接收到的 IMU 样本转给 C++ 手势服务，并把识别结果作为 action.event 发布。

手势识别只保留在 algorithms/cpp 一份实现里：这里只是子进程 + 行协议，
协议见 algorithms/cpp/src/gesture_service.cpp。

行协议（写入）：device_id sequence timestamp_ms ax ay az gx gy gz
输出（读取）：  event <label> <start_ms> <end_ms> <peak_ms> <confidence>
"""

import asyncio
import shlex

LABELS = {"Up": "UP", "Down": "DOWN", "Left": "LEFT", "Right": "RIGHT"}


class GestureLink:
    def __init__(self, service_path, coordinate_config=None, on_event=None, log=None):
        self.service_path = service_path
        self.coordinate_config = coordinate_config
        self.on_event = on_event or (lambda *a: None)
        self.log = log or (lambda *a, **k: None)
        self._proc = None
        self._reader = None
        self._flusher = None
        self._dirty = asyncio.Event()
        self.context = {}
        self.invalid_lines = 0
        self.stderr_lines = 0

    @property
    def running(self):
        return self._proc is not None and self._proc.returncode is None

    async def start(self):
        if not self.service_path:
            raise ValueError("gesture service path is empty")
        args = [self.service_path]
        if self.coordinate_config:
            args += ["--coordinate-config", self.coordinate_config]
        self._proc = await asyncio.create_subprocess_exec(
            *args,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            limit=1 << 16,
        )
        self._reader = asyncio.create_task(self._read_events())
        self._flusher = asyncio.create_task(self._flush())
        self._stderr = asyncio.create_task(self._drain_stderr())
        self.log("gesture_service.started", path=self.service_path)

    def feed(self, device_id, sequence, timestamp_ms, accel_g, gyro_dps):
        """Non-blocking: queue one sample. Silently drops if the service is gone."""
        if not self.running:
            return
        stdin = self._proc.stdin
        if stdin is None or stdin.is_closing():
            return
        line = " ".join(
            [str(device_id), str(sequence), str(timestamp_ms)]
            + [f"{v:.6f}" for v in accel_g]
            + [f"{v:.6f}" for v in gyro_dps]
        )
        try:
            stdin.write(line.encode() + b"\n")
        except (BrokenPipeError, ConnectionResetError):
            return
        self._dirty.set()

    async def _flush(self):
        while True:
            await self._dirty.wait()
            self._dirty.clear()
            stdin = self._proc.stdin if self._proc else None
            if stdin is None or stdin.is_closing():
                return
            try:
                await stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                return

    async def _drain_stderr(self):
        """必须持续读走 stderr：管道写满会让子进程阻塞在 write 上，进而停止处理 stdin。"""
        stderr = self._proc.stderr
        while True:
            line = await stderr.readline()
            if not line:
                return
            self.stderr_lines += 1
            if self.stderr_lines <= 3:
                self.log("gesture_service.stderr", text=line.decode("utf-8", "replace").strip()[:200])

    async def _read_events(self):
        stdout = self._proc.stdout
        while True:
            line = await stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", "replace").strip()
            parts = text.split()
            if len(parts) != 6 or parts[0] != "event":
                self.invalid_lines += 1
                continue
            try:
                label = parts[1]
                start_ms = int(parts[2])
                end_ms = int(parts[3])
                peak_ms = int(parts[4])
                confidence = float(parts[5])
            except ValueError:
                self.invalid_lines += 1
                continue
            action = LABELS.get(label)
            if action is None:
                continue
            try:
                self.on_event(action, start_ms, end_ms, peak_ms, confidence)
            except Exception as exc:          # 回调异常不能打断读循环
                self.log("gesture_service.callback_error", error=str(exc))

    async def close(self):
        for task in (self._flusher, self._reader, self._stderr):
            if task is not None:
                task.cancel()
        if self._proc is not None:
            try:
                self._proc.stdin.close()
            except Exception:
                pass
            try:
                await asyncio.wait_for(self._proc.wait(), 2.0)
            except asyncio.TimeoutError:
                self._proc.kill()
                await self._proc.wait()
        self._proc = None


def service_args(path):
    """Allow an absolute path plus optional arguments in one config string."""
    return shlex.split(path) if path else []
