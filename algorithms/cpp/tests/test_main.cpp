#include "motionbeat/preprocessing.hpp"

#include <cmath>
#include <iostream>
#include <limits>

int main() {
    using namespace motionbeat;

    IMUSample sample{};

    sample.device_id = 1;
    sample.sequence = 10;
    sample.timestamp_ms = 1000;

    sample.accel_g = {3.0f, 4.0f, 0.0f};
    sample.gyro_dps = {0.0f, 0.0f, 10.0f};

    if (!is_valid_sample(sample)) {
        std::cerr << "FAIL: valid IMU sample rejected\n";
        return 1;
    }

    if (std::fabs(acceleration_norm_g(sample) - 5.0f) > 1e-5f) {
        std::cerr << "FAIL: acceleration norm\n";
        return 1;
    }

    if (std::fabs(angular_velocity_norm_dps(sample) - 10.0f) > 1e-5f) {
        std::cerr << "FAIL: angular velocity norm\n";
        return 1;
    }

    sample.gyro_dps[0] =
        std::numeric_limits<float>::quiet_NaN();

    if (is_valid_sample(sample)) {
        std::cerr << "FAIL: NaN sample accepted\n";
        return 1;
    }

    std::cout << "All foundation tests passed\n";
    return 0;
}
