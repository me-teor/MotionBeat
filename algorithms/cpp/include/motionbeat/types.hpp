#pragma once

#include <array>
#include <cstdint>

namespace motionbeat {

struct IMUSample {
    std::uint32_t device_id = 0;
    std::uint32_t sequence = 0;
    std::uint64_t timestamp_ms = 0;

    // Acceleration in g, including gravity.
    std::array<float, 3> accel_g{};

    // Angular velocity in degrees per second.
    std::array<float, 3> gyro_dps{};
};

enum class GestureLabel {
    Unknown,
    Up,
    Down,
    Left,
    Right
};

struct GestureEvent {
    std::uint32_t device_id = 0;
    std::uint64_t event_id = 0;
    GestureLabel label = GestureLabel::Unknown;

    std::uint64_t start_timestamp_ms = 0;
    std::uint64_t end_timestamp_ms = 0;
    std::uint64_t timestamp_ms = 0;

    float confidence = 0.0f;
};

enum class Judgement {
    Perfect,
    Great,
    Good,
    Miss
};

struct ScoreResult {
    std::uint32_t player_id = 0;
    std::uint32_t note_id = 0;

    Judgement judgement = Judgement::Miss;

    float timing_error_ms = 0.0f;
    std::uint32_t score_delta = 0;
    std::uint32_t combo = 0;
};

} // namespace motionbeat
