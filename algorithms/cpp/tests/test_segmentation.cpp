#include "motionbeat/segmentation.hpp"

#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>

namespace {

using namespace motionbeat;

int checks = 0;
int failures = 0;

void expect(bool value, const char* explanation) {
    ++checks;
    if (!value) {
        ++failures;
        std::cerr << "FAIL: " << explanation << '\n';
    }
}

SegmentationConfig make_config() {
    SegmentationConfig config{};
    config.start_threshold_dps = 80.0f;
    config.end_threshold_dps = 40.0f;
    config.min_active_duration_ms = 120;
    config.end_quiet_duration_ms = 100;
    config.max_active_duration_ms = 2000;
    config.max_sample_gap_ms = 80;
    config.gravity_g = 1.0f;
    return config;
}

// Build a filtered sample whose gyro norm and accel norm are exactly the
// requested values (placed on the X axis). accel_norm_g defaults to 1.0g so
// dynamic acceleration is zero when the device is static.
FilteredIMUSample make_filtered(
    std::uint32_t sequence,
    std::uint64_t timestamp_ms,
    float gyro_norm_dps,
    float accel_norm_g = 1.0f,
    std::uint32_t device_id = 1
) {
    FilteredIMUSample sample{};
    sample.raw.device_id = device_id;
    sample.raw.sequence = sequence;
    sample.raw.timestamp_ms = timestamp_ms;
    sample.raw.gyro_dps = {gyro_norm_dps, 0.0f, 0.0f};
    sample.raw.accel_g = {accel_norm_g, 0.0f, 0.0f};
    sample.gyro_dps = sample.raw.gyro_dps;
    sample.accel_g = sample.raw.accel_g;
    return sample;
}

// Feed enough static samples to satisfy the quiet confirmation window without
// producing a segment. Used to advance time deterministically.
void feed_static(
    MotionSegmenter& segmenter,
    std::uint32_t& seq,
    std::uint64_t& ts,
    std::uint64_t step_ms,
    std::uint32_t count
) {
    MotionSegment out{};
    for (std::uint32_t i = 0; i < count; ++i) {
        ++seq;
        ts += step_ms;
        segmenter.process(make_filtered(seq, ts, 0.0f), out);
    }
}

// 1. Static data never produces a segment.
void test_static_produces_nothing() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    expect(
        segmenter.process(make_filtered(1, 1000, 0.0f), out) ==
        SegmentationStatus::Idle,
        "static: first sample initializes idle"
    );
    for (std::uint32_t seq = 2; seq <= 20; ++seq) {
        const std::uint64_t ts = 1000 + 20ULL * (seq - 1);
        expect(
            segmenter.process(make_filtered(seq, ts, 0.0f), out) ==
            SegmentationStatus::Idle,
            "static: stays idle"
        );
    }
    expect(
        segmenter.state() == SegmentationState::Idle,
        "static: final state idle"
    );
    expect(out.sample_count == 0U, "static: no segment output");
}

// 2. Crossing the start threshold begins tracking.
void test_movement_begins_tracking() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    expect(
        segmenter.process(make_filtered(2, 1020, 100.0f), out) ==
        SegmentationStatus::Tracking,
        "begin: crossing start threshold enters active"
    );
    expect(
        segmenter.state() == SegmentationState::Active,
        "begin: state is active"
    );
}

// 3. Sustained movement with multiple peaks does not re-emit segments.
void test_sustained_movement_no_duplicate() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    segmenter.process(make_filtered(2, 1020, 100.0f), out);
    expect(
        segmenter.process(make_filtered(3, 1040, 130.0f), out) ==
        SegmentationStatus::Tracking,
        "sustained: higher peak stays active"
    );
    expect(
        segmenter.process(make_filtered(4, 1060, 90.0f), out) ==
        SegmentationStatus::Tracking,
        "sustained: dip above end threshold stays active"
    );
    expect(
        segmenter.process(make_filtered(5, 1080, 120.0f), out) ==
        SegmentationStatus::Tracking,
        "sustained: second peak stays active"
    );
    expect(
        segmenter.state() == SegmentationState::Active,
        "sustained: still active, no segment emitted"
    );
    expect(out.sample_count == 0U, "sustained: no segment output yet");
}

// 4. Movement followed by quiet emits one normal segment.
void test_movement_then_quiet_emits_one() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);

    // Movement from 1020 to 1120 (6 samples), then drop at 1140.
    segmenter.process(make_filtered(2, 1020, 100.0f), out);
    segmenter.process(make_filtered(3, 1040, 110.0f), out);
    segmenter.process(make_filtered(4, 1060, 120.0f), out);
    segmenter.process(make_filtered(5, 1080, 110.0f), out);
    segmenter.process(make_filtered(6, 1100, 100.0f), out);
    segmenter.process(make_filtered(7, 1120, 90.0f), out);

    expect(
        segmenter.process(make_filtered(8, 1140, 30.0f), out) ==
        SegmentationStatus::AwaitingQuiet,
        "emit: drop below end threshold enters ending"
    );
    // Quiet window: 1140 + 100 = 1240.
    expect(
        segmenter.process(make_filtered(9, 1160, 0.0f), out) ==
        SegmentationStatus::AwaitingQuiet,
        "emit: quiet sample 1"
    );
    expect(
        segmenter.process(make_filtered(10, 1180, 0.0f), out) ==
        SegmentationStatus::AwaitingQuiet,
        "emit: quiet sample 2"
    );
    expect(
        segmenter.process(make_filtered(11, 1240, 0.0f), out) ==
        SegmentationStatus::SegmentEmitted,
        "emit: quiet window satisfied emits segment"
    );

    expect(out.termination == SegmentTermination::Normal,
           "emit: termination is normal");
    expect(out.start_timestamp_ms == 1020U, "emit: start timestamp");
    expect(out.end_timestamp_ms == 1140U, "emit: end timestamp");
    expect(out.peak_timestamp_ms == 1060U, "emit: peak timestamp");
    expect(out.peak_gyro_norm_dps == 120.0f, "emit: peak gyro norm");
    expect(out.sample_count == 7U, "emit: sample count covers active samples");
    expect(
        segmenter.state() == SegmentationState::Idle,
        "emit: returns to idle after emit"
    );
}

// 5. A short noise burst does not produce a valid segment.
void test_short_noise_rejected() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    segmenter.process(make_filtered(2, 1020, 100.0f), out);
    // Single active sample then immediate drop: duration 20ms < 120ms.
    expect(
        segmenter.process(make_filtered(3, 1040, 30.0f), out) ==
        SegmentationStatus::AwaitingQuiet,
        "noise: drop enters ending"
    );
    // Quiet window 1040 + 100 = 1140.
    segmenter.process(make_filtered(4, 1060, 0.0f), out);
    segmenter.process(make_filtered(5, 1080, 0.0f), out);
    segmenter.process(make_filtered(6, 1100, 0.0f), out);
    expect(
        segmenter.process(make_filtered(7, 1140, 0.0f), out) ==
        SegmentationStatus::SegmentRejected,
        "noise: too-short burst is rejected"
    );
    expect(
        segmenter.state() == SegmentationState::Idle,
        "noise: returns to idle after rejection"
    );
}

// 6. Two consecutive movements emit two independent segments.
void test_two_movements_two_segments() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);

    // First movement: 1020..1140, quiet to 1240.
    for (std::uint64_t ts = 1020; ts <= 1140; ts += 20) {
        const std::uint32_t seq = static_cast<std::uint32_t>(
            2 + (ts - 1020) / 20
        );
        segmenter.process(make_filtered(seq, ts, 100.0f), out);
    }
    segmenter.process(make_filtered(8, 1160, 30.0f), out);
    for (std::uint64_t ts = 1180; ts <= 1260; ts += 20) {
        const std::uint32_t seq = static_cast<std::uint32_t>(
            9 + (ts - 1180) / 20
        );
        segmenter.process(make_filtered(seq, ts, 0.0f), out);
    }
    expect(out.termination == SegmentTermination::Normal,
           "two: first segment normal");
    const std::uint64_t first_start = out.start_timestamp_ms;
    expect(first_start == 1020U, "two: first start");

    // Second movement: 1300..1420, quiet to 1520.
    segmenter.process(make_filtered(14, 1300, 100.0f), out);
    expect(
        segmenter.state() == SegmentationState::Active,
        "two: second movement starts active"
    );
    for (std::uint64_t ts = 1320; ts <= 1420; ts += 20) {
        const std::uint32_t seq = static_cast<std::uint32_t>(
            15 + (ts - 1320) / 20
        );
        segmenter.process(make_filtered(seq, ts, 100.0f), out);
    }
    segmenter.process(make_filtered(28, 1440, 30.0f), out);
    for (std::uint64_t ts = 1460; ts <= 1540; ts += 20) {
        const std::uint32_t seq = static_cast<std::uint32_t>(
            29 + (ts - 1460) / 20
        );
        segmenter.process(make_filtered(seq, ts, 0.0f), out);
    }
    expect(out.termination == SegmentTermination::Normal,
           "two: second segment normal");
    expect(out.start_timestamp_ms == 1300U, "two: second start is independent");
    expect(out.start_timestamp_ms != first_start,
           "two: segments are distinct");
}

// 7. Variable sampling intervals keep timestamps correct.
void test_variable_intervals() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    expect(
        segmenter.process(make_filtered(2, 1030, 100.0f), out) ==
        SegmentationStatus::Tracking,
        "var: dt=30 starts active"
    );
    expect(
        segmenter.process(make_filtered(3, 1070, 120.0f), out) ==
        SegmentationStatus::Tracking,
        "var: dt=40 records peak"
    );
    segmenter.process(make_filtered(4, 1100, 110.0f), out);
    segmenter.process(make_filtered(5, 1150, 100.0f), out);
    segmenter.process(make_filtered(6, 1200, 90.0f), out);
    expect(
        segmenter.process(make_filtered(7, 1250, 30.0f), out) ==
        SegmentationStatus::AwaitingQuiet,
        "var: dt=50 enters ending"
    );
    segmenter.process(make_filtered(8, 1300, 0.0f), out);
    expect(
        segmenter.process(make_filtered(9, 1350, 0.0f), out) ==
        SegmentationStatus::SegmentEmitted,
        "var: quiet satisfied with variable dt"
    );

    expect(out.start_timestamp_ms == 1030U, "var: start uses first active ts");
    expect(out.end_timestamp_ms == 1250U, "var: end uses drop ts");
    expect(out.peak_timestamp_ms == 1070U, "var: peak ts tracked correctly");
    expect(out.peak_gyro_norm_dps == 120.0f, "var: peak value correct");
}

// 8. Duplicate, out-of-order and invalid samples are handled safely.
void test_invalid_samples_safe() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    segmenter.process(make_filtered(2, 1020, 100.0f), out);
    expect(
        segmenter.state() == SegmentationState::Active,
        "invalid: active before bad samples"
    );

    // NaN in filtered gyro.
    auto nan_sample = make_filtered(3, 1040, 110.0f);
    nan_sample.gyro_dps[0] = std::numeric_limits<float>::quiet_NaN();
    expect(
        segmenter.process(nan_sample, out) ==
        SegmentationStatus::InvalidSample,
        "invalid: NaN rejected"
    );
    expect(
        segmenter.state() == SegmentationState::Active,
        "invalid: NaN does not change state"
    );

    // Duplicate timestamp.
    expect(
        segmenter.process(make_filtered(3, 1020, 110.0f), out) ==
        SegmentationStatus::NonIncreasingTimestamp,
        "invalid: duplicate timestamp rejected"
    );
    // Out-of-order timestamp.
    expect(
        segmenter.process(make_filtered(3, 1010, 110.0f), out) ==
        SegmentationStatus::NonIncreasingTimestamp,
        "invalid: backward timestamp rejected"
    );
    expect(
        segmenter.state() == SegmentationState::Active,
        "invalid: state unchanged after rejections"
    );

    // A valid sample still advances normally afterwards.
    expect(
        segmenter.process(make_filtered(3, 1040, 110.0f), out) ==
        SegmentationStatus::Tracking,
        "invalid: valid sample resumes after rejections"
    );
}

// 9. A sampling gap during movement does not emit a normal segment.
void test_gap_does_not_emit_normal() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    segmenter.process(make_filtered(2, 1020, 100.0f), out);
    segmenter.process(make_filtered(3, 1040, 110.0f), out);
    expect(
        segmenter.state() == SegmentationState::Active,
        "gap: active before interruption"
    );

    // Gap of 200ms exceeds max_sample_gap_ms (80). New sample at 1240.
    expect(
        segmenter.process(make_filtered(4, 1240, 0.0f), out) ==
        SegmentationStatus::SegmentEmitted,
        "gap: interruption emits a segment"
    );
    expect(
        out.termination == SegmentTermination::DataInterrupted,
        "gap: emitted segment is data-interrupted, not normal"
    );
    expect(out.start_timestamp_ms == 1020U, "gap: segment start preserved");
    expect(out.end_timestamp_ms == 1040U,
           "gap: segment end is last valid timestamp");
    expect(
        segmenter.state() == SegmentationState::Idle,
        "gap: returns to idle after interruption"
    );

    // A subsequent gap while idle does not emit anything.
    expect(
        segmenter.process(make_filtered(5, 1400, 0.0f), out) ==
        SegmentationStatus::SampleGapExceeded,
        "gap: idle gap reports no segment"
    );
    expect(out.sample_count == 0U, "gap: idle gap leaves output empty");
}

// 10. Reaching max active duration terminates with MaxDurationExceeded.
void test_max_duration_termination() {
    SegmentationConfig config = make_config();
    config.max_active_duration_ms = 200;
    MotionSegmenter segmenter(config);
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    segmenter.process(make_filtered(2, 1020, 100.0f), out);

    SegmentationStatus status = SegmentationStatus::Tracking;
    for (std::uint64_t ts = 1040; ts <= 1220; ts += 20) {
        const std::uint32_t seq = static_cast<std::uint32_t>(
            3 + (ts - 1040) / 20
        );
        status = segmenter.process(make_filtered(seq, ts, 100.0f), out);
    }
    expect(status == SegmentationStatus::SegmentEmitted,
           "max: hitting cap emits segment");
    expect(
        out.termination == SegmentTermination::MaxDurationExceeded,
        "max: termination marked as max duration exceeded"
    );
    expect(out.start_timestamp_ms == 1020U, "max: start preserved");
    expect(out.end_timestamp_ms == 1220U, "max: end at cap timestamp");
    expect(
        segmenter.state() == SegmentationState::Idle,
        "max: returns to idle after cap"
    );
}

// 11. Dynamic acceleration peak is recorded with correct units.
void test_dynamic_acceleration_peak() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    // accel norm 2.0g -> dynamic = 2.0 - 1.0 = 1.0g.
    segmenter.process(make_filtered(2, 1020, 100.0f, 2.0f), out);
    segmenter.process(make_filtered(3, 1040, 100.0f, 1.5f), out);
    segmenter.process(make_filtered(4, 1060, 100.0f, 2.5f), out);
    segmenter.process(make_filtered(5, 1080, 100.0f, 1.0f), out);
    segmenter.process(make_filtered(6, 1100, 100.0f, 1.0f), out);
    segmenter.process(make_filtered(7, 1120, 100.0f, 1.0f), out);
    segmenter.process(make_filtered(8, 1140, 30.0f, 1.0f), out);
    segmenter.process(make_filtered(9, 1160, 0.0f), out);
    segmenter.process(make_filtered(10, 1180, 0.0f), out);
    segmenter.process(make_filtered(11, 1200, 0.0f), out);
    segmenter.process(make_filtered(12, 1240, 0.0f), out);
    expect(
        out.termination == SegmentTermination::Normal,
        "dyn: segment emitted normally"
    );
    expect(
        std::fabs(out.peak_dynamic_accel_g - 1.5f) < 1e-5f,
        "dyn: peak dynamic accel is max(|a|-g) in g"
    );
}

// 12. Invalid configuration is rejected and never crashes.
void test_invalid_configuration() {
    SegmentationConfig bad = make_config();
    bad.start_threshold_dps = 30.0f;  // not greater than end (40)
    MotionSegmenter segmenter(bad);
    MotionSegment out{};
    expect(
        segmenter.process(make_filtered(1, 1000, 100.0f), out) ==
        SegmentationStatus::InvalidConfiguration,
        "config: start<=end rejected"
    );

    SegmentationConfig bad2 = make_config();
    bad2.gravity_g = 0.0f;
    MotionSegmenter segmenter2(bad2);
    expect(
        segmenter2.process(make_filtered(1, 1000, 100.0f), out) ==
        SegmentationStatus::InvalidConfiguration,
        "config: non-positive gravity rejected"
    );
}

// 13. reset() clears in-progress tracking.
void test_reset_clears_tracking() {
    MotionSegmenter segmenter(make_config());
    MotionSegment out{};

    segmenter.process(make_filtered(1, 1000, 0.0f), out);
    segmenter.process(make_filtered(2, 1020, 100.0f), out);
    expect(
        segmenter.state() == SegmentationState::Active,
        "reset: active before reset"
    );
    segmenter.reset();
    expect(
        segmenter.state() == SegmentationState::Idle,
        "reset: state returns to idle"
    );
    // After reset the next sample re-initializes; no stale segment appears.
    expect(
        segmenter.process(make_filtered(1, 5000, 0.0f), out) ==
        SegmentationStatus::Idle,
        "reset: re-initializes from new sample"
    );
}

}  // namespace

int main() {
    test_static_produces_nothing();
    test_movement_begins_tracking();
    test_sustained_movement_no_duplicate();
    test_movement_then_quiet_emits_one();
    test_short_noise_rejected();
    test_two_movements_two_segments();
    test_variable_intervals();
    test_invalid_samples_safe();
    test_gap_does_not_emit_normal();
    test_max_duration_termination();
    test_dynamic_acceleration_peak();
    test_invalid_configuration();
    test_reset_clears_tracking();

    std::cout << checks - failures << "/" << checks
              << " C3 checks passed\n";
    return failures == 0 ? 0 : 1;
}
