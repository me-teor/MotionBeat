#pragma once

#include "motionbeat/gesture_classifier.hpp"
#include "motionbeat/imu_stream.hpp"
#include "motionbeat/motion_features.hpp"
#include "motionbeat/segmentation.hpp"
#include "motionbeat/types.hpp"

#include <cstdint>
#include <string>
#include <vector>

namespace motionbeat {

struct ReplaySessionConfig {
    IMUStreamConfig stream{};
    SegmentationConfig segmentation{};
    GravityModel gravity{};
    ClassifierConfig classifier{};
};

struct ReplayEvent {
    std::uint64_t segment_id = 0;
    MotionSegment segment;
    GestureEvent gesture;
    ClassifyStatus classify_status = ClassifyStatus::Accepted;
    std::string rejection_reason;
    bool flushed = false;
};

enum class ReplaySampleStatus {
    Accepted,
    EventEmitted,
    NoGesture,
    SampleRejected
};

// Replays IMU samples through C2 -> C3 -> C4 only (no C5 rhythm scoring,
// no BeatMap, no BLE time sync). One instance per device/session.
// Not thread-safe. Deterministic: identical input yields identical output.
class GestureReplaySession {
public:
    explicit GestureReplaySession(ReplaySessionConfig config = {}) noexcept;

    void reset() noexcept;

    ReplaySampleStatus process_sample(
        const IMUSample& sample, ReplayEvent& output
    ) noexcept;

    // Drain any in-flight segment by feeding synthetic quiet samples so the
    // segmenter finalizes. Does not modify C3; uses gyro=0, accel=gravity
    // samples at 20ms intervals for up to 200ms. Emitted events are appended
    // to `pending`.
    void finish(std::vector<ReplayEvent>& pending) noexcept;

    std::uint32_t device_id() const noexcept;
    GestureLabel last_gesture_label() const noexcept;
    std::uint32_t total_samples() const noexcept;
    std::uint32_t total_events() const noexcept;

private:
    ReplaySessionConfig config_{};
    IMUStreamProcessor stream_;
    MotionSegmenter segmenter_;
    MotionFeatureExtractor extractor_;
    GestureClassifier classifier_;

    SegmentationState prev_seg_state_ = SegmentationState::Idle;
    GestureLabel last_gesture_label_ = GestureLabel::Unknown;
    std::uint32_t total_samples_ = 0;
    std::uint32_t total_events_ = 0;
    std::uint64_t next_segment_id_ = 1;
    std::uint32_t device_id_ = 0;
    std::uint32_t last_sequence_ = 0;
    std::uint64_t last_timestamp_ms_ = 0;
    bool have_last_ = false;
};

}  // namespace motionbeat
