#include "motionbeat/csv_loader.hpp"

#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iostream>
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

std::string write_temp_file(const std::string& name, const std::string& content) {
    const std::string path = "test_tmp_" + name;
    std::ofstream f(path);
    f << content;
    f.close();
    return path;
}

void remove_temp_file(const std::string& path) {
    std::remove(path.c_str());
}

// 1. Valid CSV parses correctly.
void test_valid_csv() {
    const std::string csv =
        "device_id,sequence,timestamp_ms,ax_g,ay_g,az_g,gx_dps,gy_dps,gz_dps\n"
        "1,1,1000,0,0,1,0,0,0\n"
        "1,2,1020,0,2,1,0,100,0\n"
        "1,3,1040,0,1,1,0,100,0\n";
    const std::string path = write_temp_file("valid.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.status == CsvLoadStatus::Ok, "valid: status Ok");
    expect(r.valid_samples == 3, "valid: 3 samples");
    expect(r.samples.size() == 3, "valid: vector size 3");
    expect(r.samples[0].device_id == 1, "valid: device_id");
    expect(r.samples[1].timestamp_ms == 1020, "valid: timestamp");
    expect(r.samples[2].accel_g[1] == 1.0f, "valid: ay");
    expect(r.errors.empty(), "valid: no errors");
    expect(r.warnings.empty(), "valid: no warnings");
    remove_temp_file(path);
}

// 2. Missing columns rejected.
void test_missing_columns() {
    const std::string csv =
        "1,1,1000,0,0,1,0,0\n";
    const std::string path = write_temp_file("missing.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.status == CsvLoadStatus::MissingColumns,
           "missing: status MissingColumns");
    expect(r.valid_samples == 0, "missing: 0 valid");
    expect(!r.errors.empty(), "missing: has errors");
    remove_temp_file(path);
}

// 3. NaN value rejected.
void test_nan_rejected() {
    const std::string csv =
        "1,1,1000,0,nan,1,0,0,0\n";
    const std::string path = write_temp_file("nan.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.valid_samples == 0, "nan: 0 valid");
    expect(!r.errors.empty(), "nan: has errors");
    remove_temp_file(path);
}

// 4. Infinity value rejected.
void test_inf_rejected() {
    const std::string csv =
        "1,1,1000,0,inf,1,0,0,0\n";
    const std::string path = write_temp_file("inf.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.valid_samples == 0, "inf: 0 valid");
    expect(!r.errors.empty(), "inf: has errors");
    remove_temp_file(path);
}

// 5. Empty field rejected.
void test_empty_field_rejected() {
    const std::string csv =
        "1,1,1000,0,,1,0,0,0\n";
    const std::string path = write_temp_file("empty.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.valid_samples == 0, "empty: 0 valid");
    expect(!r.errors.empty(), "empty: has errors");
    remove_temp_file(path);
}

// 6. Duplicate sequence detected as warning.
void test_duplicate_sequence_warning() {
    const std::string csv =
        "1,1,1000,0,0,1,0,0,0\n"
        "1,1,1020,0,0,1,0,0,0\n";
    const std::string path = write_temp_file("dupseq.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.valid_samples == 2, "dupseq: 2 valid samples");
    expect(!r.warnings.empty(), "dupseq: has warning");
    remove_temp_file(path);
}

// 7. Time regression detected as warning.
void test_time_regression_warning() {
    const std::string csv =
        "1,1,1000,0,0,1,0,0,0\n"
        "1,2,900,0,0,1,0,0,0\n";
    const std::string path = write_temp_file("timereg.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.valid_samples == 2, "timereg: 2 valid samples");
    expect(!r.warnings.empty(), "timereg: has warning");
    remove_temp_file(path);
}

// 8. Non-existent file returns FileNotFound.
void test_file_not_found() {
    const CsvLoadResult r = load_imu_csv("nonexistent_file_xyz.csv");
    expect(r.status == CsvLoadStatus::FileNotFound,
           "notfound: status FileNotFound");
}

// 9. Valid samples coexist with rejected lines.
void test_partial_valid() {
    const std::string csv =
        "1,1,1000,0,0,1,0,0,0\n"
        "1,2,1020,0,0,1,0,0,0\n"
        "1,3,1040,0,nan,1,0,0,0\n"
        "1,4,1060,0,0,1,0,0,0\n";
    const std::string path = write_temp_file("partial.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.valid_samples == 3, "partial: 3 valid (1 rejected)");
    expect(r.rejected_samples == 1, "partial: 1 rejected");
    expect(!r.errors.empty(), "partial: has error for NaN line");
    remove_temp_file(path);
}

// 10. No header still works.
void test_no_header() {
    const std::string csv =
        "1,1,1000,0,0,1,0,0,0\n"
        "1,2,1020,0,0,1,0,0,0\n";
    const std::string path = write_temp_file("noheader.csv", csv);
    const CsvLoadResult r = load_imu_csv(path);
    expect(r.valid_samples == 2, "noheader: 2 valid");
    expect(r.samples[0].device_id == 1, "noheader: device_id");
    remove_temp_file(path);
}

}  // namespace

int main() {
    test_valid_csv();
    test_missing_columns();
    test_nan_rejected();
    test_inf_rejected();
    test_empty_field_rejected();
    test_duplicate_sequence_warning();
    test_time_regression_warning();
    test_file_not_found();
    test_partial_valid();
    test_no_header();

    std::cout << checks - failures << "/" << checks
              << " csv_loader checks passed\n";
    return failures == 0 ? 0 : 1;
}
