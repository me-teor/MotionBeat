#pragma once

#include "motionbeat/types.hpp"

namespace motionbeat {

bool is_valid_sample(const IMUSample& sample) noexcept;

float acceleration_norm_g(const IMUSample& sample) noexcept;

float angular_velocity_norm_dps(
    const IMUSample& sample
) noexcept;

} // namespace motionbeat
