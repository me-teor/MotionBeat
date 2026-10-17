#include "motionbeat/evaluator.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <sstream>

namespace motionbeat {

std::int32_t label_to_index(GestureLabel label) noexcept {
    switch (label) {
        case GestureLabel::Up:    return 0;
        case GestureLabel::Down:  return 1;
        case GestureLabel::Left:  return 2;
        case GestureLabel::Right: return 3;
        default:                  return -1;
    }
}

namespace {

struct Edge {
    std::size_t pred;
    std::int64_t dist;
};

double safe_div(double num, double den) noexcept {
    return den > 0.0 ? num / den : 0.0;
}

double compute_f1(double precision, double recall) noexcept {
    const double sum = precision + recall;
    return sum > 0.0 ? 2.0 * precision * recall / sum : 0.0;
}

// Kuhn's algorithm for maximum bipartite matching. Edges in adj[a] must be
// sorted by dist ascending so closer predictions are preferred. Returns true
// if an augmenting path was found for annotation a.
bool try_kuhn(
    std::size_t a,
    const std::vector<std::vector<Edge>>& adj,
    std::vector<int>& match_ann,
    std::vector<int>& match_pred,
    std::vector<bool>& used
) noexcept {
    if (used[a]) return false;
    used[a] = true;
    for (const auto& e : adj[a]) {
        const int p = static_cast<int>(e.pred);
        if (match_pred[p] == -1 ||
            try_kuhn(static_cast<std::size_t>(match_pred[p]), adj,
                     match_ann, match_pred, used)) {
            match_ann[a] = p;
            match_pred[p] = static_cast<int>(a);
            return true;
        }
    }
    return false;
}

}  // namespace

EvaluationReport evaluate(
    const std::vector<Annotation>& annotations,
    const std::vector<PredictedGesture>& predictions,
    MatchConfig config,
    std::uint64_t recording_duration_ms
) noexcept {
    EvaluationReport r{};
    r.total_annotations = static_cast<std::uint32_t>(annotations.size());
    r.total_predictions = static_cast<std::uint32_t>(predictions.size());

    const std::size_t n_ann = annotations.size();
    const std::size_t n_pred = predictions.size();

    std::vector<bool> ann_matched(n_ann, false);
    std::vector<bool> pred_matched(n_pred, false);

    // Count unknown predictions (excluded from matching).
    for (std::size_t j = 0; j < n_pred; ++j) {
        if (label_to_index(predictions[j].label) < 0) {
            ++r.unknown_predictions;
        }
    }

    // Build adjacency list: for each annotation, candidate predictions
    // sorted by temporal distance (ascending). Unknown predictions excluded.
    std::vector<std::vector<Edge>> adj(n_ann);
    for (std::size_t a = 0; a < n_ann; ++a) {
        const std::int64_t ann_start = static_cast<std::int64_t>(
            annotations[a].start_timestamp_ms);
        const std::int64_t ann_end = static_cast<std::int64_t>(
            annotations[a].end_timestamp_ms);
        const std::int64_t tol = static_cast<std::int64_t>(config.tolerance_ms);
        const std::int64_t ann_mid = (ann_start + ann_end) / 2;

        for (std::size_t p = 0; p < n_pred; ++p) {
            if (label_to_index(predictions[p].label) < 0) continue;

            const std::int64_t pt = static_cast<std::int64_t>(
                predictions[p].timestamp_ms);

            if (pt < ann_start - tol) continue;
            if (pt > ann_end + tol) continue;

            std::int64_t dist = pt - ann_mid;
            if (dist < 0) dist = -dist;
            adj[a].push_back({p, dist});
        }
        std::sort(adj[a].begin(), adj[a].end(),
            [](const Edge& e1, const Edge& e2) {
                return e1.dist < e2.dist;
            });
    }

    // Maximum bipartite matching via Kuhn's algorithm (augmenting paths).
    // Guarantees maximum cardinality, unlike the previous greedy approach
    // which could produce fewer matches than optimal when a closer wrong
    // pair blocked two correct pairs.
    std::vector<int> match_pred(n_pred, -1);
    std::vector<int> match_ann_int(n_ann, -1);

    for (std::size_t a = 0; a < n_ann; ++a) {
        std::vector<bool> used(n_ann, false);
        try_kuhn(a, adj, match_ann_int, match_pred, used);
    }

    // Extract matched pairs and build confusion matrix.
    for (std::size_t a = 0; a < n_ann; ++a) {
        if (match_ann_int[a] < 0) continue;
        const std::size_t p = static_cast<std::size_t>(match_ann_int[a]);
        ann_matched[a] = true;
        pred_matched[p] = true;

        const auto& ann = annotations[a];
        const auto& pred = predictions[p];

        MatchedPair mp{};
        mp.annotation_index = a;
        mp.prediction_index = p;
        mp.start_error_ms = static_cast<std::int64_t>(
            pred.start_timestamp_ms) -
            static_cast<std::int64_t>(ann.start_timestamp_ms);
        mp.end_error_ms = static_cast<std::int64_t>(
            pred.end_timestamp_ms) -
            static_cast<std::int64_t>(ann.end_timestamp_ms);
        mp.latency_ms = static_cast<std::int64_t>(pred.timestamp_ms) -
            static_cast<std::int64_t>(ann.end_timestamp_ms);
        r.matches.push_back(mp);
        ++r.matched;

        const std::int32_t ti = label_to_index(ann.label);
        const std::int32_t pi = label_to_index(pred.label);
        if (ti >= 0 && pi >= 0) {
            r.confusion_matrix[static_cast<std::size_t>(ti)]
                              [static_cast<std::size_t>(pi)]++;
        }
    }

    // Unmatched annotations = false negatives (missed).
    for (std::size_t a = 0; a < n_ann; ++a) {
        if (!ann_matched[a]) {
            r.unmatched_annotations.push_back(a);
        }
    }
    r.missed = static_cast<std::uint32_t>(r.unmatched_annotations.size());

    // Unmatched predictions = false positives (false triggers).
    for (std::size_t p = 0; p < n_pred; ++p) {
        if (!pred_matched[p] && label_to_index(predictions[p].label) >= 0) {
            r.unmatched_predictions.push_back(p);
        }
    }
    r.false_triggers =
        static_cast<std::uint32_t>(r.unmatched_predictions.size());

    // Per-direction metrics.
    // TP[d] = confusion[d][d]
    // FP[d] = sum(confusion[other][d] for other != d) + false triggers with label d
    // FN[d] = sum(confusion[d][other] for other != d) + missed annotations with label d
    for (std::size_t d = 0; d < 4; ++d) {
        std::uint32_t tp = r.confusion_matrix[d][d];

        std::uint32_t fp = 0;
        for (std::size_t other = 0; other < 4; ++other) {
            if (other != d) fp += r.confusion_matrix[other][d];
        }
        for (std::size_t p : r.unmatched_predictions) {
            if (label_to_index(predictions[p].label) ==
                static_cast<std::int32_t>(d)) {
                ++fp;
            }
        }

        std::uint32_t fn = 0;
        for (std::size_t other = 0; other < 4; ++other) {
            if (other != d) fn += r.confusion_matrix[d][other];
        }
        for (std::size_t a : r.unmatched_annotations) {
            if (label_to_index(annotations[a].label) ==
                static_cast<std::int32_t>(d)) {
                ++fn;
            }
        }

        r.per_direction[d].true_positive = tp;
        r.per_direction[d].false_positive = fp;
        r.per_direction[d].false_negative = fn;
        r.per_direction[d].precision =
            safe_div(tp, static_cast<double>(tp + fp));
        r.per_direction[d].recall =
            safe_div(tp, static_cast<double>(tp + fn));
        r.per_direction[d].f1 = compute_f1(
            r.per_direction[d].precision, r.per_direction[d].recall);
    }

    // False trigger rate per minute.
    if (recording_duration_ms > 0) {
        const double minutes =
            static_cast<double>(recording_duration_ms) / 60000.0;
        r.false_trigger_rate_per_min =
            minutes > 0.0 ? r.false_triggers / minutes : 0.0;
    }

    // Timing error statistics over matched pairs.
    if (!r.matches.empty()) {
        double sum_start = 0.0, sum_end = 0.0, sum_lat = 0.0;
        double max_start = 0.0, max_end = 0.0;
        for (const auto& m : r.matches) {
            sum_start += static_cast<double>(m.start_error_ms);
            sum_end += static_cast<double>(m.end_error_ms);
            sum_lat += static_cast<double>(m.latency_ms);
            const double abs_s = std::abs(static_cast<double>(m.start_error_ms));
            const double abs_e = std::abs(static_cast<double>(m.end_error_ms));
            if (abs_s > max_start) max_start = abs_s;
            if (abs_e > max_end) max_end = abs_e;
        }
        const double n = static_cast<double>(r.matches.size());
        r.mean_start_error_ms = sum_start / n;
        r.mean_end_error_ms = sum_end / n;
        r.mean_latency_ms = sum_lat / n;
        r.max_abs_start_error_ms = max_start;
        r.max_abs_end_error_ms = max_end;
    }

    return r;
}

std::string format_report(const EvaluationReport& r) noexcept {
    std::ostringstream ss;

    ss << "=== MotionBeat Evaluation Report ===\n\n";
    ss << "Annotations:    " << r.total_annotations << '\n';
    ss << "Predictions:     " << r.total_predictions << '\n';
    ss << "  Unknown:       " << r.unknown_predictions << '\n';
    ss << "Matched:         " << r.matched << '\n';
    ss << "Missed (FN):     " << r.missed << '\n';
    ss << "False triggers:  " << r.false_triggers << '\n';
    ss << "False trigger rate: " << r.false_trigger_rate_per_min
       << " /min\n\n";

    ss << "--- Confusion Matrix ---\n";
    ss << "          Up  Down Left Right\n";
    const char* labels[] = {"Up  ", "Down", "Left", "Right"};
    for (std::size_t i = 0; i < 4; ++i) {
        ss << labels[i] << "   ";
        for (std::size_t j = 0; j < 4; ++j) {
            ss << r.confusion_matrix[i][j] << "   ";
        }
        ss << '\n';
    }
    ss << '\n';

    ss << "--- Per-Direction Metrics ---\n";
    const char* dnames[] = {"Up", "Down", "Left", "Right"};
    for (std::size_t d = 0; d < 4; ++d) {
        const auto& m = r.per_direction[d];
        ss << dnames[d]
           << ": TP=" << m.true_positive
           << " FP=" << m.false_positive
           << " FN=" << m.false_negative
           << " P=" << m.precision
           << " R=" << m.recall
           << " F1=" << m.f1 << '\n';
    }
    ss << '\n';

    if (r.matched > 0) {
        ss << "--- Timing Errors ---\n";
        ss << "Mean start error: " << r.mean_start_error_ms << " ms\n";
        ss << "Mean end error:   " << r.mean_end_error_ms << " ms\n";
        ss << "Mean latency:     " << r.mean_latency_ms << " ms\n";
        ss << "Max |start error|: " << r.max_abs_start_error_ms << " ms\n";
        ss << "Max |end error|:   " << r.max_abs_end_error_ms << " ms\n";
    }

    return ss.str();
}

std::string format_json(const EvaluationReport& r) noexcept {
    std::ostringstream ss;
    ss << std::fixed;

    ss << "{\n";
    ss << "  \"total_annotations\": " << r.total_annotations << ",\n";
    ss << "  \"total_predictions\": " << r.total_predictions << ",\n";
    ss << "  \"unknown_predictions\": " << r.unknown_predictions << ",\n";
    ss << "  \"matched\": " << r.matched << ",\n";
    ss << "  \"missed\": " << r.missed << ",\n";
    ss << "  \"false_triggers\": " << r.false_triggers << ",\n";
    ss << "  \"false_trigger_rate_per_min\": " << r.false_trigger_rate_per_min << ",\n";

    ss << "  \"confusion_matrix\": [\n";
    for (std::size_t i = 0; i < 4; ++i) {
        ss << "    [";
        for (std::size_t j = 0; j < 4; ++j) {
            ss << r.confusion_matrix[i][j];
            if (j < 3) ss << ", ";
        }
        ss << "]";
        if (i < 3) ss << ",";
        ss << "\n";
    }
    ss << "  ],\n";

    ss << "  \"per_direction\": {\n";
    const char* dnames[] = {"Up", "Down", "Left", "Right"};
    for (std::size_t d = 0; d < 4; ++d) {
        const auto& m = r.per_direction[d];
        ss << "    \"" << dnames[d] << "\": {";
        ss << "\"tp\": " << m.true_positive
           << ", \"fp\": " << m.false_positive
           << ", \"fn\": " << m.false_negative
           << ", \"precision\": " << m.precision
           << ", \"recall\": " << m.recall
           << ", \"f1\": " << m.f1 << "}";
        if (d < 3) ss << ",";
        ss << "\n";
    }
    ss << "  },\n";

    ss << "  \"timing_errors\": {\n";
    ss << "    \"mean_start_error_ms\": " << r.mean_start_error_ms << ",\n";
    ss << "    \"mean_end_error_ms\": " << r.mean_end_error_ms << ",\n";
    ss << "    \"mean_latency_ms\": " << r.mean_latency_ms << ",\n";
    ss << "    \"max_abs_start_error_ms\": " << r.max_abs_start_error_ms << ",\n";
    ss << "    \"max_abs_end_error_ms\": " << r.max_abs_end_error_ms << "\n";
    ss << "  }\n";
    ss << "}\n";

    return ss.str();
}

}  // namespace motionbeat
