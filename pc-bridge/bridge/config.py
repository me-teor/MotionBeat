"""Validated, dependency-free bridge configuration."""

from dataclasses import asdict, dataclass, fields
import json
import math
from pathlib import Path


@dataclass(frozen=True, slots=True)
class BridgeConfig:
    tcp_host: str = "127.0.0.1"
    tcp_port: int = 17890
    max_players: int = 2
    sample_hz: int = 50
    connect_timeout_s: float = 5.0
    ack_timeout_ms: int = 300
    max_retries: int = 2
    reconnect_window_s: float = 30.0
    scan_seconds: float = 2.0
    sync_period_s: float = 10.0
    sync_samples: int = 5
    sync_max_rtt_ms: float = 100.0
    silent_probe_ms: int = 3000
    probe_grace_ms: int = 2000
    imu_queue_size: int = 128
    command_queue_size: int = 32
    control_queue_size: int = 128
    event_queue_size: int = 2048
    json_line_limit: int = 16384
    request_timeout_s: float = 5.0
    feedback_ttl_ms: int = 300
    log_path: str = "logs/bridge.jsonl"
    # 手势识别服务（algorithms/cpp 的 gesture_service）。空表示不启用。
    gesture_service: str = ""
    gesture_coordinate_config: str = ""

    def __post_init__(self):
        if self.tcp_host != "127.0.0.1":
            raise ValueError("tcp_host must be 127.0.0.1; remote controllers are not supported")
        bounds = {"tcp_port": (0, 65535), "max_players": (1, 65535), "sample_hz": (10, 200),
                  "max_retries": (0, 10), "sync_samples": (1, 20), "json_line_limit": (512, 1048576)}
        for name in ("ack_timeout_ms", "silent_probe_ms", "probe_grace_ms", "imu_queue_size",
                     "command_queue_size", "control_queue_size", "event_queue_size", "feedback_ttl_ms"):
            bounds[name] = (1, 1000000)
        for name, (low, high) in bounds.items():
            value = getattr(self, name)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} must be an integer in [{low}, {high}]")
        for name in ("connect_timeout_s", "reconnect_window_s", "scan_seconds", "sync_period_s",
                     "sync_max_rtt_ms", "request_timeout_s"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be positive and finite")
        if not isinstance(self.log_path, str):
            raise ValueError("log_path must be a string (empty disables file logging)")

    @classmethod
    def load(cls, path=None):
        if path is None:
            return cls()
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("configuration must be a JSON object")
        unknown = set(data) - {f.name for f in fields(cls)}
        if unknown:
            raise ValueError(f"unknown configuration keys: {', '.join(sorted(unknown))}")
        return cls(**data)

    def public(self):
        return asdict(self)
