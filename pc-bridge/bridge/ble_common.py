"""Shared BLE identifiers and lazy optional dependency loading."""

SERVICE_UUID = "7d2c1000-4b65-4d42-8c10-48b5c93a0100"
TX_UUID = "7d2c1001-4b65-4d42-8c10-48b5c93a0100"
RX_UUID = "7d2c1002-4b65-4d42-8c10-48b5c93a0100"
INFO_UUID = "7d2c1003-4b65-4d42-8c10-48b5c93a0100"


class BleError(RuntimeError):
    """BLE transport, device or environment error."""


def load_bleak():
    """Keep offline codec commands and tests independent of Bluetooth packages."""
    try:
        from bleak import BleakClient, BleakScanner
    except ImportError as exc:
        raise BleError(
            'BLE dependencies unavailable. Install with: python -m pip install -e ".[ble]"'
        ) from exc
    return BleakScanner, BleakClient
