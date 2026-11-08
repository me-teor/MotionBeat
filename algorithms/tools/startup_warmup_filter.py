#!/usr/bin/env python3
"""启动预热状态机模块 (C7.4.7-A2.2)

在真实设备 IMU 数据进入 C 组算法前，过滤设备启动后前 N 帧 IMU 样本。
原始数据不被修改，过滤结果可追溯。

用法:
    from startup_warmup_filter import StartupWarmupFilter, StartupWarmupConfig
    config = StartupWarmupConfig(warmup_imu_samples=20)
    filt = StartupWarmupFilter(config)
    result = filt.filter_dataframe(imu_df, boot_id=1)
    passed_df = result.passed_df

CLI:
    python startup_warmup_filter.py --imu <imu.csv> --output <filtered.csv>
    python startup_warmup_filter.py --imu <imu.csv> --report <report.json>
"""

import argparse
import json
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

import pandas as pd


PARAM_VERSION = "A2.2-v1.0"

DEFAULT_WARMUP_IMU_SAMPLES = 20
DEFAULT_REQUIRE_BOOT_ID = False
DEFAULT_STRATEGY_NAME = "fixed_n_warmup"

BLE_SEQ_MODULO = 65536

REQUIRED_COLUMNS = {"timestamp_ms", "ax_g", "ay_g", "az_g", "gx_dps", "gy_dps", "gz_dps"}


class WarmupState(Enum):
    UNKNOWN = "unknown"
    WARMING_UP = "warming_up"
    READY = "ready"


class MessageType(Enum):
    IMU_SAMPLE = "imu_sample"
    STATUS = "status"
    ACK = "ack"
    SYNC_RESP = "sync_resp"
    UNKNOWN = "unknown"


class FilterReason(Enum):
    PASSED = "passed"
    WARMUP_FILTERED = "warmup_filtered"
    DUPLICATE_SEQ = "duplicate_seq"
    STALE_CONNECTION = "stale_connection"
    INVALID_DEVICE_ID = "invalid_device_id"
    MISSING_BOOT_ID = "missing_boot_id"
    TIMESTAMP_DUPLICATE = "timestamp_duplicate"
    TIMESTAMP_REGRESSIVE = "timestamp_regressive"
    NON_IMU_MESSAGE = "non_imu_message"
    INVALID_INPUT = "invalid_input"


@dataclass
class StartupWarmupConfig:
    warmup_imu_samples: int = DEFAULT_WARMUP_IMU_SAMPLES
    require_boot_id: bool = DEFAULT_REQUIRE_BOOT_ID
    strategy_name: str = DEFAULT_STRATEGY_NAME
    fallback_mode: bool = False
    max_seen_seqs: int = BLE_SEQ_MODULO

    def to_dict(self) -> dict[str, Any]:
        return {
            "warmup_imu_samples": self.warmup_imu_samples,
            "require_boot_id": self.require_boot_id,
            "strategy_name": self.strategy_name,
            "fallback_mode": self.fallback_mode,
            "max_seen_seqs": self.max_seen_seqs,
        }


@dataclass
class ImuSample:
    device_id: int
    seq: int
    timestamp_ms: int
    ax_g: float
    ay_g: float
    az_g: float
    gx_dps: float
    gy_dps: float
    gz_dps: float
    boot_id: int | None = None
    connection_gen: int = 0


@dataclass
class NonImuMessage:
    device_id: int
    message_type: MessageType
    seq: int
    boot_id: int | None = None
    connection_gen: int = 0


@dataclass
class WarmupDecision:
    allow: bool
    state: WarmupState
    reason: FilterReason
    device_id: int
    boot_id: int | None
    connection_gen: int
    valid_imu_count: int
    filtered_count: int
    rejected_count: int
    config: StartupWarmupConfig

    def to_dict(self) -> dict[str, Any]:
        return {
            "allow": self.allow,
            "state": self.state.value,
            "reason": self.reason.value,
            "device_id": self.device_id,
            "boot_id": self.boot_id,
            "connection_gen": self.connection_gen,
            "valid_imu_count": self.valid_imu_count,
            "filtered_count": self.filtered_count,
            "rejected_count": self.rejected_count,
        }


@dataclass
class DeviceWarmupStats:
    device_id: int
    boot_id: int | None
    state: WarmupState
    total_imu_samples: int
    valid_imu_count: int
    filtered_count: int
    rejected_count: int
    passed_count: int
    non_imu_count: int
    synthetic_boot_id: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "device_id": self.device_id,
            "boot_id": self.boot_id,
            "state": self.state.value,
            "total_imu_samples": self.total_imu_samples,
            "valid_imu_count": self.valid_imu_count,
            "filtered_count": self.filtered_count,
            "rejected_count": self.rejected_count,
            "passed_count": self.passed_count,
            "non_imu_count": self.non_imu_count,
            "synthetic_boot_id": self.synthetic_boot_id,
        }


@dataclass
class WarmupStatistics:
    total_samples: int
    passed_count: int
    warmup_filtered_count: int
    rejected_count: int
    non_imu_count: int
    per_device: dict[int, DeviceWarmupStats]
    filter_reasons: dict[str, int]
    param_version: str
    config: StartupWarmupConfig

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_samples": self.total_samples,
            "passed_count": self.passed_count,
            "warmup_filtered_count": self.warmup_filtered_count,
            "rejected_count": self.rejected_count,
            "non_imu_count": self.non_imu_count,
            "per_device": {str(k): v.to_dict() for k, v in self.per_device.items()},
            "filter_reasons": self.filter_reasons,
            "param_version": self.param_version,
            "config": self.config.to_dict(),
        }


@dataclass
class FilterResult:
    passed_df: pd.DataFrame
    statistics: WarmupStatistics
    decisions: list[WarmupDecision]
    original_count: int
    param_version: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed_count": len(self.passed_df),
            "original_count": self.original_count,
            "statistics": self.statistics.to_dict(),
            "param_version": self.param_version,
        }


@dataclass
class _DeviceWarmupState:
    device_id: int
    boot_id: int | None
    state: WarmupState
    valid_imu_count: int
    filtered_count: int
    rejected_count: int
    passed_count: int
    non_imu_count: int
    seen_seqs: set[int]
    last_timestamp_ms: int | None
    last_connection_gen: int
    synthetic_boot_id: bool


class StartupWarmupFilter:
    def __init__(self, config: StartupWarmupConfig | None = None):
        self.config = config or StartupWarmupConfig()
        self._device_states: dict[tuple[int, int | None], _DeviceWarmupState] = {}

    def _get_state_key(self, device_id: int, boot_id: int | None) -> tuple[int, int | None]:
        return (device_id, boot_id)

    def _get_or_create_state(
        self, device_id: int, boot_id: int | None, connection_gen: int
    ) -> _DeviceWarmupState:
        key = self._get_state_key(device_id, boot_id)
        if key not in self._device_states:
            self._device_states[key] = _DeviceWarmupState(
                device_id=device_id,
                boot_id=boot_id,
                state=WarmupState.UNKNOWN,
                valid_imu_count=0,
                filtered_count=0,
                rejected_count=0,
                passed_count=0,
                non_imu_count=0,
                seen_seqs=set(),
                last_timestamp_ms=None,
                last_connection_gen=connection_gen,
                synthetic_boot_id=(boot_id is None and not self.config.fallback_mode),
            )
        return self._device_states[key]

    def process_imu_sample(self, sample: ImuSample) -> WarmupDecision:
        device_id = sample.device_id
        boot_id = sample.boot_id
        connection_gen = sample.connection_gen
        seq = sample.seq % BLE_SEQ_MODULO

        if device_id <= 0:
            return self._make_decision(
                False, WarmupState.UNKNOWN, FilterReason.INVALID_DEVICE_ID,
                device_id, boot_id, connection_gen,
            )

        if boot_id is None and self.config.require_boot_id:
            return self._make_decision(
                False, WarmupState.UNKNOWN, FilterReason.MISSING_BOOT_ID,
                device_id, boot_id, connection_gen,
            )

        state = self._get_or_create_state(device_id, boot_id, connection_gen)

        if connection_gen < state.last_connection_gen:
            state.rejected_count += 1
            return self._make_decision(
                False, state.state, FilterReason.STALE_CONNECTION,
                device_id, boot_id, connection_gen, state,
            )

        if connection_gen > state.last_connection_gen:
            state.last_connection_gen = connection_gen

        if len(state.seen_seqs) >= self.config.max_seen_seqs:
            state.seen_seqs.clear()

        if seq in state.seen_seqs:
            state.rejected_count += 1
            return self._make_decision(
                False, state.state, FilterReason.DUPLICATE_SEQ,
                device_id, boot_id, connection_gen, state,
            )

        if state.last_timestamp_ms is not None:
            if sample.timestamp_ms == state.last_timestamp_ms:
                state.rejected_count += 1
                return self._make_decision(
                    False, state.state, FilterReason.TIMESTAMP_DUPLICATE,
                    device_id, boot_id, connection_gen, state,
                )
            if sample.timestamp_ms < state.last_timestamp_ms:
                state.rejected_count += 1
                return self._make_decision(
                    False, state.state, FilterReason.TIMESTAMP_REGRESSIVE,
                    device_id, boot_id, connection_gen, state,
                )

        state.seen_seqs.add(seq)
        state.last_timestamp_ms = sample.timestamp_ms
        state.valid_imu_count += 1

        n = self.config.warmup_imu_samples

        if n == 0:
            state.state = WarmupState.READY
            state.passed_count += 1
            return self._make_decision(
                True, state.state, FilterReason.PASSED,
                device_id, boot_id, connection_gen, state,
            )

        if state.valid_imu_count <= n:
            state.state = WarmupState.WARMING_UP
            state.filtered_count += 1
            return self._make_decision(
                False, state.state, FilterReason.WARMUP_FILTERED,
                device_id, boot_id, connection_gen, state,
            )

        state.state = WarmupState.READY
        state.passed_count += 1
        return self._make_decision(
            True, state.state, FilterReason.PASSED,
            device_id, boot_id, connection_gen, state,
        )

    def process_non_imu_message(self, msg: NonImuMessage) -> WarmupDecision:
        device_id = msg.device_id
        boot_id = msg.boot_id
        connection_gen = msg.connection_gen

        if device_id <= 0:
            return self._make_decision(
                False, WarmupState.UNKNOWN, FilterReason.INVALID_DEVICE_ID,
                device_id, boot_id, connection_gen,
            )

        state = self._get_or_create_state(device_id, boot_id, connection_gen)

        if connection_gen < state.last_connection_gen:
            state.rejected_count += 1
            return self._make_decision(
                False, state.state, FilterReason.STALE_CONNECTION,
                device_id, boot_id, connection_gen, state,
            )

        if connection_gen > state.last_connection_gen:
            state.last_connection_gen = connection_gen

        state.non_imu_count += 1
        return self._make_decision(
            False, state.state, FilterReason.NON_IMU_MESSAGE,
            device_id, boot_id, connection_gen, state,
        )

    def filter_dataframe(
        self,
        df: pd.DataFrame,
        boot_id: int | None = None,
        connection_gen: int = 0,
    ) -> FilterResult:
        original_count = len(df)
        decisions: list[WarmupDecision] = []
        passed_indices: list[int] = []

        if len(df) == 0:
            stats = WarmupStatistics(
                total_samples=0,
                passed_count=0,
                warmup_filtered_count=0,
                rejected_count=0,
                non_imu_count=0,
                per_device={},
                filter_reasons={},
                param_version=PARAM_VERSION,
                config=self.config,
            )
            return FilterResult(
                passed_df=df.copy(),
                statistics=stats,
                decisions=decisions,
                original_count=0,
                param_version=PARAM_VERSION,
            )

        missing_cols = REQUIRED_COLUMNS - set(df.columns)
        if missing_cols:
            stats = WarmupStatistics(
                total_samples=original_count,
                passed_count=0,
                warmup_filtered_count=0,
                rejected_count=original_count,
                non_imu_count=0,
                per_device={},
                filter_reasons={FilterReason.INVALID_INPUT.value: original_count},
                param_version=PARAM_VERSION,
                config=self.config,
            )
            return FilterResult(
                passed_df=pd.DataFrame(columns=df.columns),
                statistics=stats,
                decisions=decisions,
                original_count=original_count,
                param_version=PARAM_VERSION,
            )

        if "device_id" not in df.columns:
            stats = WarmupStatistics(
                total_samples=original_count,
                passed_count=0,
                warmup_filtered_count=0,
                rejected_count=original_count,
                non_imu_count=0,
                per_device={},
                filter_reasons={FilterReason.INVALID_INPUT.value: original_count},
                param_version=PARAM_VERSION,
                config=self.config,
            )
            return FilterResult(
                passed_df=pd.DataFrame(columns=df.columns),
                statistics=stats,
                decisions=decisions,
                original_count=original_count,
                param_version=PARAM_VERSION,
            )

        has_sequence = "sequence" in df.columns
        has_boot_id_col = "boot_id" in df.columns
        has_conn_gen_col = "connection_gen" in df.columns

        state_snapshot = self._snapshot_device_states()

        for i in range(len(df)):
            row = df.iloc[i]
            row_device_id = int(row["device_id"])
            row_boot_id = int(row["boot_id"]) if has_boot_id_col else boot_id
            row_conn_gen = int(row["connection_gen"]) if has_conn_gen_col else connection_gen
            row_seq = int(row["sequence"]) if has_sequence else i

            sample = ImuSample(
                device_id=row_device_id,
                seq=row_seq,
                timestamp_ms=int(row["timestamp_ms"]),
                ax_g=float(row["ax_g"]),
                ay_g=float(row["ay_g"]),
                az_g=float(row["az_g"]),
                gx_dps=float(row["gx_dps"]),
                gy_dps=float(row["gy_dps"]),
                gz_dps=float(row["gz_dps"]),
                boot_id=row_boot_id,
                connection_gen=row_conn_gen,
            )
            decision = self.process_imu_sample(sample)
            decisions.append(decision)
            if decision.allow:
                passed_indices.append(i)

        passed_df = df.iloc[passed_indices].copy() if passed_indices else pd.DataFrame(columns=df.columns)

        stats = self._build_statistics(decisions, original_count, state_snapshot)

        return FilterResult(
            passed_df=passed_df,
            statistics=stats,
            decisions=decisions,
            original_count=original_count,
            param_version=PARAM_VERSION,
        )

    def _snapshot_device_states(self) -> dict[tuple[int, int | None], _DeviceWarmupState]:
        snapshot: dict[tuple[int, int | None], _DeviceWarmupState] = {}
        for key, st in self._device_states.items():
            snapshot[key] = _DeviceWarmupState(
                device_id=st.device_id,
                boot_id=st.boot_id,
                state=st.state,
                valid_imu_count=st.valid_imu_count,
                filtered_count=st.filtered_count,
                rejected_count=st.rejected_count,
                passed_count=st.passed_count,
                non_imu_count=st.non_imu_count,
                seen_seqs=set(),
                last_timestamp_ms=st.last_timestamp_ms,
                last_connection_gen=st.last_connection_gen,
                synthetic_boot_id=st.synthetic_boot_id,
            )
        return snapshot

    def _build_statistics(
        self,
        decisions: list[WarmupDecision],
        total_samples: int,
        state_snapshot: dict[tuple[int, int | None], _DeviceWarmupState] | None = None,
    ) -> WarmupStatistics:
        passed_count = sum(1 for d in decisions if d.allow)
        warmup_filtered_count = sum(
            1 for d in decisions if d.reason == FilterReason.WARMUP_FILTERED
        )
        rejected_count = sum(
            1 for d in decisions
            if d.reason not in (FilterReason.PASSED, FilterReason.WARMUP_FILTERED, FilterReason.NON_IMU_MESSAGE)
        )
        non_imu_count = sum(
            1 for d in decisions if d.reason == FilterReason.NON_IMU_MESSAGE
        )

        filter_reasons: dict[str, int] = {}
        for d in decisions:
            key = d.reason.value
            filter_reasons[key] = filter_reasons.get(key, 0) + 1

        if state_snapshot is None:
            state_snapshot = {}

        per_device: dict[int, DeviceWarmupStats] = {}
        for key, st in self._device_states.items():
            snap = state_snapshot.get(key)
            base_valid = snap.valid_imu_count if snap else 0
            base_filtered = snap.filtered_count if snap else 0
            base_rejected = snap.rejected_count if snap else 0
            base_passed = snap.passed_count if snap else 0
            base_non_imu = snap.non_imu_count if snap else 0

            delta_valid = st.valid_imu_count - base_valid
            delta_filtered = st.filtered_count - base_filtered
            delta_rejected = st.rejected_count - base_rejected
            delta_passed = st.passed_count - base_passed
            delta_non_imu = st.non_imu_count - base_non_imu

            if delta_valid == 0 and delta_rejected == 0 and delta_non_imu == 0:
                continue

            dev_id = st.device_id
            if dev_id not in per_device:
                per_device[dev_id] = DeviceWarmupStats(
                    device_id=dev_id,
                    boot_id=st.boot_id,
                    state=st.state,
                    total_imu_samples=delta_valid + delta_rejected,
                    valid_imu_count=delta_valid,
                    filtered_count=delta_filtered,
                    rejected_count=delta_rejected,
                    passed_count=delta_passed,
                    non_imu_count=delta_non_imu,
                    synthetic_boot_id=st.synthetic_boot_id,
                )
            else:
                existing = per_device[dev_id]
                per_device[dev_id] = DeviceWarmupStats(
                    device_id=dev_id,
                    boot_id=existing.boot_id,
                    state=existing.state,
                    total_imu_samples=existing.total_imu_samples + delta_valid + delta_rejected,
                    valid_imu_count=existing.valid_imu_count + delta_valid,
                    filtered_count=existing.filtered_count + delta_filtered,
                    rejected_count=existing.rejected_count + delta_rejected,
                    passed_count=existing.passed_count + delta_passed,
                    non_imu_count=existing.non_imu_count + delta_non_imu,
                    synthetic_boot_id=existing.synthetic_boot_id or st.synthetic_boot_id,
                )

        return WarmupStatistics(
            total_samples=total_samples,
            passed_count=passed_count,
            warmup_filtered_count=warmup_filtered_count,
            rejected_count=rejected_count,
            non_imu_count=non_imu_count,
            per_device=per_device,
            filter_reasons=filter_reasons,
            param_version=PARAM_VERSION,
            config=self.config,
        )

    def _make_decision(
        self,
        allow: bool,
        state: WarmupState,
        reason: FilterReason,
        device_id: int,
        boot_id: int | None,
        connection_gen: int,
        dev_state: _DeviceWarmupState | None = None,
    ) -> WarmupDecision:
        if dev_state is not None:
            valid_imu_count = dev_state.valid_imu_count
            filtered_count = dev_state.filtered_count
            rejected_count = dev_state.rejected_count
        else:
            valid_imu_count = 0
            filtered_count = 0
            rejected_count = 1 if not allow else 0

        return WarmupDecision(
            allow=allow,
            state=state,
            reason=reason,
            device_id=device_id,
            boot_id=boot_id,
            connection_gen=connection_gen,
            valid_imu_count=valid_imu_count,
            filtered_count=filtered_count,
            rejected_count=rejected_count,
            config=self.config,
        )

    def update_data_provenance(
        self, data_provenance: dict[str, Any], stats: WarmupStatistics
    ) -> dict[str, Any]:
        updated = dict(data_provenance)
        updated["startup_warmup_filter"] = stats.to_dict()
        return updated

    def reset(self):
        self._device_states.clear()


def main():
    parser = argparse.ArgumentParser(
        description="启动预热过滤 (C7.4.7-A2.2)"
    )
    parser.add_argument("--imu", required=True, help="输入 IMU CSV 文件路径")
    parser.add_argument("--output", help="输出过滤后 IMU CSV 文件路径")
    parser.add_argument("--report", help="输出 JSON 报告文件路径")
    parser.add_argument("--warmup-samples", type=int, default=DEFAULT_WARMUP_IMU_SAMPLES,
                        help="预热 IMU 样本数")
    parser.add_argument("--boot-id", type=int, default=None, help="设备启动周期 ID")
    parser.add_argument("--connection-gen", type=int, default=0, help="连接代次")
    args = parser.parse_args()

    config = StartupWarmupConfig(warmup_imu_samples=args.warmup_samples)
    filt = StartupWarmupFilter(config)
    df = pd.read_csv(args.imu)
    result = filt.filter_dataframe(df, boot_id=args.boot_id, connection_gen=args.connection_gen)

    print(f"原始样本数: {result.original_count}")
    print(f"通过样本数: {len(result.passed_df)}")
    print(f"预热过滤数: {result.statistics.warmup_filtered_count}")
    print(f"拒绝数: {result.statistics.rejected_count}")
    print(f"参数版本: {result.param_version}")
    print(f"策略: {config.strategy_name}, N={config.warmup_imu_samples}")

    if args.output:
        result.passed_df.to_csv(args.output, index=False)
        print(f"过滤后数据已保存: {args.output}")

    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(result.to_dict(), f, indent=2, ensure_ascii=False)
        print(f"报告已保存: {args.report}")


if __name__ == "__main__":
    main()
