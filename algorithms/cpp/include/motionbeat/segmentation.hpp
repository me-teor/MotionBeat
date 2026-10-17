#pragma once

#include "motionbeat/imu_stream.hpp"
#include "motionbeat/types.hpp"

#include <cstdint>

namespace motionbeat {

// All default values are INITIAL GUESSES, not calibrated against real
// Huangshanpai IMU captures. They must be revisited once hardware recordings
// are available. Nothing here is claimed to be a final optimal threshold.
struct SegmentationConfig {
    // Hysteresis thresholds on the angular-velocity norm (degrees per second).
    // start must be strictly greater than end so a movement has to clearly
    // begin before tracking starts and clearly settle before it ends.
    float start_threshold_dps = 80.0f;
    float end_threshold_dps = 40.0f;

    // Minimum movement duration to be reported as a real segment.
    // Shorter bursts are treated as noise and silently discarded.
    std::uint64_t min_active_duration_ms = 120;

    // Quiet time required after movement drops below end_threshold before a
    // segment is finalized. Measured from the first sub-threshold sample.
    std::uint64_t end_quiet_duration_ms = 100;

    // Hard cap on a single segment. Reaching it terminates the segment as
    // MaxDurationExceeded so a stuck sensor cannot block the pipeline forever.
    std::uint64_t max_active_duration_ms = 2000;

    // Maximum allowed interval between two consecutive samples. A larger gap
    // is treated as a data interruption and aborts any in-progress segment.
    std::uint64_t max_sample_gap_ms = 80;

    // Local gravity magnitude in g used to separate dynamic acceleration from
    // the gravity component embedded in accel_g.
    float gravity_g = 1.0f;
};

enum class SegmentationState {
    Idle,
    Active,
    Ending
};

enum class SegmentTermination {
    Normal,
    MaxDurationExceeded,
    DataInterrupted
};

enum class SegmentationStatus {
    Idle,
    Tracking,
    AwaitingQuiet,
    SegmentEmitted,
    SegmentRejected,
    InvalidConfiguration,
    InvalidSample,
    NonIncreasingTimestamp,
    SampleGapExceeded
};

// Independent motion segment. Not reused from GestureEvent on purpose: a
// segment is raw motion timing/extent, while a GestureEvent is the classified
// result produced later from one or more segments.
struct MotionSegment {
    std::uint32_t device_id = 0;

    std::uint64_t start_timestamp_ms = 0;
    std::uint64_t end_timestamp_ms = 0;
    std::uint64_t peak_timestamp_ms = 0;

    std::uint32_t sample_count = 0;

    // Peak angular-velocity norm during the segment (degrees per second).
    float peak_gyro_norm_dps = 0.0f;

    // Peak dynamic acceleration norm during the segment, in g.
    // Computed as max(0, |accel_g| - gravity_g). See the C3 doc for the
    // physical meaning and known limitations of this scalar approximation.
    float peak_dynamic_accel_g = 0.0f;

    SegmentTermination termination = SegmentTermination::Normal;
};

// One instance tracks one device/session. Not thread-safe.
// Call reset() when the device disconnects or the session restarts.
// Feed it the FilteredIMUSample produced by IMUStreamProcessor.
class MotionSegmenter {
public:
    explicit MotionSegmenter(SegmentationConfig config = {}) noexcept;

    void reset() noexcept;

    // Feeds one filtered sample. When the returned status is SegmentEmitted,
    // `output` holds a completed segment (check output.termination to
    // distinguish Normal / MaxDurationExceeded / DataInterrupted). For every
    // other status `output` is left default-constructed.
    SegmentationStatus process(
        const FilteredIMUSample& sample, MotionSegment& output
    ) noexcept;

    SegmentationState state() const noexcept;

private:
    bool valid_config() const noexcept;
    void initialize_from(const FilteredIMUSample& sample) noexcept;
    void begin_active(
        const FilteredIMUSample& sample,
        float gyro_norm,
        float dyn_accel
    ) noexcept;
    void update_peak(
        const FilteredIMUSample& sample,
        float gyro_norm,
        float dyn_accel
    ) noexcept;
    MotionSegment finalize(
        SegmentTermination termination, std::uint64_t end_ts
    ) const noexcept;
    void reset_tracking() noexcept;

    SegmentationConfig config_{};
    SegmentationState state_ = SegmentationState::Idle;

    bool initialized_ = false;
    std::uint32_t device_id_ = 0;
    std::uint64_t last_timestamp_ms_ = 0;

    std::uint64_t start_timestamp_ms_ = 0;
    std::uint64_t end_timestamp_ms_ = 0;
    std::uint64_t peak_timestamp_ms_ = 0;
    std::uint32_t sample_count_ = 0;
    float peak_gyro_norm_dps_ = 0.0f;
    float peak_dynamic_accel_g_ = 0.0f;
    std::uint64_t ending_start_timestamp_ms_ = 0;
};

}  // namespace motionbeat
