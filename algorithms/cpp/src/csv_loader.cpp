#include "motionbeat/csv_loader.hpp"

#include <cmath>
#include <cstdint>
#include <fstream>
#include <limits>
#include <sstream>

namespace motionbeat {

namespace {

bool parse_uint32(const std::string& s, std::uint32_t& out) {
    if (s.empty()) return false;
    try {
        const unsigned long v = std::stoul(s);
        if (v > std::numeric_limits<std::uint32_t>::max()) return false;
        out = static_cast<std::uint32_t>(v);
        return true;
    } catch (...) {
        return false;
    }
}

bool parse_uint64(const std::string& s, std::uint64_t& out) {
    if (s.empty()) return false;
    try {
        const unsigned long long v = std::stoull(s);
        out = static_cast<std::uint64_t>(v);
        return true;
    } catch (...) {
        return false;
    }
}

bool parse_float(const std::string& s, float& out) {
    if (s.empty()) return false;
    try {
        const float v = std::stof(s);
        out = v;
        return true;
    } catch (...) {
        return false;
    }
}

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
    return line.find("device_id") != std::string::npos &&
           line.find("timestamp_ms") != std::string::npos;
}

constexpr std::size_t EXPECTED_COLUMNS = 9;

}  // namespace

CsvLoadResult load_imu_csv(const std::string& path) {
    CsvLoadResult result{};

    std::ifstream file(path);
    if (!file.is_open()) {
        result.status = CsvLoadStatus::FileNotFound;
        result.error_message = "Cannot open file: " + path;
        return result;
    }

    std::string line;
    std::uint64_t line_num = 0;
    bool has_header = false;
    std::uint32_t prev_sequence = 0;
    std::uint64_t prev_timestamp = 0;
    bool have_prev = false;

    while (std::getline(file, line)) {
        ++line_num;
        ++result.total_lines;

        if (is_comment_or_blank(line)) continue;

        if (line_num == 1 && is_header_line(line)) {
            has_header = true;
            const auto fields = split_csv_line(line);
            if (fields.size() != EXPECTED_COLUMNS) {
                result.status = CsvLoadStatus::InvalidHeader;
                result.error_message =
                    "Header has " + std::to_string(fields.size()) +
                    " columns, expected " + std::to_string(EXPECTED_COLUMNS);
                return result;
            }
            continue;
        }

        const auto fields = split_csv_line(line);
        if (fields.size() != EXPECTED_COLUMNS) {
            ++result.rejected_samples;
            result.errors.push_back({line_num,
                "Column count " + std::to_string(fields.size()) +
                " != " + std::to_string(EXPECTED_COLUMNS)});
            if (result.status == CsvLoadStatus::Ok) {
                result.status = CsvLoadStatus::MissingColumns;
            }
            continue;
        }

        bool line_ok = true;
        std::string error_msg;

        std::uint32_t device_id = 0;
        std::uint32_t sequence = 0;
        std::uint64_t timestamp = 0;
        float ax = 0, ay = 0, az = 0, gx = 0, gy = 0, gz = 0;

        for (std::size_t i = 0; i < fields.size(); ++i) {
            if (fields[i].empty()) {
                line_ok = false;
                error_msg = "Empty field at column " + std::to_string(i + 1);
                break;
            }
        }
        if (!line_ok) {
            ++result.rejected_samples;
            result.errors.push_back({line_num, error_msg});
            if (result.status == CsvLoadStatus::Ok)
                result.status = CsvLoadStatus::EmptyField;
            continue;
        }

        if (!parse_uint32(fields[0], device_id)) {
            line_ok = false;
            error_msg = "Cannot parse device_id";
        } else if (!parse_uint32(fields[1], sequence)) {
            line_ok = false;
            error_msg = "Cannot parse sequence";
        } else if (!parse_uint64(fields[2], timestamp)) {
            line_ok = false;
            error_msg = "Cannot parse timestamp_ms";
        }
        if (!line_ok) {
            ++result.rejected_samples;
            result.errors.push_back({line_num, error_msg});
            if (result.status == CsvLoadStatus::Ok)
                result.status = CsvLoadStatus::ParseError;
            continue;
        }

        const std::size_t float_indices[] = {3, 4, 5, 6, 7, 8};
        float* float_ptrs[] = {&ax, &ay, &az, &gx, &gy, &gz};
        for (std::size_t k = 0; k < 6 && line_ok; ++k) {
            const std::size_t fi = float_indices[k];
            if (!parse_float(fields[fi], *float_ptrs[k])) {
                line_ok = false;
                error_msg =
                    "Cannot parse numeric field at column " +
                    std::to_string(fi + 1);
                break;
            }
            if (std::isnan(*float_ptrs[k])) {
                line_ok = false;
                error_msg =
                    "NaN at column " + std::to_string(fi + 1);
                break;
            }
            if (std::isinf(*float_ptrs[k])) {
                line_ok = false;
                error_msg =
                    "Infinity at column " + std::to_string(fi + 1);
                break;
            }
        }
        if (!line_ok) {
            ++result.rejected_samples;
            result.errors.push_back({line_num, error_msg});
            if (result.status == CsvLoadStatus::Ok) {
                if (error_msg.find("NaN") != std::string::npos)
                    result.status = CsvLoadStatus::NaNValue;
                else if (error_msg.find("Infinity") != std::string::npos)
                    result.status = CsvLoadStatus::InfValue;
                else
                    result.status = CsvLoadStatus::ParseError;
            }
            continue;
        }

        IMUSample sample{};
        sample.device_id = device_id;
        sample.sequence = sequence;
        sample.timestamp_ms = timestamp;
        sample.accel_g = {ax, ay, az};
        sample.gyro_dps = {gx, gy, gz};
        result.samples.push_back(sample);
        ++result.valid_samples;

        if (have_prev) {
            if (sequence == prev_sequence) {
                result.warnings.push_back({line_num,
                    "Duplicate sequence " + std::to_string(sequence)});
            }
            if (timestamp < prev_timestamp) {
                result.warnings.push_back({line_num,
                    "Timestamp regression: " +
                    std::to_string(timestamp) + " < " +
                    std::to_string(prev_timestamp)});
            }
        }
        prev_sequence = sequence;
        prev_timestamp = timestamp;
        have_prev = true;
    }

    (void)has_header;

    if (result.total_lines == 0 ||
        (has_header && result.valid_samples == 0 && result.errors.empty())) {
        result.status = CsvLoadStatus::EmptyFile;
        result.error_message = "File contains no data lines";
        return result;
    }

    if (result.status == CsvLoadStatus::Ok && result.valid_samples == 0) {
        result.status = CsvLoadStatus::EmptyFile;
        result.error_message = "No valid samples after parsing";
    }

    return result;
}

bool write_imu_csv(const std::string& path, const std::vector<IMUSample>& samples) {
    std::ofstream file(path);
    if (!file.is_open()) return false;

    file << "device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps\n";
    for (const auto& s : samples) {
        file << s.device_id << ','
             << s.sequence << ','
             << s.timestamp_ms << ','
             << s.accel_g[0] << ','
             << s.accel_g[1] << ','
             << s.accel_g[2] << ','
             << s.gyro_dps[0] << ','
             << s.gyro_dps[1] << ','
             << s.gyro_dps[2] << '\n';
    }
    return static_cast<bool>(file);
}

}  // namespace motionbeat
