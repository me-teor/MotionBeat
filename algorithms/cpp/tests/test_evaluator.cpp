#include "motionbeat/evaluator.hpp"

#include <cmath>
#include <cstdint>
#include <iostream>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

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

void expect_near(double a, double b, double eps, const char* explanation) {
    ++checks;
    if (std::abs(a - b) > eps) {
        ++failures;
        std::cerr << "FAIL: " << explanation << " (got " << a
                  << ", expected " << b << ")\n";
    }
}

Annotation mk_ann(GestureLabel label, std::uint64_t start, std::uint64_t end) {
    Annotation a{};
    a.recording_id = "test";
    a.label = label;
    a.start_timestamp_ms = start;
    a.end_timestamp_ms = end;
    return a;
}

PredictedGesture mk_pred(
    GestureLabel label, std::uint64_t start, std::uint64_t end,
    std::uint64_t peak
) {
    PredictedGesture p{};
    p.label = label;
    p.start_timestamp_ms = start;
    p.end_timestamp_ms = end;
    p.timestamp_ms = peak;
    return p;
}

MatchConfig default_config() {
    MatchConfig c{};
    c.tolerance_ms = 500;
    return c;
}

// 1. Perfect match: P=R=F1=1.0.
void test_perfect_match() {
    std::vector<Annotation> anns = {mk_ann(GestureLabel::Up, 1000, 1200)};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1000, 1200, 1100)
    };
    const auto r = evaluate(anns, preds, default_config(), 2000);
    expect(r.matched == 1, "perfect: matched 1");
    expect(r.missed == 0, "perfect: missed 0");
    expect(r.false_triggers == 0, "perfect: false_triggers 0");
    expect(r.per_direction[0].true_positive == 1, "perfect: Up TP 1");
    expect_near(r.per_direction[0].precision, 1.0, 1e-9, "perfect: P=1");
    expect_near(r.per_direction[0].recall, 1.0, 1e-9, "perfect: R=1");
    expect_near(r.per_direction[0].f1, 1.0, 1e-9, "perfect: F1=1");
}

// 2. No predictions: all missed.
void test_no_predictions() {
    std::vector<Annotation> anns = {mk_ann(GestureLabel::Up, 1000, 1200)};
    std::vector<PredictedGesture> preds = {};
    const auto r = evaluate(anns, preds, default_config(), 2000);
    expect(r.missed == 1, "nopred: missed 1");
    expect(r.matched == 0, "nopred: matched 0");
    expect(r.per_direction[0].false_negative == 1, "nopred: Up FN 1");
    expect_near(r.per_direction[0].recall, 0.0, 1e-9, "nopred: R=0");
}

// 3. No annotations: all false triggers.
void test_no_annotations() {
    std::vector<Annotation> anns = {};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1000, 1200, 1100)
    };
    const auto r = evaluate(anns, preds, default_config(), 2000);
    expect(r.false_triggers == 1, "noann: false_triggers 1");
    expect(r.matched == 0, "noann: matched 0");
    expect(r.per_direction[0].false_positive == 1, "noann: Up FP 1");
    expect_near(r.per_direction[0].precision, 0.0, 1e-9, "noann: P=0");
}

// 4. Wrong direction: confusion matrix off-diagonal.
void test_wrong_direction() {
    std::vector<Annotation> anns = {mk_ann(GestureLabel::Up, 1000, 1200)};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Down, 1000, 1200, 1100)
    };
    const auto r = evaluate(anns, preds, default_config(), 2000);
    expect(r.matched == 1, "wrongdir: matched 1 (time match)");
    expect(r.confusion_matrix[0][1] == 1, "wrongdir: confusion[Up][Down]=1");
    expect(r.per_direction[0].true_positive == 0, "wrongdir: Up TP 0");
    expect(r.per_direction[0].false_negative == 1, "wrongdir: Up FN 1");
    expect(r.per_direction[1].false_positive == 1, "wrongdir: Down FP 1");
    expect_near(r.per_direction[0].recall, 0.0, 1e-9, "wrongdir: Up R=0");
    expect_near(r.per_direction[1].precision, 0.0, 1e-9, "wrongdir: Down P=0");
}

// 5. Multiple correct directions.
void test_multi_direction() {
    std::vector<Annotation> anns = {
        mk_ann(GestureLabel::Up, 1000, 1200),
        mk_ann(GestureLabel::Down, 2000, 2200)
    };
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1000, 1200, 1100),
        mk_pred(GestureLabel::Down, 2000, 2200, 2100)
    };
    const auto r = evaluate(anns, preds, default_config(), 3000);
    expect(r.matched == 2, "multi: matched 2");
    expect(r.confusion_matrix[0][0] == 1, "multi: confusion[Up][Up]=1");
    expect(r.confusion_matrix[1][1] == 1, "multi: confusion[Down][Down]=1");
    expect_near(r.per_direction[0].f1, 1.0, 1e-9, "multi: Up F1=1");
    expect_near(r.per_direction[1].f1, 1.0, 1e-9, "multi: Down F1=1");
}

// 6. One-to-one: 1 annotation, 2 matching predictions.
void test_one_to_one() {
    std::vector<Annotation> anns = {mk_ann(GestureLabel::Up, 1000, 1200)};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1000, 1200, 1100),
        mk_pred(GestureLabel::Up, 1050, 1150, 1100)
    };
    const auto r = evaluate(anns, preds, default_config(), 2000);
    expect(r.matched == 1, "oto: matched 1");
    expect(r.false_triggers == 1, "oto: false_triggers 1");
}

// 7. Timing errors computed.
void test_timing_errors() {
    std::vector<Annotation> anns = {mk_ann(GestureLabel::Up, 1000, 1200)};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1010, 1220, 1100)
    };
    const auto r = evaluate(anns, preds, default_config(), 2000);
    expect(r.matched == 1, "timing: matched 1");
    expect_near(r.mean_start_error_ms, 10.0, 1e-9, "timing: start err 10");
    expect_near(r.mean_end_error_ms, 20.0, 1e-9, "timing: end err 20");
    expect_near(r.mean_latency_ms, -100.0, 1e-9, "timing: latency -100");
}

// 8. False trigger rate per minute.
void test_false_trigger_rate() {
    std::vector<Annotation> anns = {};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1000, 1200, 1100)
    };
    const auto r = evaluate(anns, preds, default_config(), 60000);
    expect_near(r.false_trigger_rate_per_min, 1.0, 1e-9,
                "ftrate: 1/min for 1 FT in 60s");
}

// 9. Unknown predictions counted separately.
void test_unknown_predictions() {
    std::vector<Annotation> anns = {mk_ann(GestureLabel::Up, 1000, 1200)};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Unknown, 1000, 1200, 1100)
    };
    const auto r = evaluate(anns, preds, default_config(), 2000);
    expect(r.unknown_predictions == 1, "unknown: count 1");
    expect(r.matched == 0, "unknown: not matched");
    expect(r.missed == 1, "unknown: annotation still missed");
}

// 10. Out-of-tolerance prediction does not match.
void test_out_of_tolerance() {
    std::vector<Annotation> anns = {mk_ann(GestureLabel::Up, 1000, 1200)};
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 5000, 5200, 5100)
    };
    const auto r = evaluate(anns, preds, default_config(), 6000);
    expect(r.matched == 0, "oot: no match");
    expect(r.missed == 1, "oot: annotation missed");
    expect(r.false_triggers == 1, "oot: prediction is false trigger");
}

// 11. Maximum cardinality matching (regression for greedy bug).
// Greedy would match A2-P1 (distance 1) first, blocking A1 entirely.
// Kuhn's algorithm finds the maximum: A1-P1 and A2-P2 (2 matches).
void test_maximum_cardinality_matching() {
    std::vector<Annotation> anns = {
        mk_ann(GestureLabel::Up, 1000, 1000),
        mk_ann(GestureLabel::Down, 1002, 1002)
    };
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1000, 1000, 1003),
        mk_pred(GestureLabel::Down, 1002, 1002, 1005)
    };
    MatchConfig mc{};
    mc.tolerance_ms = 4;
    const auto r = evaluate(anns, preds, mc, 2000);
    expect(r.matched == 2, "maxcard: 2 matches (not 1)");
    expect(r.missed == 0, "maxcard: 0 missed");
    expect(r.false_triggers == 0, "maxcard: 0 false triggers");
    expect(r.confusion_matrix[0][0] == 1, "maxcard: Up-Up correct");
    expect(r.confusion_matrix[1][1] == 1, "maxcard: Down-Down correct");
}

// 12. Three-way matching: greedy could fail, Kuhn's must find all 3.
void test_three_way_matching() {
    std::vector<Annotation> anns = {
        mk_ann(GestureLabel::Up, 1000, 1000),
        mk_ann(GestureLabel::Down, 1004, 1004),
        mk_ann(GestureLabel::Left, 1008, 1008)
    };
    std::vector<PredictedGesture> preds = {
        mk_pred(GestureLabel::Up, 1000, 1000, 1003),
        mk_pred(GestureLabel::Down, 1004, 1004, 1005),
        mk_pred(GestureLabel::Left, 1008, 1008, 1009)
    };
    MatchConfig mc{};
    mc.tolerance_ms = 5;
    const auto r = evaluate(anns, preds, mc, 2000);
    expect(r.matched == 3, "threeway: 3 matches");
    expect(r.missed == 0, "threeway: 0 missed");
    expect(r.false_triggers == 0, "threeway: 0 false triggers");
}

void test_annotation_timestamp_contract() {
    const auto path = std::filesystem::temp_directory_path() / "a1_annotation_contract.csv";
    const std::string header =
        "recording_id,gesture_label,start_timestamp_ms,end_timestamp_ms\n";
    for (const std::string& invalid : {
            "test,Up,100.5,600\n", "test,Up,100x,600\n",
            "test,Up,100,-1\n", "test,Up,,600\n",
            "test,Up,100,18446744073709551616\n"}) {
        {
            std::ofstream f(path, std::ios::binary);
            f << header << invalid;
        }
        const auto r = load_annotations(path.string());
        expect(r.status != AnnotationLoadStatus::Ok,
               "annotation: invalid timestamp is rejected, not prefix-parsed");
    }
    {
        std::ofstream f(path, std::ios::binary);
        f << header << "test,Up,100,600\n";
    }
    const auto valid = load_annotations(path.string());
    expect(valid.status == AnnotationLoadStatus::Ok && valid.annotations.size() == 1,
           "annotation: exact four-column integer export loads");
    std::filesystem::remove(path);
}

}  // namespace

int main() {
    test_annotation_timestamp_contract();
    test_perfect_match();
    test_no_predictions();
    test_no_annotations();
    test_wrong_direction();
    test_multi_direction();
    test_one_to_one();
    test_timing_errors();
    test_false_trigger_rate();
    test_unknown_predictions();
    test_out_of_tolerance();
    test_maximum_cardinality_matching();
    test_three_way_matching();

    std::cout << checks - failures << "/" << checks
              << " evaluator checks passed\n";
    return failures == 0 ? 0 : 1;
}
