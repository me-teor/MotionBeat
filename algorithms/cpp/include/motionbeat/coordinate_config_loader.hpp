#pragma once

#include "motionbeat/gesture_classifier.hpp"

#include <cstdint>
#include <string>

namespace motionbeat {

struct CoordinateConfigLoadResult {
    CoordinateConfig config{};
    std::string config_path;
    std::string config_sha256;
    std::string wearing_pose;
    std::string calibration_session_id;
    std::string calibration_source;
    std::string error_message;
    bool ok = false;
};

CoordinateConfigLoadResult load_coordinate_config_json(
    const std::string& path
) noexcept;

std::string sha256_file(const std::string& path) noexcept;

std::string sha256_string(const std::string& data) noexcept;

bool validate_coordinate_config(
    const CoordinateConfig& config,
    std::string& error_message
) noexcept;

}  // namespace motionbeat
