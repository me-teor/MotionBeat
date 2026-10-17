#include "motionbeat/segmentation.hpp"

#include <cmath>
#include <cstdint>

namespace motionbeat {

namespace {

float gyro_norm_dps(const std::array<float, 3>& g) noexcept {
    return std::sqrt(g[0] * g[0] + g[1] * g[1] + g[2] * g[2]);
}

float accel_norm_g(const std::array<float, 3>& a) noexcept {
    return std::sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]);
}

// Dynamic acceleration approximation: subtract the gravity magnitude from the
// total acceleration norm. Clamped to zero so a near-static sample reads as
// zero motion. This is a scalar approximation; see C3 doc for limitations.
float dynamic_accel_g(
    const std::array<float, 3>& a, float gravity_g
) noexcept {
    const float norm = accel_norm_g(a);
    const float dyn = norm - gravity_g;
    return dyn > 0.0f ? dyn : 0.0f;
}

bool finite_sample(const FilteredIMUSample& sample) noexcept {
    for (float v : sample.raw.accel_g) {
        if (!std::isfinite(v)) return false;
    }
    for (float v : sample.raw.gyro_dps) {
        if (!std::isfinite(v)) return false;
    }
    for (float v : sample.accel_g) {
        if (!std::isfinite(v)) return false;
    }
    for (float v : sample.gyro_dps) {
        if (!std::isfinite(v)) return false;
    }
    return true;
}

}  // namespace

MotionSegmenter::MotionSegmenter(SegmentationConfig config) noexcept
    : config_(config) {}

void MotionSegmenter::reset() noexcept {
    initialized_ = false;
    device_id_ = 0;
    last_timestamp_ms_ = 0;
    state_ = SegmentationState::Idle;
    reset_tracking();
}

SegmentationState MotionSegmenter::state() const noexcept {
    return state_;
}

void MotionSegmenter::reset_tracking() noexcept {
    start_timestamp_ms_ = 0;
    end_timestamp_ms_ = 0;
    peak_timestamp_ms_ = 0;
    sample_count_ = 0;
    peak_gyro_norm_dps_ = 0.0f;
    peak_dynamic_accel_g_ = 0.0f;
    ending_start_timestamp_ms_ = 0;
}

bool MotionSegmenter::valid_config() const noexcept {
    return std::isfinite(config_.start_threshold_dps) &&
           std::isfinite(config_.end_threshold_dps) &&
           std::isfinite(config_.gravity_g) &&
           config_.start_threshold_dps > 0.0f &&
           config_.end_threshold_dps >= 0.0f &&
           config_.start_threshold_dps > config_.end_threshold_dps &&
           config_.gravity_g > 0.0f &&
           config_.min_active_duration_ms > 0U &&
           config_.end_quiet_duration_ms > 0U &&
           config_.max_active_duration_ms > 0U &&
           config_.max_sample_gap_ms > 0U;
}

void MotionSegmenter::initialize_from(
    const FilteredIMUSample& sample
) noexcept {
    initialized_ = true;
    device_id_ = sample.raw.device_id;
    last_timestamp_ms_ = sample.raw.timestamp_ms;
    state_ = SegmentationState::Idle;
    reset_tracking();
}

void MotionSegmenter::begin_active(
    const FilteredIMUSample& sample,
    float gyro_norm,
    float dyn_accel
) noexcept {
    device_id_ = sample.raw.device_id;
    state_ = SegmentationState::Active;
    start_timestamp_ms_ = sample.raw.timestamp_ms;
    end_timestamp_ms_ = sample.raw.timestamp_ms;
    peak_timestamp_ms_ = sample.raw.timestamp_ms;
    peak_gyro_norm_dps_ = gyro_norm;
    peak_dynamic_accel_g_ = dyn_accel;
    sample_count_ = 1U;
    ending_start_timestamp_ms_ = 0U;
}

void MotionSegmenter::update_peak(
    const FilteredIMUSample& sample,
    float gyro_norm,
    float dyn_accel
) noexcept {
    ++sample_count_;
    if (gyro_norm > peak_gyro_norm_dps_) {
        peak_gyro_norm_dps_ = gyro_norm;
        peak_timestamp_ms_ = sample.raw.timestamp_ms;
    }
    if (dyn_accel > peak_dynamic_accel_g_) {
        peak_dynamic_accel_g_ = dyn_accel;
    }
}

MotionSegment MotionSegmenter::finalize(
    SegmentTermination termination, std::uint64_t end_ts
) const noexcept {
    MotionSegment segment{};
    segment.device_id = device_id_;
    segment.start_timestamp_ms = start_timestamp_ms_;
    segment.end_timestamp_ms = end_ts;
    segment.peak_timestamp_ms = peak_timestamp_ms_;
    segment.sample_count = sample_count_;
    segment.peak_gyro_norm_dps = peak_gyro_norm_dps_;
    segment.peak_dynamic_accel_g = peak_dynamic_accel_g_;
    segment.termination = termination;
    return segment;
}

SegmentationStatus MotionSegmenter::process(
    const FilteredIMUSample& sample, MotionSegment& output
) noexcept {
    output = MotionSegment{};

    if (!valid_config()) {
        return SegmentationStatus::InvalidConfiguration;
    }
    if (!finite_sample(sample)) {
        return SegmentationStatus::InvalidSample;
    }

    if (!initialized_) {
        initialize_from(sample);
        return SegmentationStatus::Idle;
    }

    if (sample.raw.timestamp_ms <= last_timestamp_ms_) {
        return SegmentationStatus::NonIncreasingTimestamp;
    }

    const std::uint64_t dt_ms =
        sample.raw.timestamp_ms - last_timestamp_ms_;

    if (dt_ms > config_.max_sample_gap_ms) {
        const std::uint64_t last_valid_ts = last_timestamp_ms_;
        last_timestamp_ms_ = sample.raw.timestamp_ms;
        if (state_ == SegmentationState::Active ||
            state_ == SegmentationState::Ending) {
            output = finalize(
                SegmentTermination::DataInterrupted, last_valid_ts
            );
            state_ = SegmentationState::Idle;
            reset_tracking();
            return SegmentationStatus::SegmentEmitted;
        }
        return SegmentationStatus::SampleGapExceeded;
    }

    last_timestamp_ms_ = sample.raw.timestamp_ms;

    const float gyro_norm = gyro_norm_dps(sample.gyro_dps);
    const float dyn_accel =
        dynamic_accel_g(sample.accel_g, config_.gravity_g);

    switch (state_) {
    case SegmentationState::Idle:
        if (gyro_norm >= config_.start_threshold_dps) {
            begin_active(sample, gyro_norm, dyn_accel);
            return SegmentationStatus::Tracking;
        }
        return SegmentationStatus::Idle;

    case SegmentationState::Active:
        update_peak(sample, gyro_norm, dyn_accel);

        if ((sample.raw.timestamp_ms - start_timestamp_ms_) >=
            config_.max_active_duration_ms) {
            output = finalize(
                SegmentTermination::MaxDurationExceeded,
                sample.raw.timestamp_ms
            );
            state_ = SegmentationState::Idle;
            reset_tracking();
            return SegmentationStatus::SegmentEmitted;
        }

        if (gyro_norm < config_.end_threshold_dps) {
            state_ = SegmentationState::Ending;
            ending_start_timestamp_ms_ = sample.raw.timestamp_ms;
            end_timestamp_ms_ = sample.raw.timestamp_ms;
            return SegmentationStatus::AwaitingQuiet;
        }
        return SegmentationStatus::Tracking;

    case SegmentationState::Ending:
        if (gyro_norm >= config_.start_threshold_dps) {
            state_ = SegmentationState::Active;
            update_peak(sample, gyro_norm, dyn_accel);
            ending_start_timestamp_ms_ = 0U;
            return SegmentationStatus::Tracking;
        }

        if ((sample.raw.timestamp_ms - ending_start_timestamp_ms_) >=
            config_.end_quiet_duration_ms) {
            const std::uint64_t duration =
                end_timestamp_ms_ - start_timestamp_ms_;
            if (duration >= config_.min_active_duration_ms) {
                output = finalize(
                    SegmentTermination::Normal, end_timestamp_ms_
                );
                state_ = SegmentationState::Idle;
                reset_tracking();
                return SegmentationStatus::SegmentEmitted;
            }
            state_ = SegmentationState::Idle;
            reset_tracking();
            return SegmentationStatus::SegmentRejected;
        }
        return SegmentationStatus::AwaitingQuiet;
    }

    return SegmentationStatus::Idle;
}

}  // namespace motionbeat
