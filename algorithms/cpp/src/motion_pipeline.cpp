#include "motionbeat/motion_pipeline.hpp"

#include <cstdint>

namespace motionbeat {

MotionPipeline::MotionPipeline(PipelineConfig config) noexcept
    : config_(config),
      stream_(config_.stream),
      segmenter_(config_.segmentation),
      extractor_(config_.gravity),
      classifier_(config_.classifier),
      judge_(config_.judge) {}

void MotionPipeline::start(
    const BeatMap& beatmap,
    std::uint32_t player_id,
    std::uint32_t device_id,
    TimeMap time_map
) noexcept {
    stream_.reset();
    segmenter_.reset();
    extractor_.reset();
    classifier_.reset();
    judge_.reset(beatmap, player_id);
    time_map_ = time_map;
    device_id_ = device_id;
    started_ = true;
    prev_seg_state_ = SegmentationState::Idle;
    last_gesture_label_ = GestureLabel::Unknown;
}

void MotionPipeline::reset() noexcept {
    stream_.reset();
    segmenter_.reset();
    extractor_.reset();
    classifier_.reset();
    judge_.reset();
    time_map_ = TimeMap{};
    device_id_ = 0;
    started_ = false;
    prev_seg_state_ = SegmentationState::Idle;
    last_gesture_label_ = GestureLabel::Unknown;
}

PipelineStatus MotionPipeline::process_sample(
    const IMUSample& sample, ScoreResult& output
) noexcept {
    output = ScoreResult{};

    if (!started_) {
        return PipelineStatus::NotStarted;
    }
    if (judge_.state() == GameState::Idle) {
        return PipelineStatus::NotStarted;
    }
    if (judge_.state() == GameState::Paused) {
        return PipelineStatus::Paused;
    }
    if (judge_.state() == GameState::Finished) {
        return PipelineStatus::Finished;
    }

    // ---- C2: filter / validate ----
    FilteredIMUSample filtered{};
    const IMUStreamStatus stream_st = stream_.process(sample, filtered);
    if (stream_st != IMUStreamStatus::Accepted &&
        stream_st != IMUStreamStatus::ResetAfterTimeGap &&
        stream_st != IMUStreamStatus::ResetAfterSequenceGap) {
        return PipelineStatus::SampleRejected;
    }

    // ---- C3: segmentation ----
    MotionSegment segment{};
    const SegmentationStatus seg_st = segmenter_.process(filtered, segment);
    const SegmentationState cur_seg_state = segmenter_.state();

    // Drive the feature extractor from segmenter state transitions.
    if (cur_seg_state == SegmentationState::Active &&
        prev_seg_state_ != SegmentationState::Active) {
        extractor_.begin(filtered.raw.timestamp_ms);
        extractor_.accumulate(filtered);
    } else if (cur_seg_state == SegmentationState::Active &&
               prev_seg_state_ == SegmentationState::Active) {
        extractor_.accumulate(filtered);
    } else if (cur_seg_state == SegmentationState::Ending &&
               prev_seg_state_ == SegmentationState::Active) {
        extractor_.accumulate(filtered);
    }

    PipelineStatus result = PipelineStatus::Accepted;

    if (seg_st == SegmentationStatus::SegmentEmitted) {
        if (segment.termination == SegmentTermination::Normal) {
            // ---- C4: features + classification ----
            extractor_.finish(segment.end_timestamp_ms);
            const MotionFeatures features = extractor_.extract();
            GestureEvent gesture{};
            const ClassifyStatus cls_st =
                classifier_.classify(segment, features, gesture);
            last_gesture_label_ = gesture.label;

            if (cls_st == ClassifyStatus::Accepted &&
                gesture.label != GestureLabel::Unknown) {
                // ---- time map -> C5 ----
                const std::int64_t song_time_signed =
                    static_cast<std::int64_t>(gesture.timestamp_ms) +
                    time_map_.offset_ms;
                ActionInput action{};
                action.event_id = gesture.event_id;
                action.label = gesture.label;
                action.song_time_ms = static_cast<std::uint64_t>(
                    song_time_signed > 0 ? song_time_signed : 0
                );
                const JudgeStatus judge_st =
                    judge_.process_action(action, output);
                result = (judge_st == JudgeStatus::Accepted)
                    ? PipelineStatus::GestureEmitted
                    : PipelineStatus::GestureRejected;
            } else {
                result = PipelineStatus::NoGesture;
            }
        } else {
            // Abnormal termination (data gap / max duration): no scoring.
            result = PipelineStatus::NoGesture;
        }
        extractor_.reset();
    } else if (seg_st == SegmentationStatus::SegmentRejected) {
        extractor_.reset();
        result = PipelineStatus::NoGesture;
    }

    prev_seg_state_ = cur_seg_state;
    return result;
}

PipelineStatus MotionPipeline::advance_song_time(
    std::uint64_t song_time_ms, std::vector<ScoreResult>& misses
) noexcept {
    misses.clear();
    if (!started_) {
        return PipelineStatus::NotStarted;
    }
    const JudgeStatus st = judge_.advance_song_time(song_time_ms, misses);
    switch (st) {
        case JudgeStatus::Accepted:      return PipelineStatus::Accepted;
        case JudgeStatus::Paused:        return PipelineStatus::Paused;
        case JudgeStatus::Finished:      return PipelineStatus::Finished;
        case JudgeStatus::NotStarted:    return PipelineStatus::NotStarted;
        default:                         return PipelineStatus::SampleRejected;
    }
}

void MotionPipeline::pause() noexcept {
    judge_.pause();
}

void MotionPipeline::resume() noexcept {
    judge_.resume();
}

void MotionPipeline::finish_song(
    std::vector<ScoreResult>& settlements
) noexcept {
    judge_.finish_song(settlements);
}

std::uint32_t MotionPipeline::player_id() const noexcept {
    return judge_.player_id();
}

std::uint32_t MotionPipeline::device_id() const noexcept {
    return device_id_;
}

std::uint32_t MotionPipeline::score() const noexcept {
    return judge_.score();
}

std::uint32_t MotionPipeline::combo() const noexcept {
    return judge_.combo();
}

std::uint32_t MotionPipeline::max_combo() const noexcept {
    return judge_.max_combo();
}

std::uint32_t MotionPipeline::perfect_count() const noexcept {
    return judge_.perfect_count();
}

std::uint32_t MotionPipeline::great_count() const noexcept {
    return judge_.great_count();
}

std::uint32_t MotionPipeline::good_count() const noexcept {
    return judge_.good_count();
}

std::uint32_t MotionPipeline::miss_count() const noexcept {
    return judge_.miss_count();
}

GameState MotionPipeline::state() const noexcept {
    return judge_.state();
}

GestureLabel MotionPipeline::last_gesture_label() const noexcept {
    return last_gesture_label_;
}

}  // namespace motionbeat
