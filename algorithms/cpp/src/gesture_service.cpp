// 流式手势服务：从 stdin 逐行读 IMU 样本，向 stdout 输出识别到的手势。
//
// 用途：给 PC 桥接进程（pc-bridge）当子进程用，避免把分类器再实现一遍。
// 行协议（stdin）：
//   device_id sequence timestamp_ms ax ay az gx gy gz
// 输出（stdout，每行一个事件）：
//   event <label> <start_ms> <end_ms> <peak_ms> <confidence>
// 错误（stderr）：以 "error: " 开头，不中断主循环。
//
// 与离线 replay_tool 共用同一套 segmenter/features/classifier，不引入第二份算法。

#include "motionbeat/coordinate_config_loader.hpp"
#include "motionbeat/gesture_classifier.hpp"
#include "motionbeat/imu_stream.hpp"
#include "motionbeat/motion_features.hpp"
#include "motionbeat/segmentation.hpp"

#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <sstream>
#include <string>

namespace {

using namespace motionbeat;

const char* label_name(GestureLabel label) noexcept {
    switch (label) {
    case GestureLabel::Up: return "Up";
    case GestureLabel::Down: return "Down";
    case GestureLabel::Left: return "Left";
    case GestureLabel::Right: return "Right";
    default: return "Unknown";
    }
}

}  // namespace

int main(int argc, char** argv) {
    IMUStreamConfig stream_config{};
    SegmentationConfig segmentation_config{};
    GravityModel gravity{};
    ClassifierConfig classifier_config{};

    for (int i = 1; i < argc; ++i) {
        const std::string arg = argv[i];
        if (arg == "--coordinate-config" && i + 1 < argc) {
            const auto loaded = load_coordinate_config_json(argv[++i]);
            if (!loaded.ok) {
                std::cerr << "error: " << loaded.error_message << '\n';
                return 2;
            }
            classifier_config.coords = loaded.config;
        } else if (arg == "--help" || arg == "-h") {
            std::cout << "usage: gesture_service [--coordinate-config <json>]\n";
            return 0;
        } else {
            std::cerr << "error: unknown argument " << arg << '\n';
            return 2;
        }
    }

    IMUStreamProcessor stream(stream_config);
    MotionSegmenter segmenter(segmentation_config);
    MotionFeatureExtractor extractor(gravity);
    GestureClassifier classifier(classifier_config);

    SegmentationState prev_state = SegmentationState::Idle;
    std::uint64_t next_event_id = 1;

    std::string line;
    while (std::getline(std::cin, line)) {
        if (line.empty() || line[0] == '#') continue;

        std::istringstream in(line);
        IMUSample sample{};
        int axis = 0;
        if (!(in >> sample.device_id >> sample.sequence >> sample.timestamp_ms)) {
            std::cerr << "error: malformed line: " << line << '\n';
            continue;
        }

        bool ok = true;
        for (axis = 0; axis < 3; ++axis) {
            float v = 0.0f;
            if (!(in >> v)) { ok = false; break; }
            sample.accel_g[axis] = v;
        }
        if (ok) {
            for (axis = 0; axis < 3; ++axis) {
                float v = 0.0f;
                if (!(in >> v)) { ok = false; break; }
                sample.gyro_dps[axis] = v;
            }
        }
        if (!ok) {
            std::cerr << "error: incomplete line: " << line << '\n';
            continue;
        }

        FilteredIMUSample filtered{};
        const IMUStreamStatus st = stream.process(sample, filtered);
        if (st != IMUStreamStatus::Accepted &&
            st != IMUStreamStatus::ResetAfterTimeGap &&
            st != IMUStreamStatus::ResetAfterSequenceGap) {
            continue;
        }

        MotionSegment segment{};
        const SegmentationStatus seg_st = segmenter.process(filtered, segment);
        const SegmentationState cur_state = segmenter.state();

        if (cur_state == SegmentationState::Active &&
            prev_state != SegmentationState::Active) {
            extractor.begin(filtered.raw.timestamp_ms);
            extractor.accumulate(filtered);
        } else if (cur_state == SegmentationState::Active ||
                   (cur_state == SegmentationState::Ending &&
                    prev_state == SegmentationState::Active)) {
            extractor.accumulate(filtered);
        }

        if (seg_st == SegmentationStatus::SegmentEmitted) {
            if (segment.termination == SegmentTermination::Normal) {
                extractor.finish(segment.end_timestamp_ms);
                const MotionFeatures features = extractor.extract();
                GestureEvent gesture{};
                const ClassifyStatus cls = classifier.classify(segment, features, gesture);
                if (cls == ClassifyStatus::Accepted &&
                    gesture.label != GestureLabel::Unknown) {
                    gesture.event_id = next_event_id++;
                    std::cout << "event " << label_name(gesture.label) << ' '
                              << gesture.start_timestamp_ms << ' '
                              << gesture.end_timestamp_ms << ' '
                              << gesture.timestamp_ms << ' '
                              << gesture.confidence << '\n'
                              << std::flush;
                }
            }
            extractor.reset();
        } else if (seg_st == SegmentationStatus::SegmentRejected) {
            extractor.reset();
        }

        prev_state = cur_state;
    }
    return 0;
}
