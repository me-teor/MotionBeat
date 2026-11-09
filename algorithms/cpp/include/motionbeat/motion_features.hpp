#pragma once

#include "motionbeat/imu_stream.hpp"
#include "motionbeat/types.hpp"

#include <array>
#include <cstdint>

namespace motionbeat {

// Gravity model used to remove the gravity component from accel_g on a
// per-axis basis. Assumes a FIXED wearing pose: at rest, accel_g[axis] reads
// sign * magnitude_g. The dynamic acceleration on that axis is then
// accel_g[axis] - sign * magnitude_g; the other two axes carry no gravity
// component. This is a fixed-pose approximation; see the C4 doc for limits.
struct GravityModel {
    std::uint32_t axis = 2;        // sensor axis carrying gravity (0=X,1=Y,2=Z)
    float sign = 1.0f;             // +1 or -1
    float magnitude_g = 1.0f;
};

// Number of samples used for the early/late averages. At 50 Hz this is
// 120 ms, short enough for the shortest segments the segmenter emits.
inline constexpr std::uint32_t kDirectionWindow = 6U;

struct AxisFeature {
    float min_value = 0.0f;
    float max_value = 0.0f;
    float mean_value = 0.0f;
    std::uint64_t min_timestamp_ms = 0;
    std::uint64_t max_timestamp_ms = 0;
    float peak_to_peak = 0.0f;     // max - min
    // Mean of the first / last kDirectionWindow samples. Their difference is
    // the direction of travel and is far more stable on real wrist motion
    // than the ordering of the min/max timestamps.
    float early_mean = 0.0f;
    float late_mean = 0.0f;
};

struct MotionFeatures {
    std::uint64_t start_timestamp_ms = 0;
    std::uint64_t end_timestamp_ms = 0;
    std::uint32_t sample_count = 0;
    float duration_ms = 0.0f;

    // Per-axis dynamic acceleration features (gravity removed), in g.
    std::array<AxisFeature, 3> accel_g{};

    // Per-axis angular velocity features, in degrees per second.
    std::array<AxisFeature, 3> gyro_dps{};
};

// Streaming accumulator with FIXED memory: only per-axis statistics are kept,
// no sample buffer. Suitable for embedded ports. One instance per
// device/session. Not thread-safe.
//
// Typical use, driven by a MotionSegmenter:
//   on segmenter entering Active -> begin(ts); accumulate(sample);
//   on each Active sample        -> accumulate(sample);
//   on segmenter SegmentEmitted  -> finish(seg.end); extract();
class MotionFeatureExtractor {
public:
    explicit MotionFeatureExtractor(GravityModel gravity = {}) noexcept;

    void reset() noexcept;

    void begin(std::uint64_t timestamp_ms) noexcept;
    bool accumulate(const FilteredIMUSample& sample) noexcept;
    void finish(std::uint64_t timestamp_ms) noexcept;

    MotionFeatures extract() const noexcept;
    std::uint32_t sample_count() const noexcept;
    bool active() const noexcept;

private:
    struct Accumulator {
        float min = 0.0f;
        float max = 0.0f;
        double sum = 0.0;
        std::uint64_t min_ts = 0;
        std::uint64_t max_ts = 0;
        bool initialized = false;
        float early_sum = 0.0f;
        std::uint32_t early_n = 0;
        std::array<float, kDirectionWindow> ring{};
        std::uint32_t ring_pos = 0;
        std::uint32_t ring_n = 0;
        float late_sum = 0.0f;
    };

    void update_accumulator(
        Accumulator& acc, float value, std::uint64_t ts
    ) noexcept;

    GravityModel gravity_{};

    std::uint64_t start_ts_ = 0;
    std::uint64_t end_ts_ = 0;
    std::uint32_t count_ = 0;
    bool active_ = false;
    bool finished_ = false;

    std::array<Accumulator, 3> accel_{};
    std::array<Accumulator, 3> gyro_{};
};

}  // namespace motionbeat
