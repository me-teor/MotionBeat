#include "motionbeat/gesture_classifier.hpp"
#include "motionbeat/motion_features.hpp"
#include "motionbeat/segmentation.hpp"

#include <array>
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

bool approx(float a, float b, float eps = 1e-5f) {
    return std::fabs(a - b) <= eps;
}

// ---- synthetic data helpers ----

FilteredIMUSample make_filtered3(
    std::uint32_t sequence,
    std::uint64_t timestamp_ms,
    std::array<float, 3> accel_g,
    std::array<float, 3> gyro_dps,
    std::uint32_t device_id = 1
) {
    FilteredIMUSample s{};
    s.raw.device_id = device_id;
    s.raw.sequence = sequence;
    s.raw.timestamp_ms = timestamp_ms;
    s.raw.accel_g = accel_g;
    s.raw.gyro_dps = gyro_dps;
    s.accel_g = accel_g;
    s.gyro_dps = gyro_dps;
    return s;
}

MotionSegment make_segment(
    std::uint64_t start,
    std::uint64_t end,
    std::uint32_t device_id = 1,
    SegmentTermination termination = SegmentTermination::Normal
) {
    MotionSegment s{};
    s.device_id = device_id;
    s.start_timestamp_ms = start;
    s.end_timestamp_ms = end;
    s.peak_timestamp_ms = (start + end) / 2U;
    s.sample_count = 10;
    s.peak_gyro_norm_dps = 100.0f;
    s.peak_dynamic_accel_g = 1.0f;
    s.termination = termination;
    return s;
}

// Build features with a single dominant axis. positive_first means the
// positive peak is reached at or before the negative peak (sensor-positive
// direction). Other axes are zero.
MotionFeatures make_directional_features(
    std::uint64_t start,
    std::uint64_t end,
    std::uint32_t count,
    std::uint32_t axis,
    bool positive_first,
    float peak
) {
    MotionFeatures f{};
    f.start_timestamp_ms = start;
    f.end_timestamp_ms = end;
    f.sample_count = count;
    f.duration_ms = static_cast<float>(end - start);
    for (auto& a : f.accel_g) {
        a.min_value = 0.0f;
        a.max_value = 0.0f;
        a.mean_value = 0.0f;
        a.min_timestamp_ms = start;
        a.max_timestamp_ms = start;
        a.peak_to_peak = 0.0f;
    }
    AxisFeature& af = f.accel_g[axis];
    if (positive_first) {
        af.max_value = peak;
        af.min_value = -peak * 0.5f;
        af.max_timestamp_ms = start + 20U;
        af.min_timestamp_ms = start + 80U;
    } else {
        af.min_value = -peak;
        af.max_value = peak * 0.5f;
        af.min_timestamp_ms = start + 20U;
        af.max_timestamp_ms = start + 80U;
    }
    af.peak_to_peak = af.max_value - af.min_value;
    af.mean_value = 0.0f;
    // Direction of travel: positive_first means the axis drifts upward.
    af.early_mean = positive_first ? peak * 0.25f : -peak * 0.25f;
    af.late_mean = positive_first ? -peak * 0.50f : peak * 0.50f;
    return f;
}

MotionFeatures make_ambiguous_features(
    std::uint64_t start, std::uint64_t end, std::uint32_t count, float peak
) {
    MotionFeatures f = make_directional_features(start, end, count, 0, true, peak);
    // Equal energy on vertical axis.
    AxisFeature& v = f.accel_g[1];
    v.max_value = peak;
    v.min_value = -peak * 0.5f;
    v.max_timestamp_ms = start + 20U;
    v.min_timestamp_ms = start + 80U;
    v.peak_to_peak = v.max_value - v.min_value;
    v.early_mean = peak * 0.25f;
    v.late_mean = -peak * 0.50f;
    return f;
}

ClassifierConfig make_config() {
    ClassifierConfig c{};
    c.coords.horizontal_sign = 1.0f;
    c.coords.vertical_sign = 1.0f;
    return c;
}

// =====================================================================
// MotionFeatureExtractor tests
// =====================================================================

void test_feature_extractor_basic() {
    GravityModel g{};  // axis=2 (Z), sign=+1, mag=1
    MotionFeatureExtractor ext(g);

    ext.begin(1000);
    expect(ext.active(), "feat: active after begin");
    expect(ext.accumulate(make_filtered3(1, 1000, {0, 0, 1}, {0, 0, 0})),
           "feat: sample 1 accepted");
    expect(ext.accumulate(make_filtered3(2, 1020, {2, 0, 1}, {0, 0, 0})),
           "feat: sample 2 accepted");
    expect(ext.accumulate(make_filtered3(3, 1040, {1, 0, 1}, {0, 0, 0})),
           "feat: sample 3 accepted");
    ext.finish(1040);

    const MotionFeatures f = ext.extract();
    expect(f.sample_count == 3U, "feat: count");
    expect(f.start_timestamp_ms == 1000U, "feat: start ts");
    expect(f.end_timestamp_ms == 1040U, "feat: end ts");
    expect(approx(f.duration_ms, 40.0f), "feat: duration");
    expect(approx(f.accel_g[0].min_value, 0.0f), "feat: accel x min");
    expect(approx(f.accel_g[0].max_value, 2.0f), "feat: accel x max");
    expect(approx(f.accel_g[0].mean_value, 1.0f), "feat: accel x mean");
    expect(f.accel_g[0].max_timestamp_ms == 1020U, "feat: accel x max ts");
    expect(f.accel_g[0].min_timestamp_ms == 1000U, "feat: accel x min ts");
    expect(approx(f.accel_g[0].peak_to_peak, 2.0f), "feat: accel x pp");
    // gravity removed on Z: inputs 1,1,1 minus 1 -> 0,0,0
    expect(approx(f.accel_g[2].max_value, 0.0f), "feat: gravity removed on Z");
    expect(approx(f.accel_g[2].min_value, 0.0f), "feat: gravity removed on Z min");
}

void test_feature_extractor_nan_rejected() {
    MotionFeatureExtractor ext;
    ext.begin(1000);
    ext.accumulate(make_filtered3(1, 1000, {0, 0, 1}, {0, 0, 0}));
    auto nan_sample = make_filtered3(2, 1020, {2, 0, 1}, {0, 0, 0});
    nan_sample.accel_g[0] = std::numeric_limits<float>::quiet_NaN();
    expect(!ext.accumulate(nan_sample), "feat: NaN sample rejected");
    expect(ext.sample_count() == 1U, "feat: NaN not counted");
}

void test_feature_extractor_reset() {
    MotionFeatureExtractor ext;
    ext.begin(1000);
    ext.accumulate(make_filtered3(1, 1000, {0, 0, 1}, {0, 0, 0}));
    ext.finish(1000);
    ext.reset();
    expect(!ext.active(), "feat: inactive after reset");
    expect(ext.sample_count() == 0U, "feat: count cleared after reset");
    expect(ext.extract().sample_count == 0U, "feat: extract empty after reset");
}

// =====================================================================
// GestureClassifier direction tests
// =====================================================================

void test_four_directions() {
    GestureClassifier clf(make_config());
    GestureEvent out{};

    // UP: vertical axis (1), positive peak first.
    expect(clf.classify(
        make_segment(1000, 1200),
        make_directional_features(1000, 1200, 10, 1, true, 1.0f),
        out) == ClassifyStatus::Accepted, "dir: up accepted");
    expect(out.label == GestureLabel::Up, "dir: up label");

    // DOWN: vertical axis, negative peak first.
    expect(clf.classify(
        make_segment(2000, 2200),
        make_directional_features(2000, 2200, 10, 1, false, 1.0f),
        out) == ClassifyStatus::Accepted, "dir: down accepted");
    expect(out.label == GestureLabel::Down, "dir: down label");

    // RIGHT: horizontal axis (0), positive peak first.
    expect(clf.classify(
        make_segment(3000, 3200),
        make_directional_features(3000, 3200, 10, 0, true, 1.0f),
        out) == ClassifyStatus::Accepted, "dir: right accepted");
    expect(out.label == GestureLabel::Right, "dir: right label");

    // LEFT: horizontal axis, negative peak first.
    expect(clf.classify(
        make_segment(4000, 4200),
        make_directional_features(4000, 4200, 10, 0, false, 1.0f),
        out) == ClassifyStatus::Accepted, "dir: left accepted");
    expect(out.label == GestureLabel::Left, "dir: left label");
}

void test_static_unknown() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    MotionFeatures f{};
    f.sample_count = 5;
    f.duration_ms = 100.0f;
    expect(clf.classify(make_segment(1000, 1100), f, out) ==
           ClassifyStatus::RejectedUnknown, "static: rejected unknown");
    expect(out.label == GestureLabel::Unknown, "static: label unknown");
}

void test_weak_motion_unknown() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    // peak 0.2 -> pp 0.3 < min_dominant 0.5
    expect(clf.classify(
        make_segment(1000, 1200),
        make_directional_features(1000, 1200, 10, 1, true, 0.2f),
        out) == ClassifyStatus::RejectedUnknown, "weak: rejected unknown");
    expect(out.label == GestureLabel::Unknown, "weak: label unknown");
}

void test_ambiguous_unknown() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    expect(clf.classify(
        make_segment(1000, 1200),
        make_ambiguous_features(1000, 1200, 10, 1.0f),
        out) == ClassifyStatus::RejectedUnknown, "ambig: rejected unknown");
    expect(out.label == GestureLabel::Unknown, "ambig: label unknown");
}

void test_opposite_not_confused() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    clf.classify(make_segment(1000, 1200),
                 make_directional_features(1000, 1200, 10, 1, true, 1.0f), out);
    const GestureLabel up_label = out.label;
    clf.classify(make_segment(2000, 2200),
                 make_directional_features(2000, 2200, 10, 1, false, 1.0f), out);
    const GestureLabel down_label = out.label;
    expect(up_label == GestureLabel::Up, "opp: up is up");
    expect(down_label == GestureLabel::Down, "opp: down is down");
    expect(up_label != down_label, "opp: opposite directions differ");
}

void test_consecutive_different_directions() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    expect(clf.classify(
        make_segment(1000, 1200),
        make_directional_features(1000, 1200, 10, 0, true, 1.0f), out) ==
        ClassifyStatus::Accepted, "seq: first accepted");
    const std::uint64_t id1 = out.event_id;
    expect(clf.classify(
        make_segment(2000, 2200),
        make_directional_features(2000, 2200, 10, 1, true, 1.0f), out) ==
        ClassifyStatus::Accepted, "seq: second accepted");
    expect(out.event_id == id1 + 1U, "seq: event ids increment");
}

void test_no_duplicate_event() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    const MotionSegment seg = make_segment(1000, 1200);
    const MotionFeatures feat = make_directional_features(1000, 1200, 10, 1, true, 1.0f);
    expect(clf.classify(seg, feat, out) == ClassifyStatus::Accepted,
           "dup: first classify accepted");
    expect(clf.classify(seg, feat, out) == ClassifyStatus::RejectedDuplicate,
           "dup: second classify rejected as duplicate");
}

void test_nan_features_rejected() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    MotionFeatures feat = make_directional_features(1000, 1200, 10, 1, true, 1.0f);
    feat.accel_g[1].max_value = std::numeric_limits<float>::quiet_NaN();
    expect(clf.classify(make_segment(1000, 1200), feat, out) ==
           ClassifyStatus::RejectedInvalidFeature, "nan: non-finite rejected");
}

void test_empty_features_rejected() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    MotionFeatures feat{};  // sample_count == 0
    expect(clf.classify(make_segment(1000, 1200), feat, out) ==
           ClassifyStatus::RejectedInvalidFeature, "empty: zero samples rejected");
}

void test_abnormal_segment_rejected() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    const MotionFeatures feat = make_directional_features(1000, 1200, 10, 1, true, 1.0f);
    expect(clf.classify(
        make_segment(1000, 1200, 1, SegmentTermination::DataInterrupted),
        feat, out) == ClassifyStatus::RejectedAbnormal, "abn: data interrupted rejected");
    expect(clf.classify(
        make_segment(2000, 2200, 1, SegmentTermination::MaxDurationExceeded),
        feat, out) == ClassifyStatus::RejectedAbnormal, "abn: max duration rejected");
}

void test_device_isolation() {
    GestureClassifier clf_a(make_config());
    GestureClassifier clf_b(make_config());
    GestureEvent out{};
    clf_a.classify(make_segment(1000, 1200, 1),
                  make_directional_features(1000, 1200, 10, 1, true, 1.0f), out);
    const std::uint64_t id_a = out.event_id;
    clf_b.classify(make_segment(1000, 1200, 2),
                  make_directional_features(1000, 1200, 10, 1, true, 1.0f), out);
    const std::uint64_t id_b = out.event_id;
    expect(id_a == id_b, "iso: independent instances start same id");
    expect(clf_a.last_event_id() == 1U, "iso: clf_a advanced independently");
    expect(clf_b.last_event_id() == 1U, "iso: clf_b advanced independently");
    clf_a.classify(make_segment(2000, 2200, 1),
                  make_directional_features(2000, 2200, 10, 1, true, 1.0f), out);
    expect(clf_a.last_event_id() == 2U, "iso: clf_a second event");
    expect(clf_b.last_event_id() == 1U, "iso: clf_b unaffected by clf_a");
}

void test_coordinate_transform_consistency() {
    ClassifierConfig cfg = make_config();
    cfg.coords.horizontal_sign = -1.0f;  // flip horizontal
    GestureClassifier clf(cfg);
    GestureEvent out{};
    // Sensor-positive horizontal now maps to Left instead of Right.
    expect(clf.classify(
        make_segment(1000, 1200),
        make_directional_features(1000, 1200, 10, 0, true, 1.0f), out) ==
        ClassifyStatus::Accepted, "xform: accepted");
    expect(out.label == GestureLabel::Left, "xform: flipped sign -> left");
}

void test_invalid_configuration() {
    ClassifierConfig bad = make_config();
    bad.coords.horizontal_axis = 5;
    GestureClassifier clf(bad);
    GestureEvent out{};
    expect(clf.classify(make_segment(1000, 1200),
                        make_directional_features(1000, 1200, 10, 1, true, 1.0f),
                        out) == ClassifyStatus::InvalidConfiguration,
           "cfg: bad axis rejected");

    ClassifierConfig bad2 = make_config();
    bad2.coords.horizontal_axis = 1;  // same as vertical
    bad2.coords.vertical_axis = 1;
    GestureClassifier clf2(bad2);
    expect(clf2.classify(make_segment(1000, 1200),
                         make_directional_features(1000, 1200, 10, 1, true, 1.0f),
                         out) == ClassifyStatus::InvalidConfiguration,
           "cfg: collinear axes rejected");

    ClassifierConfig bad3 = make_config();
    bad3.ambiguity_ratio = 1.5f;
    GestureClassifier clf3(bad3);
    expect(clf3.classify(make_segment(1000, 1200),
                         make_directional_features(1000, 1200, 10, 1, true, 1.0f),
                         out) == ClassifyStatus::InvalidConfiguration,
           "cfg: ambiguity ratio out of range rejected");
}

void test_reset_clears_dedup() {
    GestureClassifier clf(make_config());
    GestureEvent out{};
    const MotionSegment seg = make_segment(1000, 1200);
    const MotionFeatures feat = make_directional_features(1000, 1200, 10, 1, true, 1.0f);
    clf.classify(seg, feat, out);
    expect(clf.classify(seg, feat, out) == ClassifyStatus::RejectedDuplicate,
           "reset: duplicate before reset");
    clf.reset();
    expect(clf.classify(seg, feat, out) == ClassifyStatus::Accepted,
           "reset: accepted again after reset");
}

// =====================================================================
// Pipeline integration: segmenter + extractor + classifier
// =====================================================================

void test_pipeline_up_gesture() {
    SegmentationConfig seg_cfg{};
    seg_cfg.start_threshold_dps = 80.0f;
    seg_cfg.end_threshold_dps = 40.0f;
    seg_cfg.min_active_duration_ms = 120;
    seg_cfg.end_quiet_duration_ms = 100;
    seg_cfg.max_active_duration_ms = 2000;
    seg_cfg.max_sample_gap_ms = 80;
    MotionSegmenter segmenter(seg_cfg);

    MotionFeatureExtractor extractor(GravityModel{});
    GestureClassifier classifier(make_config());

    SegmentationState prev_state = SegmentationState::Idle;
    MotionSegment seg{};
    GestureEvent event{};
    bool got_event = false;

    auto feed = [&](std::uint32_t seq, std::uint64_t ts,
                    std::array<float, 3> accel,
                    std::array<float, 3> gyro) {
        const FilteredIMUSample s = make_filtered3(seq, ts, accel, gyro);
        const SegmentationStatus status = segmenter.process(s, seg);
        const SegmentationState cur = segmenter.state();

        if (cur == SegmentationState::Active &&
            prev_state != SegmentationState::Active) {
            extractor.begin(ts);
            extractor.accumulate(s);
        } else if (cur == SegmentationState::Active &&
                   prev_state == SegmentationState::Active) {
            extractor.accumulate(s);
        } else if (cur == SegmentationState::Ending &&
                   prev_state == SegmentationState::Active) {
            extractor.accumulate(s);
        }

        if (status == SegmentationStatus::SegmentEmitted &&
            seg.termination == SegmentTermination::Normal) {
            extractor.finish(seg.end_timestamp_ms);
            const MotionFeatures feat = extractor.extract();
            if (classifier.classify(seg, feat, event) ==
                ClassifyStatus::Accepted) {
                got_event = true;
            }
            extractor.reset();
        } else if (status == SegmentationStatus::SegmentEmitted) {
            extractor.reset();
        }
        prev_state = cur;
    };

    // Static init.
    feed(1, 1000, {0, 0, 1}, {0, 0, 0});
    // Up gesture: vertical accel positive then negative, gyro_y large.
    feed(2, 1020, {0, 2.0f, 1}, {0, 100, 0});
    feed(3, 1040, {0, 1.5f, 1}, {0, 120, 0});
    feed(4, 1060, {0, 0.5f, 1}, {0, 110, 0});
    feed(5, 1080, {0, -0.5f, 1}, {0, 100, 0});
    feed(6, 1100, {0, -1.0f, 1}, {0, 90, 0});
    feed(7, 1120, {0, -0.5f, 1}, {0, 95, 0});
    feed(8, 1140, {0, 0.0f, 1}, {0, 100, 0});
    // Drop below end threshold -> Ending.
    feed(9, 1160, {0, 0.0f, 1}, {0, 30, 0});
    // Quiet window: 1160 + 100 = 1260.
    feed(10, 1180, {0, 0, 1}, {0, 0, 0});
    feed(11, 1200, {0, 0, 1}, {0, 0, 0});
    feed(12, 1220, {0, 0, 1}, {0, 0, 0});
    feed(13, 1260, {0, 0, 1}, {0, 0, 0});

    expect(got_event, "pipe: produced a gesture event");
    expect(event.label == GestureLabel::Up, "pipe: up gesture classified");
    expect(event.start_timestamp_ms == 1020U, "pipe: event start");
    expect(event.confidence > 0.0f, "pipe: positive confidence");
}

}  // namespace

int main() {
    test_feature_extractor_basic();
    test_feature_extractor_nan_rejected();
    test_feature_extractor_reset();
    test_four_directions();
    test_static_unknown();
    test_weak_motion_unknown();
    test_ambiguous_unknown();
    test_opposite_not_confused();
    test_consecutive_different_directions();
    test_no_duplicate_event();
    test_nan_features_rejected();
    test_empty_features_rejected();
    test_abnormal_segment_rejected();
    test_device_isolation();
    test_coordinate_transform_consistency();
    test_invalid_configuration();
    test_reset_clears_dedup();
    test_pipeline_up_gesture();

    std::cout << checks - failures << "/" << checks
              << " C4 checks passed\n";
    return failures == 0 ? 0 : 1;
}
