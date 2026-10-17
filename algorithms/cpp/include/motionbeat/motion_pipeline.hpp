#pragma once

#include "motionbeat/beatmap.hpp"
#include "motionbeat/gesture_classifier.hpp"
#include "motionbeat/imu_stream.hpp"
#include "motionbeat/motion_features.hpp"
#include "motionbeat/rhythm_judge.hpp"
#include "motionbeat/segmentation.hpp"
#include "motionbeat/types.hpp"

#include <cstdint>
#include <vector>

namespace motionbeat {

// Song-time mapping used for offline/replay testing. Real BLE time sync is
// NOT implemented here; the external adapter layer must supply a calibrated
// offset. song_time_ms = device_time_ms + offset_ms. offset_ms must be chosen
// so that song_time_ms stays non-negative for all action timestamps.
struct TimeMap {
    std::int64_t offset_ms = 0;
};

struct PipelineConfig {
    IMUStreamConfig stream{};
    SegmentationConfig segmentation{};
    GravityModel gravity{};
    ClassifierConfig classifier{};
    RhythmJudgeConfig judge{};
};

enum class PipelineStatus {
    Accepted,           // sample processed, no scoring event this call
    GestureEmitted,     // a gesture was classified and scored; output holds it
    GestureRejected,    // gesture classified but judge rejected (no match/dup)
    NoGesture,          // segment ended without a valid gesture (unknown/abnormal/noise)
    SampleRejected,     // C2/C3 rejected the sample (invalid/duplicate/regression)
    NotStarted,         // start() not called or beatmap invalid
    Paused,
    Finished,
    InvalidConfiguration
};

// End-to-end pipeline wiring C2 -> C3 -> C4 -> time map -> C5 for one device
// and one player. Not thread-safe. One instance per player/device pair.
//
// Lifecycle:
//   start(beatmap, player, device, time_map) -> process_sample(...) per IMU
//   sample, advance_song_time(...) to settle timeouts, pause/resume,
//   finish_song(...) to settle leftover notes, reset() to return to idle.
class MotionPipeline {
public:
    explicit MotionPipeline(PipelineConfig config = {}) noexcept;

    void start(
        const BeatMap& beatmap,
        std::uint32_t player_id,
        std::uint32_t device_id,
        TimeMap time_map
    ) noexcept;
    void reset() noexcept;

    PipelineStatus process_sample(
        const IMUSample& sample, ScoreResult& output
    ) noexcept;

    PipelineStatus advance_song_time(
        std::uint64_t song_time_ms, std::vector<ScoreResult>& misses
    ) noexcept;

    void pause() noexcept;
    void resume() noexcept;
    void finish_song(std::vector<ScoreResult>& settlements) noexcept;

    std::uint32_t player_id() const noexcept;
    std::uint32_t device_id() const noexcept;
    std::uint32_t score() const noexcept;
    std::uint32_t combo() const noexcept;
    std::uint32_t max_combo() const noexcept;
    std::uint32_t perfect_count() const noexcept;
    std::uint32_t great_count() const noexcept;
    std::uint32_t good_count() const noexcept;
    std::uint32_t miss_count() const noexcept;
    GameState state() const noexcept;
    // Label of the most recently classified gesture (Unknown if none/rejected).
    GestureLabel last_gesture_label() const noexcept;

private:
    PipelineConfig config_{};
    IMUStreamProcessor stream_;
    MotionSegmenter segmenter_;
    MotionFeatureExtractor extractor_;
    GestureClassifier classifier_;
    RhythmJudge judge_;

    TimeMap time_map_{};
    std::uint32_t device_id_ = 0;
    bool started_ = false;
    SegmentationState prev_seg_state_ = SegmentationState::Idle;
    GestureLabel last_gesture_label_ = GestureLabel::Unknown;
};

}  // namespace motionbeat
