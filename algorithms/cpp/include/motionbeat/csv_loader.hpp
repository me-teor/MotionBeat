#pragma once

#include "motionbeat/types.hpp"

#include <cstdint>
#include <string>
#include <vector>

namespace motionbeat {

enum class CsvLoadStatus {
    Ok,
    FileNotFound,
    EmptyFile,
    MissingColumns,
    InvalidHeader,
    ParseError,
    EmptyField,
    NaNValue,
    InfValue,
    NegativeTimestamp
};

struct CsvIssue {
    std::uint64_t line_number = 0;
    std::string message;
};

struct CsvLoadResult {
    CsvLoadStatus status = CsvLoadStatus::Ok;
    std::vector<IMUSample> samples;
    std::vector<CsvIssue> warnings;
    std::vector<CsvIssue> errors;
    std::uint64_t total_lines = 0;
    std::uint64_t valid_samples = 0;
    std::uint64_t rejected_samples = 0;
    std::string error_message;
};

// Load an IMU CSV file. Expected header (optional but validated if present):
//   device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps
// Each data line must have exactly 9 numeric fields. NaN/inf/empty fields
// are rejected per-line; parsing continues to collect all issues. Duplicate
// sequence numbers and time regressions are reported as warnings, not errors.
// The loader never silently interpolates or rewrites timestamps.
CsvLoadResult load_imu_csv(const std::string& path);

// Write samples to a CSV file with the standard header. Returns false on
// I/O failure.
bool write_imu_csv(const std::string& path, const std::vector<IMUSample>& samples);

}  // namespace motionbeat
