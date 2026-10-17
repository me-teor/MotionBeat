#include "motionbeat/imu_stream.hpp"

#include <cmath>
#include <cstdint>
#include <iostream>
#include <limits>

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

IMUSample make_sample(
    std::uint32_t sequence,
    std::uint64_t timestamp_ms,
    float acceleration_x = 0.0f,
    std::uint32_t device_id = 1
) {
    IMUSample sample{};
    sample.device_id = device_id;
    sample.sequence = sequence;
    sample.timestamp_ms = timestamp_ms;
    sample.accel_g = {acceleration_x, 0.0f, 1.0f};
    sample.gyro_dps = {0.0f, 0.0f, 0.0f};
    return sample;
}

void test_low_pass_and_invalid_samples() {
    IMUStreamProcessor processor({20.0f, 20.0f, 100});
    FilteredIMUSample result{};
    expect(processor.process(make_sample(10, 1000), result) ==
           IMUStreamStatus::Accepted, "first sample is accepted");
    expect(result.accel_g[0] == 0.0f, "first sample sets baseline");

    auto invalid = make_sample(11, 1020);
    invalid.accel_g[0] = std::numeric_limits<float>::quiet_NaN();
    expect(processor.process(invalid, result) ==
           IMUStreamStatus::InvalidSample, "NaN rejected");
    expect(result.raw.sequence == 10, "rejected sample does not change output");

    expect(processor.process(make_sample(11, 1020, 10.0f), result) ==
           IMUStreamStatus::Accepted, "valid sample after NaN accepted");
    const float expected = 10.0f * (1.0f - std::exp(-1.0f));
    expect(std::fabs(result.accel_g[0] - expected) < 0.0001f,
           "low-pass uses measured sample delta time");
    expect(result.accel_g[0] < result.raw.accel_g[0],
           "filtered input does not instantaneously jump to peak");

    expect(processor.process(make_sample(11, 1040), result) ==
           IMUStreamStatus::DuplicateOrOldSequence,
           "duplicate sequence rejected");
    expect(processor.process(make_sample(12, 1019), result) ==
           IMUStreamStatus::NonIncreasingTimestamp,
           "backward timestamp rejected");
    expect(processor.process(make_sample(12, 1040, 4.0f, 2), result) ==
           IMUStreamStatus::DeviceMismatch,
           "different device requires separate processor");
}

void test_gap_and_session_reset() {
    IMUStreamProcessor processor({20.0f, 20.0f, 100});
    FilteredIMUSample result{};
    processor.process(make_sample(1, 1000), result);
    expect(processor.process(make_sample(3, 1020, 7.0f), result) ==
           IMUStreamStatus::ResetAfterSequenceGap,
           "dropped sequence forces filter reset");
    expect(result.accel_g[0] == 7.0f,
           "sequence gap restarts baseline from valid sample");
    expect(processor.process(make_sample(4, 1200, 5.0f), result) ==
           IMUStreamStatus::ResetAfterTimeGap,
           "long time gap forces filter reset");
    expect(result.accel_g[0] == 5.0f,
           "time gap restarts baseline from valid sample");

    processor.reset();
    expect(processor.process(make_sample(1, 10, 2.0f, 2), result) ==
           IMUStreamStatus::Accepted,
           "reset allows a new device connection and timestamp epoch");
}

void test_sequence_wrap_and_configuration() {
    IMUStreamProcessor processor({20.0f, 20.0f, 100});
    FilteredIMUSample result{};
    processor.process(make_sample(UINT32_MAX, 1000), result);
    expect(processor.process(make_sample(0, 1020), result) ==
           IMUStreamStatus::Accepted,
           "uint32 sequence wrap is supported");

    IMUStreamProcessor bad_processor({0.0f, 20.0f, 100});
    expect(bad_processor.process(make_sample(1, 1000), result) ==
           IMUStreamStatus::InvalidConfiguration,
           "invalid filter time constant rejected");
}

}  // namespace

int main() {
    test_low_pass_and_invalid_samples();
    test_gap_and_session_reset();
    test_sequence_wrap_and_configuration();
    std::cout << checks - failures << "/" << checks
              << " C2 checks passed\n";
    return failures == 0 ? 0 : 1;
}
