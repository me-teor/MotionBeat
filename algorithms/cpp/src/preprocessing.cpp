#include "motionbeat/preprocessing.hpp"

#include <cmath>

namespace motionbeat {

bool is_valid_sample(const IMUSample& sample) noexcept {
    for (float value : sample.accel_g) {
        if (!std::isfinite(value)) {
            return false;
        }
    }

    for (float value : sample.gyro_dps) {
        if (!std::isfinite(value)) {
            return false;
        }
    }

    return true;
}

float acceleration_norm_g(
    const IMUSample& sample
) noexcept {
    const auto& a = sample.accel_g;

    return std::sqrt(
        a[0] * a[0] +
        a[1] * a[1] +
        a[2] * a[2]
    );
}

float angular_velocity_norm_dps(
    const IMUSample& sample
) noexcept {
    const auto& g = sample.gyro_dps;

    return std::sqrt(
        g[0] * g[0] +
        g[1] * g[1] +
        g[2] * g[2]
    );
}

} // namespace motionbeat
