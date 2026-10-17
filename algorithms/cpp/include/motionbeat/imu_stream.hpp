#pragma once

#include "motionbeat/types.hpp"

#include <array>
#include <cstdint>

namespace motionbeat {

// Experimental parameters, not tuned with real Huangshanpai IMU captures.
struct IMUStreamConfig {
    float accel_tau_ms = 60.0f;
    float gyro_tau_ms = 40.0f;
    std::uint64_t max_gap_ms = 120;
};

enum class IMUStreamStatus {
    Accepted,
    ResetAfterTimeGap,
    ResetAfterSequenceGap,
    InvalidConfiguration,
    InvalidSample,
    DeviceMismatch,
    NonIncreasingTimestamp,
    DuplicateOrOldSequence
};

struct FilteredIMUSample {
    IMUSample raw{};
    std::array<float, 3> accel_g{};
    std::array<float, 3> gyro_dps{};
};

// An instance is for one device and one continuous connection/session.
// Not thread-safe. reset() when that session disconnects or restarts.
class IMUStreamProcessor {
public:
    explicit IMUStreamProcessor(IMUStreamConfig config = {}) noexcept;

    void reset() noexcept;
    IMUStreamStatus process(
        const IMUSample& sample, FilteredIMUSample& output
    ) noexcept;

private:
    void initialize_from(
        const IMUSample& sample, FilteredIMUSample& output
    ) noexcept;

    IMUStreamConfig config_{};
    bool initialized_ = false;
    std::uint32_t device_id_ = 0;
    std::uint32_t last_sequence_ = 0;
    std::uint64_t last_timestamp_ms_ = 0;
    std::array<float, 3> accel_g_{};
    std::array<float, 3> gyro_dps_{};
};

}  // namespace motionbeat
