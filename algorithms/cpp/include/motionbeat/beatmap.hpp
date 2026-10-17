#pragma once

#include "motionbeat/types.hpp"

#include <cstddef>
#include <cstdint>
#include <vector>

namespace motionbeat {

// A single target in a beat map. First version only supports a single
// directional action (Up/Down/Left/Right). expected_action must not be
// Unknown.
struct BeatNote {
    std::uint32_t note_id = 0;
    std::uint64_t target_time_ms = 0;
    GestureLabel expected_action = GestureLabel::Unknown;
};

// Holds a validated beat map. Invariants checked at construction:
//   - expected_action != Unknown for every note
//   - note_id is unique across all notes
//   - notes are sorted by target_time_ms (non-decreasing)
// An invalid BeatMap reports valid()==false and is empty; RhythmJudge will
// refuse to start with one. C5 does not generate beat maps (that is E-team's
// job); it only consumes and validates them.
class BeatMap {
public:
    BeatMap() = default;
    explicit BeatMap(std::vector<BeatNote> notes) noexcept;

    bool valid() const noexcept;
    std::size_t size() const noexcept;
    const BeatNote& note(std::size_t index) const noexcept;
    const std::vector<BeatNote>& notes() const noexcept;

private:
    std::vector<BeatNote> notes_{};
    bool valid_ = true;
};

}  // namespace motionbeat
