#pragma once

#include "motionbeat/types.hpp"

#include <cstdint>
#include <string>
#include <vector>

namespace motionbeat {

struct CsvIssue;

struct Annotation {
    std::string recording_id;
    GestureLabel label = GestureLabel::Unknown;
    std::uint64_t start_timestamp_ms = 0;
    std::uint64_t end_timestamp_ms = 0;
};

enum class AnnotationLoadStatus {
    Ok,
    FileNotFound,
    EmptyFile,
    ParseError,
    InvalidLabel,
    InvalidTimeRange
};

struct AnnotationIssue {
    std::uint64_t line_number = 0;
    std::string message;
};

struct AnnotationLoadResult {
    AnnotationLoadStatus status = AnnotationLoadStatus::Ok;
    std::vector<Annotation> annotations;
    std::vector<AnnotationIssue> errors;
    std::uint64_t total_lines = 0;
    std::string error_message;
};

// Load an annotation CSV file. Expected header (optional):
//   recording_id,gesture_label,start_timestamp_ms,end_timestamp_ms
// gesture_label must be one of Up/Down/Left/Right (case-sensitive).
// start_timestamp_ms must be < end_timestamp_ms.
AnnotationLoadResult load_annotations(const std::string& path);

// Label string conversion helpers.
std::string label_to_string(GestureLabel label) noexcept;
bool label_from_string(const std::string& s, GestureLabel& out) noexcept;

}  // namespace motionbeat
