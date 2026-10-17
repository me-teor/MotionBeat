#pragma once

#include "motionbeat/motion_features.hpp"
#include "motionbeat/segmentation.hpp"
#include "motionbeat/types.hpp"

#include <cstdint>

namespace motionbeat {

// Maps sensor axes to the operational frame used for direction labels.
// horizontal_axis and vertical_axis must be distinct sensor axes (0/1/2).
// A positive sign means the sensor's positive direction maps to the positive
// operational direction (Right for horizontal, Up for vertical).
struct CoordinateConfig {
    std::uint32_t horizontal_axis = 0;   // sensor axis for Left/Right
    std::uint32_t vertical_axis = 1;     // sensor axis for Up/Down
    float horizontal_sign = 1.0f;        // +1 or -1
    float vertical_sign = 1.0f;          // +1 or -1
};

// All defaults are INITIAL GUESSES, not calibrated on real hardware.
struct ClassifierConfig {
    CoordinateConfig coords{};
    GravityModel gravity{};

    // Minimum peak-to-peak dynamic acceleration (g) on the dominant axis for
    // a movement to count as directional. Below this -> Unknown.
    float min_dominant_accel_g = 0.5f;

    // A movement is ambiguous (-> Unknown) when the secondary-axis peak-to-peak
    // exceeds this ratio of the dominant-axis peak-to-peak.
    float ambiguity_ratio = 0.6f;
};

enum class ClassifyStatus {
    Accepted,
    RejectedUnknown,         // too weak or ambiguous; output.label == Unknown
    RejectedAbnormal,        // segment terminated abnormally (gap / max dur)
    RejectedDuplicate,       // same segment already classified
    RejectedInvalidFeature,  // features empty / non-finite
    InvalidConfiguration
};

// Rule-based four-direction classifier. One instance per device/session.
// Not thread-safe. Call reset() on disconnect/session restart.
//
// Direction logic (fixed-pose rule classifier):
//   1. Remove gravity per-axis -> dynamic acceleration.
//   2. Pick the operational axis (horizontal/vertical) with the larger
//      peak-to-peak dynamic acceleration as the dominant axis.
//   3. If dominant < min_dominant_accel_g -> Unknown.
//   4. If secondary > dominant * ambiguity_ratio -> Unknown (ambiguous).
//   5. Direction sign from peak timing: if the positive peak is reached at or
//      before the negative peak, the movement is in the sensor-positive
//      direction; otherwise sensor-negative. The coordinate sign then maps
//      that to the operational direction (Up/Down/Left/Right).
//   6. Abnormal segments (DataInterrupted / MaxDurationExceeded) are never
//      classified as a direction.
class GestureClassifier {
public:
    explicit GestureClassifier(ClassifierConfig config = {}) noexcept;

    void reset() noexcept;

    ClassifyStatus classify(
        const MotionSegment& segment,
        const MotionFeatures& features,
        GestureEvent& output
    ) noexcept;

    std::uint64_t last_event_id() const noexcept;

private:
    bool valid_config() const noexcept;
    bool finite_features(const MotionFeatures& f) const noexcept;
    GestureEvent make_event(
        const MotionSegment& segment,
        GestureLabel label,
        float confidence
    ) const noexcept;

    ClassifierConfig config_{};
    std::uint64_t next_event_id_ = 1U;
    std::uint64_t last_start_ms_ = 0;
    std::uint64_t last_end_ms_ = 0;
    bool has_last_ = false;
};

}  // namespace motionbeat
