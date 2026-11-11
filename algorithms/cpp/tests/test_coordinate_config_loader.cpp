#include "motionbeat/coordinate_config_loader.hpp"
#include "motionbeat/gesture_classifier.hpp"
#include "motionbeat/motion_features.hpp"
#include "motionbeat/segmentation.hpp"

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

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

std::string write_temp_json(const std::string& content) {
    auto path = std::filesystem::temp_directory_path() /
        ("cc_test_" + std::to_string(checks) + ".json");
    std::ofstream f(path);
    f << content;
    f.close();
    return path.string();
}

MotionSegment make_segment(std::uint64_t start, std::uint64_t end) {
    MotionSegment s{};
    s.device_id = 1;
    s.start_timestamp_ms = start;
    s.end_timestamp_ms = end;
    s.peak_timestamp_ms = (start + end) / 2U;
    s.sample_count = 10;
    s.peak_gyro_norm_dps = 100.0f;
    s.peak_dynamic_accel_g = 1.0f;
    s.termination = SegmentTermination::Normal;
    return s;
}

MotionFeatures make_vertical_dominant(
    std::uint64_t start, std::uint64_t end, bool positive_first
) {
    MotionFeatures f{};
    f.start_timestamp_ms = start;
    f.end_timestamp_ms = end;
    f.sample_count = 10;
    f.duration_ms = static_cast<float>(end - start);
    for (auto& a : f.accel_g) {
        a.min_value = 0.0f;
        a.max_value = 0.0f;
        a.mean_value = 0.0f;
        a.min_timestamp_ms = start;
        a.max_timestamp_ms = start;
        a.peak_to_peak = 0.0f;
    }
    AxisFeature& v = f.accel_g[1];
    if (positive_first) {
        v.max_value = 2.0f;
        v.min_value = -0.5f;
        v.max_timestamp_ms = start + 20U;
        v.min_timestamp_ms = start + 80U;
    } else {
        v.min_value = -2.0f;
        v.max_value = 0.5f;
        v.min_timestamp_ms = start + 20U;
        v.max_timestamp_ms = start + 80U;
    }
    v.peak_to_peak = v.max_value - v.min_value;
    v.early_mean = positive_first ? 1.0f : -1.0f;
    v.late_mean = positive_first ? -0.5f : 0.5f;
    return f;
}

MotionFeatures make_horizontal_dominant(
    std::uint64_t start, std::uint64_t end, bool positive_first
) {
    MotionFeatures f{};
    f.start_timestamp_ms = start;
    f.end_timestamp_ms = end;
    f.sample_count = 10;
    f.duration_ms = static_cast<float>(end - start);
    for (auto& a : f.accel_g) {
        a.min_value = 0.0f;
        a.max_value = 0.0f;
        a.mean_value = 0.0f;
        a.min_timestamp_ms = start;
        a.max_timestamp_ms = start;
        a.peak_to_peak = 0.0f;
    }
    AxisFeature& h = f.accel_g[0];
    if (positive_first) {
        h.max_value = 2.0f;
        h.min_value = -0.5f;
        h.max_timestamp_ms = start + 20U;
        h.min_timestamp_ms = start + 80U;
    } else {
        h.min_value = -2.0f;
        h.max_value = 0.5f;
        h.min_timestamp_ms = start + 20U;
        h.max_timestamp_ms = start + 80U;
    }
    h.peak_to_peak = h.max_value - h.min_value;
    h.early_mean = positive_first ? 1.0f : -1.0f;
    h.late_mean = positive_first ? -0.5f : 0.5f;
    return f;
}

ClassifierConfig make_explicit_config(
    std::uint32_t h_axis, std::uint32_t v_axis,
    float h_sign, float v_sign
) {
    ClassifierConfig c{};
    c.coords.horizontal_axis = h_axis;
    c.coords.vertical_axis = v_axis;
    c.coords.horizontal_sign = h_sign;
    c.coords.vertical_sign = v_sign;
    return c;
}

void test_valid_config() {
    std::string path = write_temp_json(
        "{\"horizontal_axis\": 0, \"vertical_axis\": 1, "
        "\"horizontal_sign\": 1.0, \"vertical_sign\": -1.0, "
        "\"wearing_pose\": \"wrist_left\", "
        "\"calibration_source\": \"real_hw\"}");
    auto r = load_coordinate_config_json(path);
    expect(r.ok, "valid config: ok");
    expect(r.config.horizontal_axis == 0u, "valid config: h_axis");
    expect(r.config.vertical_axis == 1u, "valid config: v_axis");
    expect(r.config.horizontal_sign == 1.0f, "valid config: h_sign");
    expect(r.config.vertical_sign == -1.0f, "valid config: v_sign");
    expect(r.calibration_source == "real_hw", "valid config: cal_source");
    expect(!r.config_sha256.empty(), "valid config: sha256 non-empty");
    expect(r.config_sha256.size() == 64, "valid config: sha256 length");
    std::filesystem::remove(path);
}

void test_invalid_axis() {
    std::string path = write_temp_json(
        "{\"horizontal_axis\": 5, \"vertical_axis\": 1, "
        "\"horizontal_sign\": 1.0, \"vertical_sign\": 1.0}");
    auto r = load_coordinate_config_json(path);
    expect(!r.ok, "invalid axis: not ok");
    expect(!r.error_message.empty(), "invalid axis: has error");
    std::filesystem::remove(path);
}

void test_same_axis() {
    std::string path = write_temp_json(
        "{\"horizontal_axis\": 1, \"vertical_axis\": 1, "
        "\"horizontal_sign\": 1.0, \"vertical_sign\": 1.0}");
    auto r = load_coordinate_config_json(path);
    expect(!r.ok, "same axis: not ok");
    expect(!r.error_message.empty(), "same axis: has error");
    std::filesystem::remove(path);
}

void test_invalid_sign() {
    std::string path = write_temp_json(
        "{\"horizontal_axis\": 0, \"vertical_axis\": 1, "
        "\"horizontal_sign\": 0.5, \"vertical_sign\": 1.0}");
    auto r = load_coordinate_config_json(path);
    expect(!r.ok, "invalid sign: not ok");
    std::filesystem::remove(path);
}

void test_json_error() {
    std::string path = write_temp_json(
        "{not valid json}");
    auto r = load_coordinate_config_json(path);
    expect(!r.ok, "json error: not ok");
    expect(!r.error_message.empty(), "json error: has error");
    std::filesystem::remove(path);
}

void test_file_not_found() {
    auto r = load_coordinate_config_json("nonexistent_config_file.json");
    expect(!r.ok, "file not found: not ok");
    expect(!r.error_message.empty(), "file not found: has error");
}

void test_default_behavior() {
    CoordinateConfig dc{};
    std::string err;
    bool valid = validate_coordinate_config(dc, err);
    expect(valid, "default config: valid");
    expect(err.empty(), "default config: no error");
}

void test_direction_reversal_vertical() {
    auto seg = make_segment(1000, 2000);
    auto feats = make_vertical_dominant(1000, 2000, true);

    ClassifierConfig plus_cfg = make_explicit_config(0, 1, 1.0f, 1.0f);
    GestureClassifier plus_clf(plus_cfg);
    GestureEvent ev_plus{};
    auto st_plus = plus_clf.classify(seg, feats, ev_plus);
    expect(st_plus == ClassifyStatus::Accepted, "reversal v+: accepted");
    expect(ev_plus.label == GestureLabel::Up, "reversal v+: Up");

    ClassifierConfig minus_cfg = make_explicit_config(0, 1, 1.0f, -1.0f);
    GestureClassifier minus_clf(minus_cfg);
    GestureEvent ev_minus{};
    auto st_minus = minus_clf.classify(seg, feats, ev_minus);
    expect(st_minus == ClassifyStatus::Accepted, "reversal v-: accepted");
    expect(ev_minus.label == GestureLabel::Down, "reversal v-: Down");
}

void test_direction_reversal_horizontal() {
    auto seg = make_segment(1000, 2000);
    auto feats = make_horizontal_dominant(1000, 2000, true);

    ClassifierConfig plus_cfg = make_explicit_config(0, 1, 1.0f, 1.0f);
    GestureClassifier plus_clf(plus_cfg);
    GestureEvent ev_plus{};
    auto st_plus = plus_clf.classify(seg, feats, ev_plus);
    expect(st_plus == ClassifyStatus::Accepted, "reversal h+: accepted");
    expect(ev_plus.label == GestureLabel::Right, "reversal h+: Right");

    ClassifierConfig minus_cfg = make_explicit_config(0, 1, -1.0f, 1.0f);
    GestureClassifier minus_clf(minus_cfg);
    GestureEvent ev_minus{};
    auto st_minus = minus_clf.classify(seg, feats, ev_minus);
    expect(st_minus == ClassifyStatus::Accepted, "reversal h-: accepted");
    expect(ev_minus.label == GestureLabel::Left, "reversal h-: Left");
}

void test_sha256_known_vectors() {
    // Fixed SHA-256 digests independently checked with Python hashlib.
    struct Vector { std::size_t count; const char* digest; };
    const Vector vectors[] = {
        {0, "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"},
        {55, "9f4390f8d30c2dd92ec9f095b65e2b9ae9b0a925a5258e241c9f1e910f734318"},
        {56, "b35439a4ac6f0948b6d6f9e3c6af0f5f590ce20f1bde7090ef7970686ec6738a"},
        {63, "7d3e74a05d7db15bce4ad9ec0658ea98e3f06eeecf16b4c6fff2da457ddc2f34"},
        {64, "ffe054fe7ae0cb6dc65c3af9b61d5209f439851db43d0ba5997337df154668eb"},
        {65, "635361c48bb9eab14198e76ea8ab7f1a41685d6ad62aa9146d301d4f17eb0ae0"},
        {1000, "41edece42d63e8d9bf515a9ba6932e1c20cbc9f5a5d134645adb5db1b9737ea3"},
        {1000000, "cdc76e5c9914fb9281a1c7e284d73e67f1809a48a497200e046d39ccc7112cd0"},
    };
    const auto path = std::filesystem::temp_directory_path() / "a1_sha256_vectors.bin";
    for (const auto& v : vectors) {
        const std::string bytes(v.count, 'a');
        expect(sha256_string(bytes) == v.digest, "sha256: known string vector");
        {
            std::ofstream file(path, std::ios::binary);
            file.write(bytes.data(), static_cast<std::streamsize>(bytes.size()));
        }
        expect(sha256_file(path.string()) == v.digest, "sha256: known raw file vector");
    }
    expect(sha256_string("abc") ==
           "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
           "sha256: abc standard vector");
    std::filesystem::remove(path);
}

void test_sha256_consistency() {
    std::string content = "{\"horizontal_axis\": 0, \"vertical_axis\": 1, "
                          "\"horizontal_sign\": 1.0, \"vertical_sign\": 1.0}";
    std::string path1 = write_temp_json(content);
    std::string path2 = write_temp_json(content);

    auto r1 = load_coordinate_config_json(path1);
    auto r2 = load_coordinate_config_json(path2);
    expect(r1.config_sha256 == r2.config_sha256,
           "sha256: same content same hash");

    std::string path3 = write_temp_json(
        "{\"horizontal_axis\": 0, \"vertical_axis\": 1, "
        "\"horizontal_sign\": -1.0, \"vertical_sign\": 1.0}");
    auto r3 = load_coordinate_config_json(path3);
    expect(r1.config_sha256 != r3.config_sha256,
           "sha256: different content different hash");

    std::filesystem::remove(path1);
    std::filesystem::remove(path2);
    std::filesystem::remove(path3);
}

void test_config_applied_to_classifier() {
    std::string path = write_temp_json(
        "{\"horizontal_axis\": 0, \"vertical_axis\": 1, "
        "\"horizontal_sign\": -1.0, \"vertical_sign\": -1.0}");
    auto r = load_coordinate_config_json(path);
    expect(r.ok, "applied: config ok");

    ClassifierConfig cfg{};
    cfg.coords = r.config;
    GestureClassifier clf(cfg);

    auto seg = make_segment(1000, 2000);
    auto feats = make_vertical_dominant(1000, 2000, true);
    GestureEvent ev{};
    auto st = clf.classify(seg, feats, ev);
    expect(st == ClassifyStatus::Accepted, "applied: accepted");
    expect(ev.label == GestureLabel::Down,
           "applied: -1 vertical sign -> Down");

    std::filesystem::remove(path);
}

void test_partial_config_defaults() {
    std::string path = write_temp_json(
        "{\"horizontal_axis\": 2, \"vertical_axis\": 0}");
    auto r = load_coordinate_config_json(path);
    expect(r.ok, "partial: ok");
    expect(r.config.horizontal_axis == 2u, "partial: h_axis=2");
    expect(r.config.vertical_axis == 0u, "partial: v_axis=0");
    expect(r.config.horizontal_sign == 1.0f, "partial: default h_sign=+1");
    expect(r.config.vertical_sign == 1.0f, "partial: default v_sign=+1");
    std::filesystem::remove(path);
}

}  // namespace

int main() {
    test_valid_config();
    test_invalid_axis();
    test_same_axis();
    test_invalid_sign();
    test_json_error();
    test_file_not_found();
    test_default_behavior();
    test_direction_reversal_vertical();
    test_direction_reversal_horizontal();
    test_sha256_known_vectors();
    test_sha256_consistency();
    test_config_applied_to_classifier();
    test_partial_config_defaults();

    std::cerr << "\n" << checks << " checks, " << failures << " failures\n";
    return failures == 0 ? 0 : 1;
}
