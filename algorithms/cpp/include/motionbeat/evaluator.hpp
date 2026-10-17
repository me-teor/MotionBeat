#pragma once

#include "motionbeat/annotation.hpp"
#include "motionbeat/types.hpp"

#include <array>
#include <cstdint>
#include <string>
#include <vector>

namespace motionbeat {

struct MatchConfig {
    std::uint64_t tolerance_ms = 500;
};

struct MatchedPair {
    std::size_t annotation_index = 0;
    std::size_t prediction_index = 0;
    std::int64_t start_error_ms = 0;
    std::int64_t end_error_ms = 0;
    std::int64_t latency_ms = 0;
};

struct DirectionMetrics {
    std::uint32_t true_positive = 0;
    std::uint32_t false_positive = 0;
    std::uint32_t false_negative = 0;
    double precision = 0.0;
    double recall = 0.0;
    double f1 = 0.0;
};

struct EvaluationReport {
    std::uint32_t total_annotations = 0;
    std::uint32_t total_predictions = 0;
    std::uint32_t matched = 0;
    std::uint32_t missed = 0;
    std::uint32_t false_triggers = 0;
    std::uint32_t unknown_predictions = 0;

    std::array<DirectionMetrics, 4> per_direction{};

    // Confusion matrix [true_label][pred_label].
    // Indices: 0=Up, 1=Down, 2=Left, 3=Right.
    // Unknown predictions are counted separately, not in this matrix.
    std::array<std::array<std::uint32_t, 4>, 4> confusion_matrix{};

    double false_trigger_rate_per_min = 0.0;
    double mean_start_error_ms = 0.0;
    double mean_end_error_ms = 0.0;
    double mean_latency_ms = 0.0;
    double max_abs_start_error_ms = 0.0;
    double max_abs_end_error_ms = 0.0;

    std::vector<MatchedPair> matches;
    std::vector<std::size_t> unmatched_annotations;
    std::vector<std::size_t> unmatched_predictions;
};

// A predicted gesture for evaluation. Populated from GestureEvent.
struct PredictedGesture {
    GestureLabel label = GestureLabel::Unknown;
    std::uint64_t start_timestamp_ms = 0;
    std::uint64_t end_timestamp_ms = 0;
    std::uint64_t timestamp_ms = 0;
};

// Compute evaluation metrics by one-to-one matching predictions to
// annotations. Matching is by TIME (not label): a prediction matches an
// annotation if its peak timestamp falls within
//   [annotation.start - tolerance, annotation.end + tolerance]
// Greedy closest-first matching ensures each annotation and prediction is
// matched at most once. Wrong-direction matches appear as off-diagonal
// entries in the confusion matrix. Unknown predictions are counted
// separately and excluded from per-direction P/R/F1.
EvaluationReport evaluate(
    const std::vector<Annotation>& annotations,
    const std::vector<PredictedGesture>& predictions,
    MatchConfig config,
    std::uint64_t recording_duration_ms
) noexcept;

// Format a human-readable text report.
std::string format_report(const EvaluationReport& report) noexcept;

// Format metrics as a JSON string (minimal inline serializer).
std::string format_json(const EvaluationReport& report) noexcept;

// Convert GestureLabel to confusion-matrix index (0-3) or -1 for Unknown.
std::int32_t label_to_index(GestureLabel label) noexcept;

}  // namespace motionbeat
