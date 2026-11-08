"""Low-volume lifecycle JSONL logging; raw samples are not written per frame."""

from datetime import datetime, timezone
import json
from pathlib import Path
import time


class EventLog:
    def __init__(self, path=""):
        self._file = None
        if path:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
            self._file = target.open("a", encoding="utf-8", buffering=1)

    def write(self, event, **data):
        if self._file:
            record = {"wall_time": datetime.now(timezone.utc).isoformat(),
                      "pc_mono_ms": time.monotonic() * 1000, "event": event, **data}
            self._file.write(json.dumps(record, ensure_ascii=True, allow_nan=False) + "\n")

    def close(self):
        if self._file:
            self._file.close()
            self._file = None
