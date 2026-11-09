#!/usr/bin/env python3
"""D→C 离线 IMU 数据适配模块 (C7.4.7-A2.3)

将 D 组 pc-bridge 通信记录转换为 C 组算法所需的标准 IMU 数据格式，
集成 A2.2 启动预热过滤和 A2.1 陀螺仪零偏估计。

录制格式 (JSONL):
    每行一个 JSON 对象，代表一个 D 组通信事件。
    事件类型: hello, imu_sample, sync_request, sync_response,
              status, ack, config, disconnect, reconnect

用法:
    from dc_offline_adapter import OfflineImuAdapter
    adapter = OfflineImuAdapter()
    result = adapter.adapt("record.jsonl")
    result.standard_df  # 标准 IMU DataFrame
    result.compensated_df  # 零偏补偿后 DataFrame

CLI:
    python dc_offline_adapter.py --record <record.jsonl> --output <dir>
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import pandas as pd

from startup_warmup_filter import (
    StartupWarmupConfig,
    StartupWarmupFilter,
    FilterResult,
    ImuSample,
)
from gyro_bias_estimator import GyroBiasEstimator, BiasEstimationResult


PARAM_VERSION = "A2.3-R4-Fix1-v1.4"
RECORD_FORMAT_VERSION = "1.0.0"

ACCEL_MG_TO_G = 1.0 / 1000.0
GYRO_DECI_DPS_TO_DPS = 1.0 / 10.0

STANDARD_COLUMNS = [
    "timestamp_ms",
    "device_id",
    "ax_g",
    "ay_g",
    "az_g",
    "gx_dps",
    "gy_dps",
    "gz_dps",
    "sequence",
    "boot_id",
    "connection_gen",
    "seq_ble",
]

VALID_EVENT_TYPES = {
    "hello",
    "imu_sample",
    "sync_request",
    "sync_response",
    "status",
    "ack",
    "config",
    "disconnect",
    "reconnect",
    "device_sync",
    "device_degraded",
    "data_gap",
}

IMU_EVENT_TYPES = {"imu_sample"}
CONTROL_EVENT_TYPES = VALID_EVENT_TYPES - IMU_EVENT_TYPES


class AdapterError(Exception):
    """适配器致命错误。"""
    pass


class EventKind(Enum):
    HELLO = "hello"
    IMU_SAMPLE = "imu_sample"
    SYNC_REQUEST = "sync_request"
    SYNC_RESPONSE = "sync_response"
    STATUS = "status"
    ACK = "ack"
    CONFIG = "config"
    DISCONNECT = "disconnect"
    RECONNECT = "reconnect"


@dataclass
class RecordEvent:
    event_type: str
    timestamp_pc_ms: float
    device_id: str
    seq: int | None = None
    device_ms: int | None = None
    pc_ms: float | None = None
    received_pc_ms: float | None = None
    connection_gen: int | None = None
    boot_id: int | None = None
    player_id: int = 0
    acc_mg: tuple[int, int, int] | None = None
    gyro_deci_dps: tuple[int, int, int] | None = None
    gyro_dps: tuple[float, float, float] | None = None
    sample_hz: float | None = None
    range_profile: str | None = None
    protocol_version: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)
    source_line: int | None = None
    raw_message: dict = field(default_factory=dict)
    source_format: str = "experimental_jsonl_v1"


@dataclass
class DeviceMapping:
    original_id: str
    alias: int
    first_seen_pc_ms: float
    boot_ids: list[int]
    connection_gens: list[int]


@dataclass
class SessionContext:
    device_id: str
    device_alias: int
    boot_id: int | None
    connection_gen: int
    sample_hz: float | None
    range_profile: str | None
    player_id: int
    has_hello: bool
    has_config: bool
    time_sync_quality: str
    diagnostics: list[str]


@dataclass
class SequenceInfo:
    seq_ble: int
    sequence: int
    is_wrap: bool
    is_duplicate: bool
    is_out_of_order: bool


@dataclass
class AdapterDiagnostics:
    total_events: int
    imu_events: int
    control_events: int
    devices_found: int
    events_with_missing_boot_id: int
    events_with_missing_device_ms: int
    seq_wraps: int
    seq_duplicates: int
    seq_out_of_order: int
    timestamp_gaps: int
    non_finite_values: int
    unit_warnings: list[str]
    context_warnings: list[str]


@dataclass
class AdapterResult:
    standard_df: pd.DataFrame
    filtered_df: pd.DataFrame
    compensated_df: pd.DataFrame | None
    device_mappings: dict[str, DeviceMapping]
    session_contexts: dict[str, SessionContext]
    diagnostics: AdapterDiagnostics
    warmup_result: FilterResult | None
    bias_result: BiasEstimationResult | None
    raw_record_sha256: str
    standard_data_sha256: str
    param_version: str
    segments: list[dict] = field(default_factory=list)
    sample_provenance: list[dict] = field(default_factory=list)
    source_format: str = "experimental_jsonl_v1"
    source_classification: str = "unknown"
    run_id: str | None = None
    run_dir: Path | None = None
    event_diagnostics: list[dict] = field(default_factory=list)
    integrity_state: dict = field(default_factory=dict)
    boot_id_contract: str = 'motionbeat_b_v1'

    def to_metadata(self) -> dict[str, Any]:
        return {
            "param_version": self.param_version,
            "run_id": self.run_id,
            "source_format": self.source_format,
            "source_classification": self.source_classification,
            "validation_scope": "offline_software_only",
            "segments": self.segments,
            "integrity_state": self.integrity_state,
            "boot_id_contract": self.boot_id_contract,
            "raw_record_sha256": self.raw_record_sha256,
            "standard_data_sha256": self.standard_data_sha256,
            "device_mappings": {
                k: {
                    "original_id": v.original_id,
                    "alias": v.alias,
                    "first_seen_pc_ms": v.first_seen_pc_ms,
                    "boot_ids": v.boot_ids,
                    "connection_gens": v.connection_gens,
                }
                for k, v in self.device_mappings.items()
            },
            "session_contexts": {
                k: {
                    "device_alias": v.device_alias,
                    "boot_id": v.boot_id,
                    "connection_gen": v.connection_gen,
                    "sample_hz": v.sample_hz,
                    "range_profile": v.range_profile,
                    "player_id": v.player_id,
                    "has_hello": v.has_hello,
                    "has_config": v.has_config,
                    "time_sync_quality": v.time_sync_quality,
                    "diagnostics": v.diagnostics,
                }
                for k, v in self.session_contexts.items()
            },
            "diagnostics": {
                "total_events": self.diagnostics.total_events,
                "imu_events": self.diagnostics.imu_events,
                "control_events": self.diagnostics.control_events,
                "devices_found": self.diagnostics.devices_found,
                "events_with_missing_boot_id": self.diagnostics.events_with_missing_boot_id,
                "events_with_missing_device_ms": self.diagnostics.events_with_missing_device_ms,
                "seq_wraps": self.diagnostics.seq_wraps,
                "seq_duplicates": self.diagnostics.seq_duplicates,
                "seq_out_of_order": self.diagnostics.seq_out_of_order,
                "timestamp_gaps": self.diagnostics.timestamp_gaps,
                "non_finite_values": self.diagnostics.non_finite_values,
                "unit_warnings": self.diagnostics.unit_warnings,
                "context_warnings": self.diagnostics.context_warnings,
            },
            "warmup_statistics": self.warmup_result.to_dict() if self.warmup_result else None,
            "bias_estimation": self.bias_result.to_dict() if self.bias_result else None,
        }


class OfflineRecordReader:
    """Read D TCP v1 or the explicitly experimental A2.3 JSONL format.

    The D envelope and original bytes remain recording evidence, not a newly
    invented D wire protocol. Absence is represented by None, never zero.
    """

    FORMATS = {'auto', 'd_tcp_v1', 'experimental_jsonl_v1'}

    def __init__(self, input_format='auto'):
        if input_format not in self.FORMATS:
            raise AdapterError(f'unknown input format: {input_format}')
        self.input_format = input_format
        self.detected_format = None

    def read(self, path):
        try:
            text = Path(path).read_text(encoding='utf-8')
        except OSError as exc:
            raise AdapterError(f'cannot read recording: {path}') from exc
        events = []
        for line_no, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                from dc_offline_contract import strict_json_loads
                obj = strict_json_loads(line)
            except (ValueError, TypeError) as exc:
                raise AdapterError(f'line {line_no}: invalid JSON') from exc
            if not isinstance(obj, dict):
                raise AdapterError(f'line {line_no}: object required')
            fmt = 'd_tcp_v1' if 'kind' in obj else 'experimental_jsonl_v1'
            if self.input_format != 'auto' and fmt != self.input_format:
                raise AdapterError(f'line {line_no}: input does not match {self.input_format}')
            if self.detected_format is not None and fmt != self.detected_format:
                raise AdapterError('mixed input formats require an explicit upstream recording conversion')
            self.detected_format = fmt
            event = self._tcp_event(obj, line_no) if fmt == 'd_tcp_v1' else self._parse_event(obj, line_no)
            event.source_line = line_no
            event.raw_message = obj
            event.source_format = fmt
            events.append(event)
        self.detected_format = self.detected_format or (self.input_format if self.input_format != 'auto' else 'experimental_jsonl_v1')
        return events

    def _tcp_event(self, obj, line_no):
        if type(obj.get('v')) is not int or obj['v'] != 1:
            raise AdapterError(f'line {line_no}: D TCP v1 required')
        kind = obj.get('kind')
        if kind == 'event':
            data = obj.get('data')
            if not isinstance(data, dict) or not isinstance(obj.get('name'), str):
                raise AdapterError(f'line {line_no}: invalid D event envelope')
            name = obj['name']
            translated = {'imu.sample': 'imu_sample', 'device.ready': 'device_ready',
                          'device.offline': 'disconnect', 'device.closed': 'disconnect',
                          'device.sync': 'device_sync', 'device.degraded': 'device_degraded',
                          'data.gap': 'data_gap'}.get(name, 'tcp_other')
            # bridge.hello is service metadata, never a device HELLO.
            normalized = dict(data, event_type=translated,
                              timestamp_pc_ms=data.get('received_pc_ms', data.get('server_ms')))
            if translated == 'imu_sample':
                # These are not per-sample fields of D's current TCP contract.
                # Preserve extensions in raw_message, but never let them override
                # authoritative TCP dps or invent a device lifecycle association.
                # Validate both representations if an experimental extension is present.
                normalized['gyro_deci_dps'] = data.get('gyro_deci_dps')
                normalized['boot_id'] = None
            ev = self._make_event(normalized, line_no, require_record_time=False)
            ev.extra.update(tcp_name=name, tcp_data=data)
            return ev
        if kind in ('request', 'response', 'error'):
            return RecordEvent('tcp_' + kind, None, '', extra={'tcp_envelope': obj})
        raise AdapterError(f'line {line_no}: unknown D TCP envelope kind')

    def _parse_event(self, obj, line_no):
        if obj.get('event_type') not in VALID_EVENT_TYPES:
            raise AdapterError(f'line {line_no}: missing or unknown event_type')
        return self._make_event(obj, line_no, require_record_time=True)

    def _make_event(self, obj, line_no, require_record_time):
        record_time = obj.get('timestamp_pc_ms')
        if require_record_time and record_time is None:
            raise AdapterError(f'line {line_no}: missing timestamp_pc_ms')
        device = obj.get('device_id')
        if require_record_time and device is None:
            raise AdapterError(f'line {line_no}: missing device_id')
        from dc_offline_contract import device_identity
        if device is not None:
            try:device = device_identity(device,tcp=not require_record_time)
            except ValueError as exc:raise AdapterError(f'line {line_no}: {exc}') from exc
        known = set(RecordEvent.__dataclass_fields__) | {'format_version'}
        extra = {k: v for k, v in obj.items() if k not in known}
        return RecordEvent(
            event_type=obj['event_type'], timestamp_pc_ms=record_time,
            device_id=(device or '').upper(), seq=obj.get('seq'),
            device_ms=obj.get('device_ms'), pc_ms=obj.get('pc_ms'),
            received_pc_ms=obj.get('received_pc_ms'),
            connection_gen=obj.get('connection_gen'), boot_id=obj.get('boot_id'),
            player_id=obj.get('player_id'), acc_mg=obj.get('acc_mg'),
            gyro_deci_dps=obj.get('gyro_deci_dps'), gyro_dps=obj.get('gyro_dps'),
            sample_hz=obj.get('sample_hz'), range_profile=obj.get('range_profile'),
            protocol_version=obj.get('protocol_version'), extra=extra,
        )


class UnitConverter:
    """Encoding-driven units; never infer units or hardware range from magnitude."""
    def __init__(self):
        self.warnings=[]

    def convert_imu(self,acc_mg,gyro_deci_dps,gyro_dps):
        from dc_offline_contract import axes
        try:
            acc=axes(acc_mg,True,'acc_mg')
            raw=axes(gyro_deci_dps,True,'gyro_deci_dps') if gyro_deci_dps is not None else None
            dps=axes(gyro_dps,False,'gyro_dps') if gyro_dps is not None else None
            if raw is None and dps is None:raise ValueError('missing gyro encoding')
            decoded=tuple(v/10 for v in raw) if raw is not None else None
            if decoded is not None and dps is not None and any(
                    not math.isclose(a,b,rel_tol=1e-9,abs_tol=1e-9) for a,b in zip(decoded,dps)):
                raise ValueError('gyro representations disagree')
            if dps is not None and 'source contract: gyro_dps already in dps' not in self.warnings:
                self.warnings.append('source contract: gyro_dps already in dps')
            return tuple(v/1000 for v in acc),dps if dps is not None else decoded
        except (ValueError,TypeError,OverflowError) as exc:
            raise AdapterError(str(exc)) from exc

    def check_already_converted(self,acc_mg):
        """Legacy advisory only. Not used for validation or unit selection."""
        if acc_mg is None:return False
        return all(abs(v)<=2 for v in acc_mg) and any(abs(v)>0 for v in acc_mg)


class DeviceIdMapper:
    """将 D 组 hex 设备 ID 映射为 C 组正整数别名。"""

    def __init__(self):
        self._mapping: dict[str, int] = {}
        self._next_alias: int = 1
        self._first_seen: dict[str, float] = {}
        self._boot_ids: dict[str, set[int]] = {}
        self._connection_gens: dict[str, set[int]] = {}

    def map(self, hex_id: str, timestamp_pc_ms: float = 0.0) -> int:
        from dc_offline_contract import device_identity,uint
        try:
            hex_id=device_identity(hex_id)
            if hex_id not in self._mapping:uint(self._next_alias,0xFFFFFFFF,'device_alias')
            if self._next_alias<1:raise ValueError('device_alias must be positive')
        except ValueError as exc:raise AdapterError(str(exc)) from exc
        if hex_id not in self._mapping:
            self._mapping[hex_id] = self._next_alias
            self._next_alias += 1
            self._first_seen[hex_id] = timestamp_pc_ms
            self._boot_ids[hex_id] = set()
            self._connection_gens[hex_id] = set()
        return self._mapping[hex_id]

    def record_boot_id(self, hex_id: str, boot_id: int | None):
        if boot_id is not None:
            self._boot_ids[hex_id.upper()].add(boot_id)

    def record_connection_gen(self, hex_id: str, connection_gen: int):
        self._connection_gens[hex_id.upper()].add(connection_gen)

    def to_mappings(self) -> dict[str, DeviceMapping]:
        result: dict[str, DeviceMapping] = {}
        for hex_id, alias in self._mapping.items():
            result[hex_id] = DeviceMapping(
                original_id=hex_id,
                alias=alias,
                first_seen_pc_ms=self._first_seen[hex_id],
                boot_ids=sorted(self._boot_ids[hex_id]),
                connection_gens=sorted(self._connection_gens[hex_id]),
            )
        return result


class SequenceHandler:
    """处理 BLE 序号：保留原始 seq，生成 C 组 sequence。"""

    BLE_SEQ_MODULO = 65536

    def __init__(self):
        self._per_device_seq: dict[str, int] = {}
        self._per_device_last_ble: dict[str, int | None] = {}
        self._per_device_sequence: dict[str, int] = {}
        self.wrap_count: int = 0
        self.duplicate_count: int = 0
        self.out_of_order_count: int = 0

    def process(self, device_id: str, seq_ble: int) -> SequenceInfo:
        device_id = device_id.upper()
        from dc_offline_contract import uint
        try:uint(seq_ble,65535,'seq16')
        except ValueError as exc:raise AdapterError(str(exc)) from exc

        last_ble = self._per_device_last_ble.get(device_id)
        is_wrap = False
        is_duplicate = False
        is_out_of_order = False

        if last_ble is not None:
            delta = (seq_ble - last_ble) % self.BLE_SEQ_MODULO
            if delta == 0:
                is_duplicate = True
                self.duplicate_count += 1
            elif delta > self.BLE_SEQ_MODULO // 2:
                is_out_of_order = True
                self.out_of_order_count += 1
            elif seq_ble < last_ble and delta < self.BLE_SEQ_MODULO // 2:
                is_wrap = True
                self.wrap_count += 1

        self._per_device_last_ble[device_id] = seq_ble

        if device_id not in self._per_device_sequence:
            self._per_device_sequence[device_id] = 0
        else:
            if not is_duplicate:
                self._per_device_sequence[device_id] += 1

        sequence = self._per_device_sequence[device_id]

        return SequenceInfo(
            seq_ble=seq_ble,
            sequence=sequence,
            is_wrap=is_wrap,
            is_duplicate=is_duplicate,
            is_out_of_order=is_out_of_order,
        )


class TimestampHandler:
    """处理时间戳：使用 device_ms 作为 C 组 timestamp_ms。"""

    def __init__(self):
        self._per_device_last_ms: dict[str, int] = {}
        self.gap_count: int = 0
        self.gap_threshold_ms: float = 100.0

    def process(
        self,
        device_id: str,
        device_ms: int | None,
        pc_ms: float | None,
        timestamp_pc_ms: float,
    ) -> tuple[int, str]:
        """返回 (timestamp_ms, time_domain)。"""
        device_id = device_id.upper()

        if device_ms is not None:
            ts = int(device_ms)
            domain = "device_unwrapped"
        elif pc_ms is not None:
            ts = int(pc_ms)
            domain = "pc_synchronized"
        else:
            ts = int(timestamp_pc_ms)
            domain = "pc_receive_only"

        last = self._per_device_last_ms.get(device_id)
        if last is not None and ts > last:
            gap = ts - last
            if gap > self.gap_threshold_ms:
                self.gap_count += 1

        self._per_device_last_ms[device_id] = ts

        return ts, domain


class SessionContextExtractor:
    """从事件流提取会话上下文。"""

    def __init__(self):
        self._contexts: dict[str, SessionContext] = {}

    def extract(
        self,
        events: list[RecordEvent],
        device_mapper: DeviceIdMapper,
    ) -> dict[str, SessionContext]:
        for ev in events:
            dev = ev.device_id.upper()
            if dev not in self._contexts:
                alias = device_mapper.map(dev, ev.timestamp_pc_ms)
                self._contexts[dev] = SessionContext(
                    device_id=dev,
                    device_alias=alias,
                    boot_id=ev.boot_id,
                    connection_gen=ev.connection_gen,
                    sample_hz=None,
                    range_profile=None,
                    player_id=ev.player_id,
                    has_hello=False,
                    has_config=False,
                    time_sync_quality="unknown",
                    diagnostics=[],
                )

            ctx = self._contexts[dev]

            if ev.event_type == "hello":
                ctx.has_hello = True
                if ev.boot_id is not None:
                    ctx.boot_id = ev.boot_id
                if ev.protocol_version is not None:
                    ctx.diagnostics.append(
                        f"protocol_version={ev.protocol_version}"
                    )

            if ev.event_type == "config":
                ctx.has_config = True
                if ev.sample_hz is not None:
                    ctx.sample_hz = ev.sample_hz
                if ev.range_profile is not None:
                    ctx.range_profile = ev.range_profile

            if ev.event_type == "sync_response":
                ctx.time_sync_quality = "synchronized"

            if ev.event_type == "reconnect":
                ctx.connection_gen = ev.connection_gen

            if ev.boot_id is not None:
                ctx.boot_id = ev.boot_id

            ctx.connection_gen = max(ctx.connection_gen, ev.connection_gen)

        for dev, ctx in self._contexts.items():
            if not ctx.has_hello:
                ctx.diagnostics.append("missing_hello: boot_id 可能不可靠")
            if not ctx.has_config:
                ctx.diagnostics.append("missing_config: sample_hz 未知")
            if ctx.boot_id is None:
                ctx.diagnostics.append("missing_boot_id: 无法区分启动周期")
            if ctx.time_sync_quality == "unknown":
                ctx.diagnostics.append("missing_time_sync: device_ms 可能未解绕")

        return self._contexts


CSV_COLUMNS = ['device_id', 'sequence', 'timestamp_ms', 'ax_g', 'ay_g',
               'az_g', 'gx_dps', 'gy_dps', 'gz_dps']


def _uint(value, maximum):
    return type(value) is int and 0 <= value <= maximum


def _json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode('utf-8')


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _diagnostic_bias(device_id, reason):
    return BiasEstimationResult(
        status='untrusted_context', bias_dps=(0.0, 0.0, 0.0), std_dps=(0.0, 0.0, 0.0),
        stationary_segment_count=0, valid_sample_count=0, valid_stationary_duration_ms=0,
        anomaly_reasons=[reason], param_version='A2.3-R1-gate', segments=[],
        device_id=device_id, raw_file_sha256='', data_content_sha256='', digest_source='not_estimated',
    )


@dataclass
class OfflineWarmupSummary:
    passed_df: pd.DataFrame
    original_count: int
    segment_statistics: list[dict]

    def to_dict(self):
        return {'passed_count': len(self.passed_df), 'original_count': self.original_count,
                'segments': self.segment_statistics, 'param_version': 'A2.3-R1-orchestration'}


class OfflineImuAdapter:
    """Offline orchestration. A2.1 and A2.2 implementations remain unchanged.

    `standard_df` remains an enriched in-memory view for existing Python users.
    Published CSVs are strictly nine columns; samples.jsonl carries provenance.
    Only a completed manifest in result.run_dir authorizes artifact consumption.
    """

    def __init__(self, warmup_config=None, bias_estimator=None, skip_warmup=False,
                 skip_bias=False, input_format='auto', source_classification=None,
                 gap_factor=5.0,dedup_window=4096,max_sync_age_ms=30000,boot_id_contract='motionbeat_b_v1'):
        self.warmup_config = warmup_config or StartupWarmupConfig()
        self.bias_estimator = bias_estimator or GyroBiasEstimator()
        self.skip_warmup = skip_warmup
        self.skip_bias = skip_bias
        if input_format not in OfflineRecordReader.FORMATS:
            raise AdapterError('unknown input format')
        if source_classification not in (None, 'synthetic', 'simulated_tcp', 'unknown'):
            raise AdapterError('R1 does not certify real hardware input')
        from dc_offline_contract import finite,SequenceAudit,uint
        try:
            if finite(gap_factor,'gap_factor')<=0 or finite(max_sync_age_ms,'max_sync_age_ms')<=0:
                raise ValueError('gap and sync age settings must be positive')
            SequenceAudit(dedup_window)
            uint(self.warmup_config.max_seen_seqs,65536,'A2.2 max_seen_seqs')
            if self.warmup_config.max_seen_seqs<1:raise ValueError('A2.2 cache must be positive')
        except ValueError as exc:raise AdapterError(str(exc)) from exc
        self.gap_factor,self.dedup_window,self.max_sync_age_ms=gap_factor,dedup_window,max_sync_age_ms
        from dc_offline_contract import BOOT_ID_CONTRACTS
        if boot_id_contract not in BOOT_ID_CONTRACTS:raise AdapterError('unknown boot identity contract')
        self.boot_id_contract=boot_id_contract
        self.input_format = input_format
        self.source_classification = source_classification

    @staticmethod
    def _new_context():
        return dict(boot=None, gen=None, config=None, config_epoch=0, confirmed=False,
                    has_hello=False, sync='unknown', sync_summary={}, closed=False, boundary=0)

    @staticmethod
    def _configuration(ev):
        hz, profile = ev.sample_hz, ev.range_profile
        mode = ev.extra.get('mode', 'RAW_IMU')
        if (type(hz) not in (int, float) or not math.isfinite(hz) or not 0 < hz <= 65535
                or not _uint(profile, 255)
                or not (mode == 'RAW_IMU' or (type(mode) is int and mode == 1))):
            return None
        return {'sample_hz': hz, 'range_profile': profile, 'mode': mode}

    def adapt(self, record_path, output_dir=None, *, run_id=None):
        import uuid
        record_path = Path(record_path).resolve(strict=True)
        raw_hash = self._compute_sha256_from_file(record_path)
        run_id = run_id or uuid.uuid4().hex
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,95}', run_id):
            raise AdapterError('unsafe run_id')
        run_dir = None
        if output_dir is not None:
            root = Path(output_dir).resolve()
            run_dir = root / run_id
            # Check resolved/equivalent paths before reserving or writing anything.
            for name in ('standard_imu.csv', 'filtered_imu.csv', 'compensated_imu.csv',
                         'adapter_metadata.json', 'samples.jsonl', 'events.jsonl', 'manifest.json'):
                self._check_input_target(record_path, run_dir / name)
            if root.exists() and not root.is_dir():
                raise AdapterError('output root is not a directory')
            root.mkdir(parents=True, exist_ok=True)
            try:
                run_dir.mkdir(exist_ok=False)  # Atomic exclusive reservation; never delete occupied runs.
            except OSError as exc:
                raise AdapterError(f'run path already occupied or unavailable: {run_dir}') from exc

        reader = OfflineRecordReader(self.input_format)
        events = reader.read(record_path)
        source = self.source_classification or ('synthetic' if reader.detected_format == 'experimental_jsonl_v1' else 'unknown')
        if reader.detected_format == 'd_tcp_v1' and any(
                e.extra.get('tcp_name') == 'bridge.hello' and e.extra.get('tcp_data', {}).get('simulated') is True for e in events):
            source = 'simulated_tcp'
        from dc_offline_contract import (SequenceAudit,validate_scalar_fields,fingerprint,
            sync_quality,boot_identity)
        converter,mapper,seqs=UnitConverter(),DeviceIdMapper(),SequenceHandler()
        audit=SequenceAudit(self.dedup_window)
        contexts,sessions,segments,active,requests={},{},[],{},{}
        rows,side,event_log=[],[],[]
        boot_filters,boot_counts,retired={},{},{}
        physical_boots,accepted_last_time={},{}
        initial_transport_hints,untrusted_boot_hints={},{}
        missing_boot=missing_time=nonfinite=gaps=0
        unit_warnings,context_warnings=[],[]

        def state_view(ctx):
            return {k:ctx[k] for k in ('boot','gen','closed','boundary','config_epoch','sync','confirmed')}

        def diagnostic(ev,accepted,reason,**fields):
            event_log.append(dict(source_line=ev.source_line,event_type=ev.event_type,
                device_id=ev.device_id,connection_gen=ev.connection_gen,accepted=accepted,reason=reason,**fields))

        def transition(ctx,dev,boot,gen):
            boot_changed=boot is not None and dev in physical_boots and boot!=physical_boots[dev]
            gen_changed=gen is not None and ctx['gen'] is not None and gen!=ctx['gen']
            candidate=dict(ctx)
            if boot_changed or gen_changed:
                candidate=self._new_context()
                candidate.update(config_epoch=ctx['config_epoch']+1,boundary=ctx['boundary']+1)
            if boot is not None:candidate['boot']=boot
            if gen is not None:candidate['gen']=gen
            return candidate,boot_changed,gen_changed

        def commit_lifecycle(dev,candidate,boot_changed,gen_changed):
            if boot_changed:
                old=physical_boots[dev]
                retired.setdefault(dev,set()).add(old)
                boot_filters.pop((dev,old),None);boot_counts.pop((dev,old),None)
                accepted_last_time.pop((dev,old),None)
                audit.retire_device_boot(dev,old)
            if gen_changed:audit.retire_other_connections(dev,candidate['gen'])
            contexts[dev]=candidate
            if candidate['boot'] is not None:physical_boots[dev]=candidate['boot']
            initial_transport_hints.pop(dev,None)
            if candidate['boot'] is not None:
                untrusted_boot_hints.pop((dev,candidate['gen']),None)

        for ev in events:
            dev=ev.device_id
            try:
                validate_scalar_fields(ev)
            except ValueError as exc:
                diagnostic(ev,False,str(exc));nonfinite+=1
                # Explicitly revoke an invalid configuration from the confirmed
                # current connection. This is not acceptance of its new values.
                current=contexts.get(dev)
                if (ev.event_type=='config' and current and type(ev.connection_gen) is int
                        and ev.connection_gen==current['gen']
                        and (ev.boot_id is None or ev.boot_id==current['boot'])):
                    current.update(confirmed=False,config=None,config_epoch=current['config_epoch']+1,
                                   boundary=current['boundary']+1)
                    event_log[-1]['effect']='current_configuration_confirmation_revoked'
                continue
            if ev.event_type=='tcp_request':
                envelope=ev.extra['tcp_envelope'];params=envelope.get('params',{})
                if envelope.get('method')=='device.configure' and isinstance(params,dict):
                    identity=params.get('device_id')
                    if isinstance(identity,str):
                        identity=identity.upper()
                        requests[envelope.get('id')]=(params,contexts.get(identity,{}).get('gen'))
                diagnostic(ev,True,'request_preserved');continue
            if ev.event_type=='tcp_response':
                envelope=ev.extra['tcp_envelope'];item=requests.get(envelope.get('id'))
                if item and envelope.get('stage')=='result':
                    requests.pop(envelope.get('id'),None)
                    params,request_gen=item;identity=params['device_id'].upper();current=contexts.get(identity)
                    result=envelope.get('result')
                    if (current and request_gen is not None and current['gen']==request_gen
                            and envelope.get('ok') is True and isinstance(result,dict) and result.get('configured') is True):
                        cfg=self._configuration(RecordEvent('config',None,identity,
                            sample_hz=params.get('sample_hz'),range_profile=params.get('range_profile'),
                            extra={'mode':params.get('mode','RAW_IMU')}))
                        current.update(config=cfg,confirmed=cfg is not None,
                            config_epoch=current['config_epoch']+1,boundary=current['boundary']+1)
                diagnostic(ev,True,'response_preserved');continue
            if not dev:
                diagnostic(ev,True,'service_metadata_not_device_lifecycle');continue

            alias=mapper.map(dev,ev.timestamp_pc_ms)
            ctx=contexts.get(dev,self._new_context())
            before=state_view(ctx)
            gen=ev.connection_gen
            rejection=None
            if gen is not None and ctx['gen'] is not None and gen<ctx['gen']:
                rejection='stale_connection_gen'
            if ev.boot_id is not None and ev.boot_id in retired.get(dev,set()):
                rejection='retired_boot'

            if ev.event_type!='imu_sample':
                kind=ev.event_type
                lifecycle=kind in ('hello','device_ready','reconnect')
                correlated=kind in ('config','disconnect','device_degraded','data_gap','device_sync','status','ack','sync_response')
                if lifecycle or correlated:
                    if gen is None:rejection=rejection or 'missing_connection_gen'
                    if kind in ('hello','device_ready') and ev.boot_id is None:
                        rejection=rejection or 'missing_boot_id'
                    if ev.boot_id is not None:
                        reliability=boot_identity(ev.boot_id,self.boot_id_contract)
                        if reliability['status']!='reliable':
                            rejection=rejection or 'unreliable_boot_identity'
                            if gen is not None:untrusted_boot_hints[(dev,gen)]=ev.boot_id
                    if correlated:
                        if gen is not None and (ctx['gen'] is None or gen>ctx['gen']):
                            rejection=rejection or 'unestablished_connection_gen'
                        if ev.boot_id is not None and ev.boot_id!=ctx['boot']:
                            rejection=rejection or 'boot_context_mismatch'
                else:
                    diagnostic(ev,True,'metadata_has_no_lifecycle_authority');continue
                if rejection:
                    # Legacy initial HELLO remains a transport-only hint for old
                    # Python views; it cannot establish/retire a physical boot.
                    if (kind=='hello' and gen is None and ev.boot_id is not None
                            and dev not in physical_boots and ctx['gen'] is None
                            and ev.source_format=='experimental_jsonl_v1'):
                        initial_transport_hints[dev]=ev.boot_id
                    diagnostic(ev,False,rejection,state_before=before,state_after=state_view(ctx))
                    continue
                if lifecycle:
                    candidate,boot_changed,gen_changed=transition(ctx,dev,ev.boot_id,gen)
                    if kind in ('hello','device_ready'):
                        candidate.update(has_hello=True,closed=False)
                        if kind=='device_ready':
                            summary=ev.extra.get('sync',{})
                            candidate['sync_summary']=dict(summary) if isinstance(summary,dict) else {}
                    else:candidate['boundary']+=1
                    commit_lifecycle(dev,candidate,boot_changed,gen_changed)
                    ctx=candidate
                elif kind=='config':
                    cfg=self._configuration(ev)
                    confirmed=ev.extra.get('confirmed') is True and cfg is not None
                    candidate=dict(ctx)
                    if cfg!=ctx['config'] or confirmed!=ctx['confirmed']:
                        candidate['config_epoch']+=1;candidate['boundary']+=1
                    candidate.update(config=cfg,confirmed=confirmed)
                    contexts[dev]=ctx=candidate
                elif kind=='disconnect':
                    ctx=dict(ctx);ctx.update(closed=True,boundary=ctx['boundary']+1);contexts[dev]=ctx
                elif kind in ('device_degraded','data_gap'):
                    ctx=dict(ctx);ctx['boundary']+=1
                    if kind=='device_degraded':ctx['sync_summary']={'quality':'DEGRADED'}
                    contexts[dev]=ctx
                elif kind=='device_sync':
                    ctx=dict(ctx);ctx['sync_summary']=dict(ev.extra);contexts[dev]=ctx
                observed=None
                if kind in ('status','ack','sync_response') and ctx['boot'] is not None:
                    decision=audit.preview((dev,ctx['boot'],gen),ev.seq,fingerprint(ev))
                    observed=dict(decision.result)
                    if decision.result['status']=='new':audit.commit(decision)
                    else:
                        diagnostic(ev,False,decision.result['status'],sequence_diagnostics=observed,
                            state_before=before,state_after=state_view(ctx));continue
                diagnostic(ev,True,'accepted_control',sequence_diagnostics=observed,
                    state_before=before,state_after=state_view(ctx))
                continue

            # OBSERVATION: no trusted lifecycle, sequence, time or warmup writes.
            try:
                acc,gyro=converter.convert_imu(ev.acc_mg,ev.gyro_deci_dps,ev.gyro_dps)
            except AdapterError as exc:
                diagnostic(ev,False,str(exc));nonfinite+=1;continue
            boot=ev.boot_id
            associated=boot is not None and gen is not None
            if boot is None and gen is not None and gen==ctx['gen'] and ctx['boot'] is not None:
                boot=ctx['boot'];associated=True
            elif boot is None and (dev,gen) in untrusted_boot_hints:
                boot=untrusted_boot_hints[(dev,gen)];associated=False
            elif boot is None and dev in initial_transport_hints:
                boot=initial_transport_hints[dev];associated=False
            reliability=boot_identity(boot,self.boot_id_contract,associated)
            if boot is not None and boot in retired.get(dev,set()):rejection='retired_boot'
            missing_boot+=boot is None;missing_time+=ev.device_ms is None
            mapper.record_boot_id(dev,boot)
            if gen is not None:mapper.record_connection_gen(dev,gen)
            decision=audit.preview((dev,boot,gen),ev.seq,fingerprint(ev,acc,gyro))
            seq_evidence=dict(decision.result)
            if ev.device_ms is not None:timestamp,domain=ev.device_ms,'device_unwrapped'
            elif ev.pc_ms is not None:timestamp,domain=ev.pc_ms,'pc_mapped'
            else:timestamp,domain=ev.timestamp_pc_ms,'pc_receive_only'
            if timestamp is None:
                diagnostic(ev,False,'missing_sampling_or_record_timestamp');continue
            timestamp=int(timestamp);boot_key=(dev,boot)
            invalid=rejection
            if seq_evidence['status']!='new':invalid=invalid or seq_evidence['status']
            if boot is None or gen is None:invalid=invalid or 'missing_lifecycle_context'
            if reliability['status']!='reliable':invalid=invalid or 'unreliable_boot_identity'
            if domain!='device_unwrapped':invalid=invalid or 'untrusted_sampling_time_domain'
            previous_time=accepted_last_time.get(boot_key)
            if domain=='device_unwrapped' and previous_time is not None:
                if timestamp==previous_time:invalid=invalid or 'timestamp_duplicate'
                elif timestamp<previous_time:invalid=invalid or 'timestamp_regressive'
            candidate,boot_changed,gen_changed=transition(ctx,dev,boot,gen)
            if candidate['closed']:invalid=invalid or 'closed_connection'
            # A declared new boot is not a verified association until its event
            # commits. Rejected data may only refer to an already bound context.
            association_verified=associated and (invalid is None or
                (ctx['boot'] is not None and boot==ctx['boot'] and gen==ctx['gen']))
            reliability=boot_identity(boot,self.boot_id_contract,association_verified)
            cfg=candidate['config'] or {}
            gap_threshold=1000/cfg['sample_hz']*self.gap_factor if candidate['confirmed'] and cfg else 100.0
            quality=sync_quality(candidate.get('sync_summary',{}),ev.received_pc_ms,self.max_sync_age_ms)
            previous=active.get(dev)
            key=(dev,boot,gen,candidate['config_epoch'],domain,candidate['boundary'])
            discontinuity=(invalid is None and previous is not None and previous['key']==key
                           and timestamp-previous['last_ms']>gap_threshold)
            if discontinuity:
                candidate['boundary']+=1
                key=(dev,boot,gen,candidate['config_epoch'],domain,candidate['boundary'])
            count=boot_counts.get(boot_key,0)
            allow=False
            reason=invalid
            if invalid is None:
                # COMMIT: the complete event has passed its acceptance gates.
                # Committing the sequence decision first guards its revision;
                # subsequent lifecycle cleanup only removes retired stream keys.
                audit.commit(decision)
                candidate['sync']=quality
                commit_lifecycle(dev,candidate,boot_changed,gen_changed)
                ctx=candidate
                if discontinuity:gaps+=1
                if self.skip_warmup:allow,reason=True,'not_run_explicit_skip'
                else:
                    if boot_key not in boot_filters:boot_filters[boot_key]=StartupWarmupFilter(self.warmup_config)
                    outcome=boot_filters[boot_key].process_imu_sample(ImuSample(alias,count,timestamp,*acc,*gyro,boot,gen))
                    allow,reason=outcome.allow,outcome.reason.value
                boot_counts[boot_key]=count+1
                accepted_last_time[boot_key]=timestamp
            if seq_evidence.get('wrap') and invalid is None:seqs.wrap_count+=1
            if seq_evidence['status'] in ('duplicate_frame','seq_payload_conflict'):seqs.duplicate_count+=1
            if seq_evidence['status'] in ('seq_payload_conflict','out_of_order_or_window_expired'):seqs.out_of_order_count+=1

            if invalid is not None or previous is None or previous['key']!=key:
                reasons=[]
                if source not in ('synthetic','simulated_tcp'):reasons.append('unknown_input_source_requires_review')
                if not re.fullmatch(r'[0-9A-F]{16}',dev):reasons.append('unverified_device_identity')
                if boot is None:reasons.append('missing_boot_id')
                if gen is None:reasons.append('missing_connection_gen')
                if not candidate['confirmed']:reasons.append('unconfirmed_sensor_configuration')
                if domain!='device_unwrapped':reasons.append('untrusted_sampling_time_domain')
                if candidate['closed']:reasons.append('stale_or_closed_connection')
                if invalid:reasons.append(invalid)
                segment=dict(segment_id=f'segment-{len(segments)+1:06d}',device_id=alias,original_device_id=dev,
                    boot_id=boot,connection_gen=gen,config_epoch=candidate['config_epoch'],configuration=candidate['config'],
                    time_domain=domain,time_sync_quality=quality,trusted=not reasons,
                    boot_reliability=reliability,boot_association_verified=association_verified,
                    sensor_rewarm_status=('unknown_no_preprocessing' if reliability['status']!='reliable'
                        else 'unknown_after_boundary; preserve_boot_fixed_n_progress'),
                    calibration_status='pending',reason='; '.join(reasons),bias=None,row_ids=[],key=key,last_ms=timestamp)
                segments.append(segment)
                if invalid is None:active[dev]=segment
            else:segment=previous
            segment['last_ms']=timestamp
            row_id=len(rows)+1;segment['row_ids'].append(row_id)
            rows.append(dict(timestamp_ms=timestamp,device_id=alias,ax_g=acc[0],ay_g=acc[1],az_g=acc[2],
                gx_dps=gyro[0],gy_dps=gyro[1],gz_dps=gyro[2],sequence=count,boot_id=boot,
                connection_gen=gen,seq_ble=ev.seq,_row_id=row_id))
            side.append(dict(row_id=row_id,source_line=ev.source_line,raw_message=ev.raw_message,
                original_device_id=dev,device_id=alias,boot_id=boot,connection_gen=gen,seq_ble=ev.seq,
                seq_status=dict(wrap=seq_evidence.get('wrap',False),duplicate=seq_evidence['status']=='duplicate_frame',
                    out_of_order=seq_evidence['status'] in ('seq_payload_conflict','out_of_order_or_window_expired')),
                sequence_diagnostics=seq_evidence,sequence_state_committed=invalid is None,
                source_order=ev.source_line,imu_order=row_id,c_algorithm_sequence=count,d_tcp_request_sequence=None,
                tick_ms=ev.extra.get('tick_ms'),device_ms=ev.device_ms,pc_ms=ev.pc_ms,
                received_pc_ms=ev.received_pc_ms,timestamp_pc_ms=ev.timestamp_pc_ms,sampling_timestamp_ms=timestamp,
                time_domain=domain,time_sync_quality=quality,sync_evidence=dict(candidate.get('sync_summary',{})),
                precise_hardware_sync_verified=False,gap_threshold_ms=gap_threshold,config_epoch=candidate['config_epoch'],
                segment_id=segment['segment_id'],source_format=reader.detected_format,
                boot_reliability=reliability,boot_association_verified=association_verified,
                units={'acc_mg_to_g':.001,'gyro_input':'deci_dps' if ev.gyro_deci_dps is not None else 'dps'},
                filter_reason=reason,allow_preprocessing=allow,boot_warmup_valid_imu_count=boot_counts.get(boot_key,0),
                calibration_status=None,calibration_result_id=None,standard_csv_row=None,filtered_csv_row=None,compensated_csv_row=None))
            diagnostic(ev,invalid is None,invalid or 'accepted_imu',sequence_diagnostics=seq_evidence,
                state_before=before,state_after=state_view(contexts.get(dev,self._new_context())))
            if invalid is None or dev not in sessions:
                ds=[]
                if not ctx['has_hello']:ds.append('missing_hello: boot source requires review')
                if not candidate['confirmed']:ds.append('missing_config: confirmed sensor configuration unknown')
                if boot is None:ds.append('missing_boot_id: startup cycle unknown')
                if quality!='good_estimate':ds.append('missing_time_sync: no precise hardware synchronization claim')
                if reliability['status']!='reliable':ds.append('unreliable_boot_identity: '+reliability['reason'])
                sessions[dev]=SessionContext(dev,alias,boot,gen,cfg.get('sample_hz'),cfg.get('range_profile'),
                    ev.player_id,ctx['has_hello'],candidate['confirmed'],quality,ds)

        standard=pd.DataFrame(rows,columns=STANDARD_COLUMNS+['_row_id'])
        passed,corrected,warm_stats,bias_objects=[],[],[],[]
        for segment in segments:
            part=standard[standard['_row_id'].isin(segment['row_ids'])].copy()
            eligible_ids=[i for i in segment['row_ids'] if side[i-1]['allow_preprocessing']]
            eligible=part[part['_row_id'].isin(eligible_ids)].copy()
            passed.append(eligible)
            warm_stats.append(dict(segment_id=segment['segment_id'],input_count=len(part),passed_count=len(eligible),
                warmup_filtered_count=sum(side[i-1]['filter_reason']=='warmup_filtered' for i in segment['row_ids'])))
            bias=None
            if self.skip_bias:segment.update(calibration_status='not_run',reason='bias estimation explicitly disabled')
            elif not segment['trusted']:
                bias=_diagnostic_bias(segment['device_id'],segment['reason']);segment['calibration_status']='untrusted_context'
            elif eligible.empty:segment.update(calibration_status='no_eligible_samples',reason='warmup or validation removed all samples')
            else:
                bias=self.bias_estimator.estimate(eligible)
                segment.update(calibration_status=bias.status,bias=bias.to_dict())
                if bias.status=='success':
                    corrected.append(self.bias_estimator.apply_compensation(eligible,bias));segment['reason']=''
                else:segment['reason']='; '.join(bias.anomaly_reasons) or bias.status
            bias_objects.append(bias)
            for i in segment['row_ids']:
                side[i-1].update(calibration_status=segment['calibration_status'],calibration_result_id=segment['segment_id'])

        filtered = pd.concat(passed, ignore_index=True) if passed else standard.iloc[:0].copy()
        compensated = pd.concat(corrected, ignore_index=True) if corrected else None
        # Aggregate transport CSV uses an explicitly artificial concatenation axis.
        # Real processing must use the separately published per-segment CSVs.
        last_export, ordinal = -1, 0
        for segment in segments:
            first = side[segment['row_ids'][0]-1]['sampling_timestamp_ms']
            offset = max(0, last_export + 1 - first)
            segment['aggregate_time_offset_ms'] = offset
            for row_id in segment['row_ids']:
                item = side[row_id-1]
                item['export_sequence'] = ordinal
                item['export_timestamp_ms'] = item['sampling_timestamp_ms'] + offset
                item['export_time_domain'] = 'offline_segment_concatenation' if len(segments)>1 else item['time_domain']
                if item['export_timestamp_ms'] > 0xFFFFFFFFFFFFFFFF or ordinal > 0xFFFFFFFF:
                    raise AdapterError('CSV export exceeds C++ integer range')
                last_export = item['export_timestamp_ms']
                ordinal += 1
        for dev, session in sessions.items():
            context_warnings.extend(session.diagnostics)
        unit_warnings.extend(converter.warnings)
        public_segments = [{k:v for k,v in s.items() if k not in ('key','last_ms','row_ids')} for s in segments]
        diagnostics = AdapterDiagnostics(len(events), sum(e.event_type=='imu_sample' for e in events), sum(e.event_type!='imu_sample' for e in events),
            len(mapper._mapping), missing_boot, missing_time, seqs.wrap_count, seqs.duplicate_count,
            seqs.out_of_order_count, gaps, nonfinite, unit_warnings, context_warnings)
        result = AdapterResult(standard, filtered, compensated, mapper.to_mappings(), sessions,
            diagnostics, None if self.skip_warmup or standard.empty else OfflineWarmupSummary(filtered,len(standard),warm_stats),
            bias_objects[0] if len(bias_objects)==1 else None, raw_hash, '', PARAM_VERSION,
            segments=public_segments, sample_provenance=side, source_format=reader.detected_format,
            source_classification=source, run_id=run_id, run_dir=run_dir,
            boot_id_contract=self.boot_id_contract,event_diagnostics=event_log,integrity_state={
                'max_sequence_cache_entries':audit.max_entries,'dedup_window':self.dedup_window,
                'active_sequence_streams':len(audit.streams),'active_boot_warmup_states':len(boot_filters),
                'full_uplink_audit':False,'long_duration_dedup':'bounded evidence only; ambiguous frames quarantined'})
        result.standard_data_sha256 = _digest(self._csv_bytes(self._export_frame(standard, side)))
        self._assert_input_unchanged(record_path, raw_hash)
        if run_dir is not None:
            self._write_outputs(result, record_path)
        return result

    @staticmethod
    def _check_input_target(source, target):
        if str(source.resolve()).casefold() == str(target.resolve()).casefold():
            raise AdapterError('output resolves to the raw input')
        if target.exists() and os.path.samefile(source, target):
            raise AdapterError('output is an equivalent hardlink/symlink of input')

    @staticmethod
    def _assert_input_unchanged(path, expected):
        if OfflineImuAdapter._compute_sha256_from_file(path) != expected:
            raise AdapterError('input SHA-256 changed during processing; no completed run is valid')

    @staticmethod
    def _export_frame(frame, side, per_segment=False):
        if frame.empty:
            return pd.DataFrame(columns=CSV_COLUMNS)
        out = frame.copy()
        lookup = {x['row_id']: x for x in side}
        if not per_segment:
            out['sequence'] = [lookup[int(i)]['export_sequence'] for i in out['_row_id']]
            out['timestamp_ms'] = [lookup[int(i)]['export_timestamp_ms'] for i in out['_row_id']]
            out = out.sort_values('sequence')
        else:
            out['sequence'] = range(len(out))
        return out[CSV_COLUMNS]

    @staticmethod
    def _csv_bytes(frame):
        return frame.to_csv(index=False, lineterminator='\n').encode('utf-8')

    @staticmethod
    def _publish_bytes(run_dir, relative, data, source):
        """Exclusive hard-link publication: atomic visibility, never replacement."""
        import uuid
        target = run_dir / relative
        OfflineImuAdapter._check_input_target(source, target)
        if not target.resolve().is_relative_to(run_dir.resolve()):
            raise AdapterError('output target escapes the reserved run directory')
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.resolve().is_relative_to(run_dir.resolve()):
            raise AdapterError('output parent changed outside the reserved run directory')
        temp = target.parent / ('.pending-' + uuid.uuid4().hex)
        with temp.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp, target)  # Fails if a task occupies the target; no replace/overwrite.
        temp.unlink()  # Only the temporary file created by this invocation.

    def _write_outputs(self, result, source):
        run_dir = Path(result.run_dir)
        artifacts = []
        def publish(name, data, kind):
            self._publish_bytes(run_dir, name, data, source)
            artifacts.append({'path':name,'sha256':_digest(data),'type':kind,'bytes':len(data)})
        frames = [('standard_imu.csv',result.standard_df,'standard_imu','standard_csv_row'),
                  ('filtered_imu.csv',result.filtered_df,'filtered_imu','filtered_csv_row')]
        if result.compensated_df is not None:
            frames.append(('compensated_imu.csv',result.compensated_df,'compensated_imu','compensated_csv_row'))
        for name, frame, kind, side_key in frames:
            export = self._export_frame(frame, result.sample_provenance)
            ordered = sorted((int(i) for i in frame['_row_id']), key=lambda i:result.sample_provenance[i-1]['export_sequence'])
            for csv_row, row_id in enumerate(ordered, 1):
                result.sample_provenance[row_id-1][side_key] = csv_row
            publish(name, self._csv_bytes(export), kind)
        for segment in result.segments:
            ids = [s['row_id'] for s in result.sample_provenance if s['segment_id']==segment['segment_id']]
            for filename, frame, kind, _ in frames:
                part = frame[frame['_row_id'].isin(ids)]
                if kind == 'compensated_imu' and part.empty:
                    continue
                name = f"segments/{segment['segment_id']}/{filename}"
                publish(name, self._csv_bytes(self._export_frame(part,result.sample_provenance,True)), 'segment_' + kind)
        publish('samples.jsonl', ''.join(json.dumps(s,ensure_ascii=False,allow_nan=False)+'\n' for s in result.sample_provenance).encode('utf-8'), 'sample_provenance')
        publish('events.jsonl', source.read_bytes(), 'original_record_bytes')
        publish('adapter_metadata.json', _json_bytes(result.to_metadata()), 'adapter_metadata')
        publish('event_diagnostics.jsonl',''.join(json.dumps(s,ensure_ascii=False,allow_nan=False)+'\n' for s in result.event_diagnostics).encode('utf-8'),'event_diagnostics')
        from dc_offline_contract import publish_sessions,collection_software_contract
        session_validation=publish_sessions(result,run_dir,artifacts,publish,self.warmup_config)
        from dc_offline_contract import BOOT_RELIABILITY_LIMITS
        manifest = dict(schema_version='A2.3-R2-manifest-v1' ,run_id=result.run_id,status='completed',
            validation_scope='offline_software_only',input={'path':str(source),'sha256':result.raw_record_sha256,
                'source_format':result.source_format,'format_version':1,
                'source_classification':result.source_classification,
                'collection_software':collection_software_contract(result.source_format)},
            processing={'adapter_version':result.param_version,'skip_warmup':self.skip_warmup,'skip_bias':self.skip_bias,
                'warmup_config':self.warmup_config.to_dict(),'gap_factor':self.gap_factor,
                'dedup_window':self.dedup_window,'max_sync_age_ms':self.max_sync_age_ms,
                'boot_id_contract':self.boot_id_contract,'boot_reliability_limits':BOOT_RELIABILITY_LIMITS},
            calibration_summary={'success':sum(s['calibration_status']=='success' for s in result.segments),
                'other':sum(s['calibration_status']!='success' for s in result.segments)},
            segments=result.segments,artifacts=artifacts,session_validation=session_validation,
            external_blocked=['D complete sample recorder','full BLE uplink audit','B hardware range and rewarm evidence','real hardware clock synchronization'],
            aggregate_csv_usage='transport validation; process per-segment CSVs, never infer continuous time across boots')
        self._assert_input_unchanged(source,result.raw_record_sha256)
        self._publish_bytes(run_dir,'manifest.json',_json_bytes(manifest),source)
        try:
            self._assert_input_unchanged(source,result.raw_record_sha256)
        except AdapterError:
            # Invalidate only our own publication if an external writer raced the final check.
            (run_dir/'manifest.json').rename(run_dir/'manifest.invalidated.json')
            raise

    @staticmethod
    def _compute_sha256_from_file(path):
        return _digest(Path(path).read_bytes())

    @staticmethod
    def _compute_sha256_from_dataframe(df):
        return _digest(df.to_csv(index=False,lineterminator='\n').encode('utf-8'))


def write_record(events: list[dict[str, Any]], path: str | Path):
    """将事件列表写入 JSONL 录制文件。"""
    path = Path(path)
    with open(path, "w", encoding="utf-8") as f:
        for ev in events:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(
        description="D→C 离线 IMU 数据适配器 (C7.4.7-A2.3)"
    )
    parser.add_argument("--record", required=True, help="JSONL 录制文件路径")
    parser.add_argument("--output", required=True, help="输出目录")
    parser.add_argument("--skip-warmup", action="store_true", help="跳过 A2.2 预热过滤")
    parser.add_argument("--skip-bias", action="store_true", help="跳过 A2.1 零偏估计")
    parser.add_argument('--boot-id-contract',choices=['motionbeat_b_v1','opaque','opaque_unique'],default='motionbeat_b_v1')
    parser.add_argument('--gap-factor',type=float,default=5.0)
    parser.add_argument('--dedup-window',type=int,default=4096)
    parser.add_argument('--max-sync-age-ms',type=float,default=30000)
    parser.add_argument('--input-format', choices=sorted(OfflineRecordReader.FORMATS), default='auto')
    parser.add_argument('--source-classification', choices=['synthetic','simulated_tcp','unknown'])
    args = parser.parse_args()

    adapter = OfflineImuAdapter(
        skip_warmup=args.skip_warmup,
        skip_bias=args.skip_bias,
        gap_factor=args.gap_factor,dedup_window=args.dedup_window,max_sync_age_ms=args.max_sync_age_ms,
        boot_id_contract=args.boot_id_contract,
        input_format=args.input_format,
        source_classification=args.source_classification,
    )
    result = adapter.adapt(args.record, args.output)

    print(f"参数版本: {result.param_version}")
    print(f"原始记录 SHA-256: {result.raw_record_sha256}")
    print(f"标准数据 SHA-256: {result.standard_data_sha256}")
    print(f"总事件数: {result.diagnostics.total_events}")
    print(f"IMU 事件数: {result.diagnostics.imu_events}")
    print(f"控制事件数: {result.diagnostics.control_events}")
    print(f"设备数: {result.diagnostics.devices_found}")
    print(f"序号回绕: {result.diagnostics.seq_wraps}")
    print(f"序号重复: {result.diagnostics.seq_duplicates}")
    print(f"序号乱序: {result.diagnostics.seq_out_of_order}")
    print(f"时间戳断层: {result.diagnostics.timestamp_gaps}")
    print(f"非有限值: {result.diagnostics.non_finite_values}")
    if result.warmup_result:
        print(f"预热过滤后样本数: {len(result.warmup_result.passed_df)}")
    if result.bias_result:
        print(f"零偏估计状态: {result.bias_result.status}")
        if result.bias_result.status == "success":
            print(f"零偏 (dps): {list(result.bias_result.bias_dps)}")
    print(f"运行目录: {result.run_dir}; manifest.json is the completion gate")


if __name__ == "__main__":
    main()
