#include "motionbeat/imu_stream.hpp"

#include "motionbeat/preprocessing.hpp"

#include <cmath>
#include <cstdint>

namespace motionbeat {

namespace {

bool valid_config(const IMUStreamConfig& config) noexcept {
    return std::isfinite(config.accel_tau_ms) &&
           std::isfinite(config.gyro_tau_ms) &&
           config.accel_tau_ms > 0.0f &&
           config.gyro_tau_ms > 0.0f &&
           config.max_gap_ms > 0;
}

float ema_alpha(float dt_ms, float tau_ms) noexcept {
    return 1.0f - std::exp(-dt_ms / tau_ms);
}

}  // namespace

IMUStreamProcessor::IMUStreamProcessor(IMUStreamConfig config) noexcept
    : config_(config) {}

void IMUStreamProcessor::reset() noexcept {
    initialized_ = false;
    device_id_ = 0;
    last_sequence_ = 0;
    last_timestamp_ms_ = 0;
    accel_g_ = {};
    gyro_dps_ = {};
}

void IMUStreamProcessor::initialize_from(
    const IMUSample& sample, FilteredIMUSample& output
) noexcept {
    initialized_ = true;
    device_id_ = sample.device_id;
    last_sequence_ = sample.sequence;
    last_timestamp_ms_ = sample.timestamp_ms;
    accel_g_ = sample.accel_g;
    gyro_dps_ = sample.gyro_dps;

    output.raw = sample;
    output.accel_g = accel_g_;
    output.gyro_dps = gyro_dps_;
}

IMUStreamStatus IMUStreamProcessor::process(
    const IMUSample& sample, FilteredIMUSample& output
) noexcept {
    // Reject without modifying the previously accepted filter state or output.
    if (!valid_config(config_)) {
        return IMUStreamStatus::InvalidConfiguration;
    }
    if (!is_valid_sample(sample)) {
        return IMUStreamStatus::InvalidSample;
    }

    if (!initialized_) {
        initialize_from(sample, output);
        return IMUStreamStatus::Accepted;
    }

    if (sample.device_id != device_id_) {
        return IMUStreamStatus::DeviceMismatch;
    }

    if (sample.timestamp_ms <= last_timestamp_ms_) {
        return IMUStreamStatus::NonIncreasingTimestamp;
    }

    // Unsigned subtraction intentionally allows the uint32 sequence wrap.
    // Values >= 2^31 indicate an old/out-of-order sample, not a forward jump.
    const std::uint32_t sequence_step = sample.sequence - last_sequence_;
    if (sequence_step == 0U || sequence_step >= 0x80000000U) {
        return IMUStreamStatus::DuplicateOrOldSequence;
    }

    const std::uint64_t dt_ms = sample.timestamp_ms - last_timestamp_ms_;
    if (sequence_step > 1U) {
        initialize_from(sample, output);
        return IMUStreamStatus::ResetAfterSequenceGap;
    }
    if (dt_ms > config_.max_gap_ms) {
        initialize_from(sample, output);
        return IMUStreamStatus::ResetAfterTimeGap;
    }

    const float accel_alpha = ema_alpha(
        static_cast<float>(dt_ms), config_.accel_tau_ms
    );
    const float gyro_alpha = ema_alpha(
        static_cast<float>(dt_ms), config_.gyro_tau_ms
    );

    for (std::size_t axis = 0; axis < 3; ++axis) {
        accel_g_[axis] += accel_alpha *
            (sample.accel_g[axis] - accel_g_[axis]);
        gyro_dps_[axis] += gyro_alpha *
            (sample.gyro_dps[axis] - gyro_dps_[axis]);
    }

    last_sequence_ = sample.sequence;
    last_timestamp_ms_ = sample.timestamp_ms;
    output.raw = sample;
    output.accel_g = accel_g_;
    output.gyro_dps = gyro_dps_;
    return IMUStreamStatus::Accepted;
}

}  // namespace motionbeat
