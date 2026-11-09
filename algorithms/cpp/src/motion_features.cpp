#include "motionbeat/motion_features.hpp"

#include <cmath>
#include <cstdint>

namespace motionbeat {

namespace {

bool finite_sample(const FilteredIMUSample& s) noexcept {
    for (float v : s.accel_g) {
        if (!std::isfinite(v)) return false;
    }
    for (float v : s.gyro_dps) {
        if (!std::isfinite(v)) return false;
    }
    for (float v : s.raw.accel_g) {
        if (!std::isfinite(v)) return false;
    }
    for (float v : s.raw.gyro_dps) {
        if (!std::isfinite(v)) return false;
    }
    return true;
}

}  // namespace

MotionFeatureExtractor::MotionFeatureExtractor(GravityModel gravity) noexcept
    : gravity_(gravity) {}

void MotionFeatureExtractor::reset() noexcept {
    start_ts_ = 0;
    end_ts_ = 0;
    count_ = 0;
    active_ = false;
    finished_ = false;
    for (auto& a : accel_) {
        a = Accumulator{};
    }
    for (auto& a : gyro_) {
        a = Accumulator{};
    }
}

void MotionFeatureExtractor::begin(std::uint64_t timestamp_ms) noexcept {
    reset();
    start_ts_ = timestamp_ms;
    active_ = true;
    finished_ = false;
}

void MotionFeatureExtractor::update_accumulator(
    Accumulator& acc, float value, std::uint64_t ts
) noexcept {
    if (!acc.initialized) {
        acc.min = value;
        acc.max = value;
        acc.min_ts = ts;
        acc.max_ts = ts;
        acc.initialized = true;
    } else {
        if (value < acc.min) {
            acc.min = value;
            acc.min_ts = ts;
        }
        if (value > acc.max) {
            acc.max = value;
            acc.max_ts = ts;
        }
    }
    acc.sum += static_cast<double>(value);

    // Early window: the first kDirectionWindow samples.
    if (acc.early_n < kDirectionWindow) {
        acc.early_sum += value;
        ++acc.early_n;
    }
    // Late window: a fixed-size ring of the most recent samples.
    if (acc.ring_n < kDirectionWindow) {
        acc.ring[acc.ring_pos] = value;
        acc.late_sum += value;
        acc.ring_pos = (acc.ring_pos + 1U) % kDirectionWindow;
        ++acc.ring_n;
    } else {
        acc.late_sum -= acc.ring[acc.ring_pos];
        acc.ring[acc.ring_pos] = value;
        acc.late_sum += value;
        acc.ring_pos = (acc.ring_pos + 1U) % kDirectionWindow;
    }
}

bool MotionFeatureExtractor::accumulate(
    const FilteredIMUSample& sample
) noexcept {
    if (!active_ || finished_) {
        return false;
    }
    if (!finite_sample(sample)) {
        return false;
    }

    const std::uint64_t ts = sample.raw.timestamp_ms;
    const float gravity_component = gravity_.sign * gravity_.magnitude_g;

    for (std::size_t i = 0; i < 3; ++i) {
        float a = sample.accel_g[i];
        if (static_cast<std::uint32_t>(i) == gravity_.axis) {
            a -= gravity_component;
        }
        update_accumulator(accel_[i], a, ts);
        update_accumulator(gyro_[i], sample.gyro_dps[i], ts);
    }
    ++count_;
    return true;
}

void MotionFeatureExtractor::finish(std::uint64_t timestamp_ms) noexcept {
    if (!active_) {
        return;
    }
    end_ts_ = timestamp_ms;
    finished_ = true;
    active_ = false;
}

MotionFeatures MotionFeatureExtractor::extract() const noexcept {
    MotionFeatures f{};
    f.start_timestamp_ms = start_ts_;
    f.end_timestamp_ms = end_ts_;
    f.sample_count = count_;
    f.duration_ms = static_cast<float>(
        end_ts_ > start_ts_ ? end_ts_ - start_ts_ : 0U
    );

    for (std::size_t i = 0; i < 3; ++i) {
        const Accumulator& src = accel_[i];
        AxisFeature& dst = f.accel_g[i];
        dst.min_value = src.min;
        dst.max_value = src.max;
        dst.mean_value = count_ > 0U
            ? static_cast<float>(src.sum / static_cast<double>(count_))
            : 0.0f;
        dst.min_timestamp_ms = src.min_ts;
        dst.max_timestamp_ms = src.max_ts;
        dst.peak_to_peak = src.max - src.min;
        dst.early_mean = src.early_n > 0U
            ? src.early_sum / static_cast<float>(src.early_n)
            : dst.mean_value;
        dst.late_mean = src.ring_n > 0U
            ? src.late_sum / static_cast<float>(src.ring_n)
            : dst.mean_value;
    }
    for (std::size_t i = 0; i < 3; ++i) {
        const Accumulator& src = gyro_[i];
        AxisFeature& dst = f.gyro_dps[i];
        dst.min_value = src.min;
        dst.max_value = src.max;
        dst.mean_value = count_ > 0U
            ? static_cast<float>(src.sum / static_cast<double>(count_))
            : 0.0f;
        dst.min_timestamp_ms = src.min_ts;
        dst.max_timestamp_ms = src.max_ts;
        dst.peak_to_peak = src.max - src.min;
        dst.early_mean = dst.mean_value;
        dst.late_mean = dst.mean_value;
    }
    return f;
}

std::uint32_t MotionFeatureExtractor::sample_count() const noexcept {
    return count_;
}

bool MotionFeatureExtractor::active() const noexcept {
    return active_;
}

}  // namespace motionbeat
