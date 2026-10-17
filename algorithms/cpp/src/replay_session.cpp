#include "motionbeat/replay_session.hpp"

#include <cstdint>

namespace motionbeat {

namespace {

const char* classify_reason(ClassifyStatus s) noexcept {
    switch (s) {
        case ClassifyStatus::Accepted:             return "";
        case ClassifyStatus::RejectedUnknown:      return "unknown_or_ambiguous";
        case ClassifyStatus::RejectedAbnormal:     return "abnormal_termination";
        case ClassifyStatus::RejectedDuplicate:    return "duplicate_segment";
        case ClassifyStatus::RejectedInvalidFeature: return "invalid_feature";
        case ClassifyStatus::InvalidConfiguration: return "invalid_config";
        default: return "unknown";
    }
}

}  // namespace

GestureReplaySession::GestureReplaySession(ReplaySessionConfig config) noexcept
    : config_(config),
      stream_(config_.stream),
      segmenter_(config_.segmentation),
      extractor_(config_.gravity),
      classifier_(config_.classifier) {}

void GestureReplaySession::reset() noexcept {
    stream_.reset();
    segmenter_.reset();
    extractor_.reset();
    classifier_.reset();
    prev_seg_state_ = SegmentationState::Idle;
    last_gesture_label_ = GestureLabel::Unknown;
    total_samples_ = 0;
    total_events_ = 0;
    next_segment_id_ = 1;
    device_id_ = 0;
    last_sequence_ = 0;
    last_timestamp_ms_ = 0;
    have_last_ = false;
}

ReplaySampleStatus GestureReplaySession::process_sample(
    const IMUSample& sample, ReplayEvent& output
) noexcept {
    output = ReplayEvent{};

    ++total_samples_;
    device_id_ = sample.device_id;
    last_sequence_ = sample.sequence;
    last_timestamp_ms_ = sample.timestamp_ms;
    have_last_ = true;

    FilteredIMUSample filtered{};
    const IMUStreamStatus stream_st = stream_.process(sample, filtered);
    if (stream_st != IMUStreamStatus::Accepted &&
        stream_st != IMUStreamStatus::ResetAfterTimeGap &&
        stream_st != IMUStreamStatus::ResetAfterSequenceGap) {
        return ReplaySampleStatus::SampleRejected;
    }

    MotionSegment segment{};
    const SegmentationStatus seg_st = segmenter_.process(filtered, segment);
    const SegmentationState cur_state = segmenter_.state();

    if (cur_state == SegmentationState::Active &&
        prev_seg_state_ != SegmentationState::Active) {
        extractor_.begin(filtered.raw.timestamp_ms);
        extractor_.accumulate(filtered);
    } else if (cur_state == SegmentationState::Active &&
               prev_seg_state_ == SegmentationState::Active) {
        extractor_.accumulate(filtered);
    } else if (cur_state == SegmentationState::Ending &&
               prev_seg_state_ == SegmentationState::Active) {
        extractor_.accumulate(filtered);
    }

    ReplaySampleStatus result = ReplaySampleStatus::Accepted;

    if (seg_st == SegmentationStatus::SegmentEmitted) {
        if (segment.termination == SegmentTermination::Normal) {
            extractor_.finish(segment.end_timestamp_ms);
            const MotionFeatures features = extractor_.extract();
            GestureEvent gesture{};
            const ClassifyStatus cls_st =
                classifier_.classify(segment, features, gesture);
            last_gesture_label_ = gesture.label;

            output.segment = segment;
            output.gesture = gesture;
            output.classify_status = cls_st;
            output.rejection_reason = classify_reason(cls_st);
            output.segment_id = next_segment_id_++;

            if (cls_st == ClassifyStatus::Accepted &&
                gesture.label != GestureLabel::Unknown) {
                ++total_events_;
                result = ReplaySampleStatus::EventEmitted;
            } else {
                output.gesture.event_id = 0;
                result = ReplaySampleStatus::NoGesture;
            }
        } else {
            output.segment = segment;
            output.classify_status = ClassifyStatus::RejectedAbnormal;
            output.rejection_reason = "abnormal_termination";
            output.segment_id = next_segment_id_++;
            output.gesture.event_id = 0;
            result = ReplaySampleStatus::NoGesture;
        }
        extractor_.reset();
    } else if (seg_st == SegmentationStatus::SegmentRejected) {
        extractor_.reset();
        result = ReplaySampleStatus::Accepted;
    }

    prev_seg_state_ = cur_state;
    return result;
}

void GestureReplaySession::finish(
    std::vector<ReplayEvent>& pending
) noexcept {
    pending.clear();

    if (segmenter_.state() == SegmentationState::Idle || !have_last_) {
        return;
    }

    const std::uint32_t dev = device_id_;
    std::uint32_t seq = last_sequence_ + 1;
    std::uint64_t ts = last_timestamp_ms_ + 20;

    for (int i = 0; i < 12; ++i) {
        IMUSample quiet{};
        quiet.device_id = dev;
        quiet.sequence = seq + static_cast<std::uint32_t>(i);
        quiet.timestamp_ms = ts + static_cast<std::uint64_t>(i) * 20;
        quiet.accel_g = {0.0f, 0.0f, 1.0f};
        quiet.gyro_dps = {0.0f, 0.0f, 0.0f};

        ReplayEvent ev{};
        const ReplaySampleStatus st = process_sample(quiet, ev);
        if (st == ReplaySampleStatus::EventEmitted ||
            st == ReplaySampleStatus::NoGesture) {
            ev.flushed = true;
            pending.push_back(ev);
        }
    }
}

std::uint32_t GestureReplaySession::device_id() const noexcept {
    return device_id_;
}

GestureLabel GestureReplaySession::last_gesture_label() const noexcept {
    return last_gesture_label_;
}

std::uint32_t GestureReplaySession::total_samples() const noexcept {
    return total_samples_;
}

std::uint32_t GestureReplaySession::total_events() const noexcept {
    return total_events_;
}

}  // namespace motionbeat
