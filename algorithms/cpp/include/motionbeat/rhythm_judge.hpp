#pragma once

#include "motionbeat/beatmap.hpp"
#include "motionbeat/types.hpp"

#include <cstddef>
#include <cstdint>
#include <unordered_set>
#include <vector>

namespace motionbeat {

// Timing windows and base scores. All defaults are initial values, not tuned
// against real playtesting. Windows must satisfy
//   0 < perfect_window < great_window < good_window.
struct RhythmJudgeConfig {
    std::uint64_t perfect_window_ms = 120;
    std::uint64_t great_window_ms = 220;
    std::uint64_t good_window_ms = 350;

    std::uint32_t perfect_score = 1000;
    std::uint32_t great_score = 700;
    std::uint32_t good_score = 400;
    std::uint32_t miss_score = 0;
};

enum class GameState {
    Idle,
    Running,
    Paused,
    Finished
};

enum class JudgeStatus {
    Accepted,           // action matched a note; output holds the ScoreResult
    RejectedDuplicate,  // event_id already processed
    RejectedNoMatch,    // no pending matching-direction note within window
    RejectedInvalid,    // invalid config or song-time regression
    NotStarted,         // judge is Idle
    Paused,             // judge is Paused (action/time ignored)
    Finished            // judge is Finished
};

// Action input expressed in the SONG time axis. The caller (external adapter
// layer) is responsible for converting the device monotonic clock to the song
// playback position; RhythmJudge does NOT perform BLE time synchronization.
// event_id comes from GestureEvent.event_id and is used for de-duplication.
struct ActionInput {
    std::uint64_t event_id = 0;
    GestureLabel label = GestureLabel::Unknown;
    std::uint64_t song_time_ms = 0;
};

// Per-player rhythm judge. One instance per player per song. Not thread-safe.
// Lifecycle: reset(beatmap, player_id) starts a song; process_action /
// advance_song_time drive play; pause/resume gate settlement; finish_song
// settles leftover notes; reset() returns to Idle.
class RhythmJudge {
public:
    explicit RhythmJudge(RhythmJudgeConfig config = {}) noexcept;

    // Start a new song for this player. If the beatmap is invalid the judge
    // stays Idle and all actions return NotStarted.
    void reset(const BeatMap& beatmap, std::uint32_t player_id) noexcept;
    // Return to Idle with no residual state.
    void reset() noexcept;

    // Feed one action. On Accepted, output holds the judgement. An event is
    // consumed at most once regardless of match outcome.
    JudgeStatus process_action(
        const ActionInput& action, ScoreResult& output
    ) noexcept;

    // Advance the song clock. Any pending note whose judgement window has
    // fully elapsed (song_time - target > good_window) is settled as Miss and
    // appended to `misses`. Returns Paused/Finished/NotStarted when not
    // Running, or RejectedInvalid on song-time regression.
    JudgeStatus advance_song_time(
        std::uint64_t song_time_ms, std::vector<ScoreResult>& misses
    ) noexcept;

    void pause() noexcept;
    void resume() noexcept;

    // Settle every still-pending note as Miss and move to Finished. Idempotent:
    // a second call produces no further settlements.
    void finish_song(std::vector<ScoreResult>& settlements) noexcept;

    std::uint32_t player_id() const noexcept;
    std::uint32_t score() const noexcept;
    std::uint32_t combo() const noexcept;
    std::uint32_t max_combo() const noexcept;
    std::uint32_t perfect_count() const noexcept;
    std::uint32_t great_count() const noexcept;
    std::uint32_t good_count() const noexcept;
    std::uint32_t miss_count() const noexcept;
    GameState state() const noexcept;

private:
    enum class NoteStatus { Pending, Hit, Missed };
    struct NoteState {
        BeatNote note{};
        NoteStatus status = NoteStatus::Pending;
    };

    bool valid_config() const noexcept;
    void apply_hit(
        std::size_t note_index, Judgement j, std::int64_t delta_ms,
        ScoreResult& output
    ) noexcept;
    void apply_miss(std::size_t note_index, ScoreResult& output) noexcept;

    RhythmJudgeConfig config_{};
    std::uint32_t player_id_ = 0;
    GameState state_ = GameState::Idle;
    std::vector<NoteState> notes_{};
    std::unordered_set<std::uint64_t> processed_events_{};
    std::uint64_t last_song_time_ms_ = 0;

    std::uint32_t score_ = 0;
    std::uint32_t combo_ = 0;
    std::uint32_t max_combo_ = 0;
    std::uint32_t perfect_count_ = 0;
    std::uint32_t great_count_ = 0;
    std::uint32_t good_count_ = 0;
    std::uint32_t miss_count_ = 0;
};

}  // namespace motionbeat
