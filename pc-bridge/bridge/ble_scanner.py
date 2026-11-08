"""Finite, service-filtered discovery retaining the actual BLEDevice objects."""

import asyncio
from dataclasses import dataclass, field
import math
from uuid import uuid4

from .ble_common import BleError, SERVICE_UUID, load_bleak


def positive_seconds(value):
    if isinstance(value, bool):
        raise ValueError("duration must be positive and finite")
    result = float(value)
    if not math.isfinite(result) or result <= 0:
        raise ValueError("duration must be positive and finite")
    return result


@dataclass(frozen=True, slots=True)
class DiscoveredDevice:
    discovery_id: str
    address: str
    name: str | None
    rssi: int | None
    device: object = field(repr=False, compare=False)

    def public(self):
        return {"discovery_id": self.discovery_id, "address": self.address,
                "name": self.name, "rssi": self.rssi}


class DeviceScanner:
    def __init__(self, *, scanner_factory=None, sleep=asyncio.sleep):
        self._factory = scanner_factory
        self._sleep = sleep
        self._records = {}
        self._scanning = False

    async def scan(self, timeout=5.0) -> list[DiscoveredDevice]:
        timeout = positive_seconds(timeout)
        if self._scanning:
            raise BleError("a scan is already running")
        factory = self._factory or load_bleak()[0]
        self._scanning = True
        self._records = {}
        addresses = {}
        token = uuid4().hex[:12]
        accepting = True

        def detected(device, advertisement):
            if not accepting:
                return
            address = device.address
            key = address.casefold()
            services = {value.lower() for value in advertisement.service_uuids or []}
            if SERVICE_UUID not in services and key not in addresses:
                return
            previous_id = addresses.get(key)
            previous = self._records.get(previous_id)
            discovery_id = previous_id or f"scan-{token}-{len(addresses) + 1:03d}"
            name = advertisement.local_name or device.name or (previous.name if previous else None)
            record = DiscoveredDevice(discovery_id, address, name,
                                      advertisement.rssi, device)
            addresses[key] = discovery_id
            self._records[discovery_id] = record

        try:
            async with factory(detection_callback=detected, service_uuids=[SERVICE_UUID]):
                await self._sleep(timeout)
        except BaseException as exc:
            self._records.clear()
            if isinstance(exc, (asyncio.CancelledError, KeyboardInterrupt, SystemExit)):
                raise
            raise BleError(f"BLE scan failed: {exc}") from exc
        finally:
            accepting = False
            self._scanning = False
        return list(self._records.values())

    def resolve(self, discovery_id: str) -> DiscoveredDevice:
        try:
            return self._records[discovery_id]
        except KeyError as exc:
            raise BleError("unknown or stale discovery_id; scan again") from exc
