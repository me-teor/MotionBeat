#include "motionbeat/annotation.hpp"

#include <fstream>
#include <sstream>

namespace motionbeat {

std::string label_to_string(GestureLabel label) noexcept {
    switch (label) {
        case GestureLabel::Up:    return "Up";
        case GestureLabel::Down:  return "Down";
        case GestureLabel::Left:  return "Left";
        case GestureLabel::Right: return "Right";
        default:                  return "Unknown";
    }
}

bool label_from_string(const std::string& s, GestureLabel& out) noexcept {
    if (s == "Up")    { out = GestureLabel::Up;    return true; }
    if (s == "Down")  { out = GestureLabel::Down;  return true; }
    if (s == "Left")  { out = GestureLabel::Left;  return true; }
    if (s == "Right") { out = GestureLabel::Right; return true; }
    return false;
}

namespace {

std::vector<std::string> split_csv_line(const std::string& line) {
    std::vector<std::string> fields;
    std::string current;
    for (char c : line) {
        if (c == ',') {
            fields.push_back(current);
            current.clear();
        } else if (c != '\r') {
            current += c;
        }
    }
    fields.push_back(current);
    return fields;
}

bool is_comment_or_blank(const std::string& line) {
    for (char c : line) {
        if (c == ' ' || c == '\t' || c == '\r' || c == '\n') continue;
        if (c == '#') return true;
        return false;
    }
    return true;
}

bool is_header_line(const std::string& line) {
    return line.find("gesture_label") != std::string::npos &&
           line.find("start_timestamp_ms") != std::string::npos;
}

bool parse_uint64(const std::string& s, std::uint64_t& out) {
    if (s.empty() || s.find_first_not_of("0123456789") != std::string::npos) return false;
    try {
        out = static_cast<std::uint64_t>(std::stoull(s));
        return true;
    } catch (...) {
        return false;
    }
}

}  // namespace

AnnotationLoadResult load_annotations(const std::string& path) {
    AnnotationLoadResult result{};

    std::ifstream file(path);
    if (!file.is_open()) {
        result.status = AnnotationLoadStatus::FileNotFound;
        result.error_message = "Cannot open file: " + path;
        return result;
    }

    std::string line;
    std::uint64_t line_num = 0;
    bool has_header = false;

    while (std::getline(file, line)) {
        ++line_num;
        ++result.total_lines;

        if (is_comment_or_blank(line)) continue;

        if (line_num == 1 && is_header_line(line)) {
            has_header = true;
            continue;
        }

        const auto fields = split_csv_line(line);
        if (fields.size() != 4) {
            result.errors.push_back({line_num,
                "Column count " + std::to_string(fields.size()) +
                " != 4"});
            if (result.status == AnnotationLoadStatus::Ok)
                result.status = AnnotationLoadStatus::ParseError;
            continue;
        }

        Annotation ann{};
        ann.recording_id = fields[0];

        GestureLabel label = GestureLabel::Unknown;
        if (!label_from_string(fields[1], label)) {
            result.errors.push_back({line_num,
                "Invalid gesture_label: " + fields[1]});
            if (result.status == AnnotationLoadStatus::Ok)
                result.status = AnnotationLoadStatus::InvalidLabel;
            continue;
        }
        ann.label = label;

        std::uint64_t start_ts = 0, end_ts = 0;
        if (!parse_uint64(fields[2], start_ts) ||
            !parse_uint64(fields[3], end_ts)) {
            result.errors.push_back({line_num,
                "Cannot parse timestamps"});
            if (result.status == AnnotationLoadStatus::Ok)
                result.status = AnnotationLoadStatus::ParseError;
            continue;
        }
        ann.start_timestamp_ms = start_ts;
        ann.end_timestamp_ms = end_ts;

        if (start_ts >= end_ts) {
            result.errors.push_back({line_num,
                "start_timestamp_ms (" + std::to_string(start_ts) +
                ") >= end_timestamp_ms (" + std::to_string(end_ts) + ")"});
            if (result.status == AnnotationLoadStatus::Ok)
                result.status = AnnotationLoadStatus::InvalidTimeRange;
            continue;
        }

        result.annotations.push_back(ann);
    }

    (void)has_header;

    if (result.total_lines == 0) {
        result.status = AnnotationLoadStatus::EmptyFile;
        result.error_message = "File contains no data lines";
    }

    return result;
}

}  // namespace motionbeat
