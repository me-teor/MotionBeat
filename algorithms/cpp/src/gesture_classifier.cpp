#include "motionbeat/gesture_classifier.hpp"

#include <cmath>
#include <cstdint>

namespace motionbeat {

namespace {

bool finite_axis(const AxisFeature& a) noexcept {
    return std::isfinite(a.min_value) &&
           std::isfinite(a.max_value) &&
           std::isfinite(a.mean_value) &&
           std::isfinite(a.peak_to_peak) &&
           std::isfinite(a.early_mean) &&
           std::isfinite(a.late_mean);
}

float clamp01(float x) noexcept {
    if (x < 0.0f) return 0.0f;
    if (x > 1.0f) return 1.0f;
    return x;
}

}  // namespace

GestureClassifier::GestureClassifier(ClassifierConfig config) noexcept
    : config_(config) {}

void GestureClassifier::reset() noexcept {
    next_event_id_ = 1U;
    last_start_ms_ = 0;
    last_end_ms_ = 0;
    has_last_ = false;
}

std::uint64_t GestureClassifier::last_event_id() const noexcept {
    return next_event_id_ > 1U ? next_event_id_ - 1U : 0U;
}

bool GestureClassifier::valid_config() const noexcept {
    const auto& c = config_.coords;
    const auto& g = config_.gravity;
    return c.horizontal_axis < 3U &&
           c.vertical_axis < 3U &&
           c.horizontal_axis != c.vertical_axis &&
           std::isfinite(c.horizontal_sign) &&
           c.horizontal_sign != 0.0f &&
           std::isfinite(c.vertical_sign) &&
           c.vertical_sign != 0.0f &&
           g.axis < 3U &&
           std::isfinite(g.sign) &&
           g.sign != 0.0f &&
           std::isfinite(g.magnitude_g) &&
           g.magnitude_g > 0.0f &&
           std::isfinite(config_.min_dominant_accel_g) &&
           config_.min_dominant_accel_g > 0.0f &&
           std::isfinite(config_.ambiguity_ratio) &&
           config_.ambiguity_ratio > 0.0f &&
           config_.ambiguity_ratio < 1.0f;
}

bool GestureClassifier::finite_features(
    const MotionFeatures& f
) const noexcept {
    for (const auto& a : f.accel_g) {
        if (!finite_axis(a)) return false;
    }
    for (const auto& a : f.gyro_dps) {
        if (!finite_axis(a)) return false;
    }
    return true;
}

GestureEvent GestureClassifier::make_event(
    const MotionSegment& segment,
    GestureLabel label,
    float confidence
) const noexcept {
    GestureEvent e{};
    e.device_id = segment.device_id;
    e.event_id = next_event_id_;
    e.label = label;
    e.start_timestamp_ms = segment.start_timestamp_ms;
    e.end_timestamp_ms = segment.end_timestamp_ms;
    // The event instant is the moment of peak motion intensity.
    e.timestamp_ms = segment.peak_timestamp_ms;
    e.confidence = confidence;
    return e;
}

ClassifyStatus GestureClassifier::classify(
    const MotionSegment& segment,
    const MotionFeatures& features,
    GestureEvent& output
) noexcept {
    output = GestureEvent{};

    if (!valid_config()) {
        return ClassifyStatus::InvalidConfiguration;
    }

    if (!finite_features(features)) {
        return ClassifyStatus::RejectedInvalidFeature;
    }

    if (has_last_ &&
        segment.start_timestamp_ms == last_start_ms_ &&
        segment.end_timestamp_ms == last_end_ms_) {
        return ClassifyStatus::RejectedDuplicate;
    }

    has_last_ = true;
    last_start_ms_ = segment.start_timestamp_ms;
    last_end_ms_ = segment.end_timestamp_ms;

    if (segment.termination != SegmentTermination::Normal) {
        return ClassifyStatus::RejectedAbnormal;
    }

    if (features.sample_count == 0U) {
        return ClassifyStatus::RejectedInvalidFeature;
    }

    const AxisFeature& h = features.accel_g[config_.coords.horizontal_axis];
    const AxisFeature& v = features.accel_g[config_.coords.vertical_axis];

    const float h_pp = h.peak_to_peak;
    const float v_pp = v.peak_to_peak;

    const bool vertical_dominant = v_pp >= h_pp;
    const float dom_pp = vertical_dominant ? v_pp : h_pp;
    const float sub_pp = vertical_dominant ? h_pp : v_pp;

    if (dom_pp < config_.min_dominant_accel_g) {
        output = make_event(segment, GestureLabel::Unknown, 0.0f);
        return ClassifyStatus::RejectedUnknown;
    }

    if (sub_pp > dom_pp * config_.ambiguity_ratio) {
        const float confidence = clamp01(
            1.0f - (dom_pp > 0.0f ? sub_pp / dom_pp : 1.0f)
        );
        output = make_event(segment, GestureLabel::Unknown, confidence);
        return ClassifyStatus::RejectedUnknown;
    }

    const AxisFeature& dom = vertical_dominant ? v : h;
    // Direction of travel from the early/late averages. The previous rule
    // compared the timestamps of the per-axis min/max, which on real wrist
    // motion is unstable: the same gesture flips it about half the time.
    const bool sensor_positive = (dom.early_mean - dom.late_mean) > 0.0f;
    const float sign = vertical_dominant
        ? config_.coords.vertical_sign
        : config_.coords.horizontal_sign;
    const bool op_positive = sensor_positive
        ? (sign > 0.0f)
        : (sign < 0.0f);

    GestureLabel label = GestureLabel::Unknown;
    if (vertical_dominant) {
        label = op_positive ? GestureLabel::Up : GestureLabel::Down;
    } else {
        label = op_positive ? GestureLabel::Right : GestureLabel::Left;
    }

    const float confidence = clamp01(
        1.0f - (dom_pp > 0.0f ? sub_pp / dom_pp : 0.0f)
    );

    output = make_event(segment, label, confidence);
    ++next_event_id_;
    return ClassifyStatus::Accepted;
}

}  // namespace motionbeat
