#include "motionbeat/beatmap.hpp"
#include "motionbeat/rhythm_judge.hpp"

#include <cstdint>
#include <iostream>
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

BeatNote make_note(
    std::uint32_t id, std::uint64_t t, GestureLabel action
) {
    BeatNote n{};
    n.note_id = id;
    n.target_time_ms = t;
    n.expected_action = action;
    return n;
}

ActionInput make_action(
    std::uint64_t event_id, GestureLabel label, std::uint64_t song_time
) {
    ActionInput a{};
    a.event_id = event_id;
    a.label = label;
    a.song_time_ms = song_time;
    return a;
}

BeatMap single_note(std::uint32_t id, std::uint64_t t, GestureLabel a) {
    return BeatMap(std::vector<BeatNote>{make_note(id, t, a)});
}

RhythmJudgeConfig default_config() {
    return RhythmJudgeConfig{};
}

// 1. Perfect / Great / Good / Miss.
void test_judgement_tiers() {
    BeatMap bm(std::vector<BeatNote>{
        make_note(1, 1000, GestureLabel::Up),
        make_note(2, 2000, GestureLabel::Up),
        make_note(3, 3000, GestureLabel::Up),
        make_note(4, 4000, GestureLabel::Up)
    });
    RhythmJudge j(default_config());
    j.reset(bm, 1);

    ScoreResult out{};
    expect(j.process_action(make_action(1, GestureLabel::Up, 1000), out) ==
           JudgeStatus::Accepted, "tier: perfect accepted");
    expect(out.judgement == Judgement::Perfect, "tier: perfect");

    expect(j.process_action(make_action(2, GestureLabel::Up, 2150), out) ==
           JudgeStatus::Accepted, "tier: great accepted");
    expect(out.judgement == Judgement::Great, "tier: great");

    expect(j.process_action(make_action(3, GestureLabel::Up, 3300), out) ==
           JudgeStatus::Accepted, "tier: good accepted");
    expect(out.judgement == Judgement::Good, "tier: good");

    std::vector<ScoreResult> misses{};
    expect(j.advance_song_time(5000, misses) == JudgeStatus::Accepted,
           "tier: advance past last note");
    expect(misses.size() == 1U, "tier: one missed note");
    expect(misses[0].judgement == Judgement::Miss, "tier: miss");
    expect(j.miss_count() == 1U, "tier: miss count");
}

// 2. Window boundaries.
void test_window_boundaries() {
    const struct {
        std::int64_t delta;
        Judgement expected;
        bool accepted;
    } cases[] = {
        {120,  Judgement::Perfect, true},
        {121,  Judgement::Great,   true},
        {220,  Judgement::Great,   true},
        {221,  Judgement::Good,    true},
        {350,  Judgement::Good,    true},
        {351,  Judgement::Miss,    false},
    };
    for (const auto& c : cases) {
        RhythmJudge j(default_config());
        const std::uint64_t target = 10000;
        j.reset(single_note(1, target, GestureLabel::Up), 1);
        const std::uint64_t t =
            c.delta >= 0 ? target + static_cast<std::uint64_t>(c.delta)
                         : target - static_cast<std::uint64_t>(-c.delta);
        ScoreResult out{};
        const JudgeStatus st =
            j.process_action(make_action(1, GestureLabel::Up, t), out);
        if (c.accepted) {
            expect(st == JudgeStatus::Accepted, "bound: accepted");
            expect(out.judgement == c.expected, "bound: judgement at delta");
        } else {
            expect(st == JudgeStatus::RejectedNoMatch,
                   "bound: out of window rejected");
        }
    }
}

// 3. Early / late symmetry.
void test_early_late_symmetry() {
    for (std::int64_t d = -120; d <= 120; d += 120) {
        RhythmJudge j(default_config());
        const std::uint64_t target = 5000;
        j.reset(single_note(1, target, GestureLabel::Up), 1);
        const std::uint64_t t =
            d >= 0 ? target + static_cast<std::uint64_t>(d)
                   : target - static_cast<std::uint64_t>(-d);
        ScoreResult out{};
        j.process_action(make_action(1, GestureLabel::Up, t), out);
        expect(out.judgement == Judgement::Perfect,
               "sym: perfect at +/-120");
    }
}

// 4. Correct vs wrong direction.
void test_direction_match() {
    RhythmJudge j(default_config());
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    ScoreResult out{};
    expect(j.process_action(make_action(1, GestureLabel::Up, 1000), out) ==
           JudgeStatus::Accepted, "dir: correct direction accepted");
    expect(j.process_action(make_action(2, GestureLabel::Down, 1000), out) ==
           JudgeStatus::RejectedNoMatch, "dir: wrong direction no match");
}

// 5. One event cannot score twice.
void test_event_no_duplicate() {
    RhythmJudge j(default_config());
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    ScoreResult out{};
    expect(j.process_action(make_action(7, GestureLabel::Up, 1000), out) ==
           JudgeStatus::Accepted, "dup: first accepted");
    expect(j.process_action(make_action(7, GestureLabel::Up, 1000), out) ==
           JudgeStatus::RejectedDuplicate, "dup: second rejected");
    expect(j.score() == 1000U, "dup: score not doubled");
}

// 6. One note cannot score twice.
void test_note_no_duplicate() {
    BeatMap bm(std::vector<BeatNote>{
        make_note(1, 1000, GestureLabel::Up),
        make_note(2, 2000, GestureLabel::Up)
    });
    RhythmJudge j(default_config());
    j.reset(bm, 1);
    ScoreResult out{};
    j.process_action(make_action(1, GestureLabel::Up, 1000), out);
    const std::uint32_t first_note = out.note_id;
    j.process_action(make_action(2, GestureLabel::Up, 2000), out);
    const std::uint32_t second_note = out.note_id;
    expect(first_note != second_note, "note: different notes matched");
    expect(second_note == 2U, "note: second action hit second note");
}

// 7. Adjacent same-direction notes matched in order.
void test_adjacent_same_direction() {
    BeatMap bm(std::vector<BeatNote>{
        make_note(1, 1000, GestureLabel::Right),
        make_note(2, 1500, GestureLabel::Right),
        make_note(3, 2000, GestureLabel::Right)
    });
    RhythmJudge j(default_config());
    j.reset(bm, 1);
    ScoreResult out{};
    expect(j.process_action(make_action(1, GestureLabel::Right, 1000), out) ==
           JudgeStatus::Accepted, "adj: first");
    expect(out.note_id == 1U, "adj: first note id");
    expect(j.process_action(make_action(2, GestureLabel::Right, 1500), out) ==
           JudgeStatus::Accepted, "adj: second");
    expect(out.note_id == 2U, "adj: second note id");
    expect(j.process_action(make_action(3, GestureLabel::Right, 2000), out) ==
           JudgeStatus::Accepted, "adj: third");
    expect(out.note_id == 3U, "adj: third note id");
    expect(j.combo() == 3U, "adj: combo built");
}

// 8. Deterministic choice among multiple candidates.
void test_deterministic_multi_candidate() {
    BeatMap bm(std::vector<BeatNote>{
        make_note(10, 1000, GestureLabel::Up),
        make_note(20, 1100, GestureLabel::Up)
    });
    RhythmJudge j(default_config());
    j.reset(bm, 1);
    ScoreResult out{};
    // action at 1050 is equidistant (50ms) from both; earlier target wins.
    expect(j.process_action(make_action(1, GestureLabel::Up, 1050), out) ==
           JudgeStatus::Accepted, "cand: accepted");
    expect(out.note_id == 10U, "cand: earlier target chosen on tie");
}

// 9. Timed-out note becomes Miss.
void test_timeout_miss() {
    RhythmJudge j(default_config());
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    std::vector<ScoreResult> misses{};
    expect(j.advance_song_time(1350, misses) == JudgeStatus::Accepted,
           "timeout: 1350 still in window");
    expect(misses.empty(), "timeout: no miss at 1350");
    expect(j.advance_song_time(1351, misses) == JudgeStatus::Accepted,
           "timeout: 1351 past window");
    expect(misses.size() == 1U, "timeout: one miss at 1351");
    expect(j.miss_count() == 1U, "timeout: miss count");
    expect(j.combo() == 0U, "timeout: combo reset");
}

// 10. Pause suppresses timeout settlement.
void test_pause_no_settlement() {
    RhythmJudge j(default_config());
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    j.pause();
    std::vector<ScoreResult> misses{};
    expect(j.advance_song_time(5000, misses) == JudgeStatus::Paused,
           "pause: advance returns paused");
    expect(misses.empty(), "pause: no miss while paused");
    expect(j.miss_count() == 0U, "pause: no miss counted");
    j.resume();
    expect(j.advance_song_time(5000, misses) == JudgeStatus::Accepted,
           "pause: resume settles");
    expect(misses.size() == 1U, "pause: miss after resume");
}

// 11. Reset clears residual state.
void test_reset_no_residual() {
    RhythmJudge j(default_config());
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    ScoreResult out{};
    j.process_action(make_action(1, GestureLabel::Up, 1000), out);
    expect(j.score() == 1000U, "reset: scored before reset");
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    expect(j.score() == 0U, "reset: score cleared");
    expect(j.combo() == 0U, "reset: combo cleared");
    expect(j.perfect_count() == 0U, "reset: counts cleared");
    expect(j.state() == GameState::Running, "reset: running again");
    // Same event id can be reused after reset.
    expect(j.process_action(make_action(1, GestureLabel::Up, 1000), out) ==
           JudgeStatus::Accepted, "reset: event id reusable after reset");
}

// 12. Player score isolation.
void test_player_isolation() {
    RhythmJudge a(default_config());
    RhythmJudge b(default_config());
    a.reset(single_note(1, 1000, GestureLabel::Up), 1);
    b.reset(single_note(1, 1000, GestureLabel::Up), 2);
    ScoreResult out{};
    a.process_action(make_action(1, GestureLabel::Up, 1000), out);
    b.process_action(make_action(1, GestureLabel::Up, 1050), out);
    b.process_action(make_action(2, GestureLabel::Up, 2000), out);  // no match
    expect(a.player_id() == 1U, "iso: a player id");
    expect(b.player_id() == 2U, "iso: b player id");
    expect(a.score() == 1000U, "iso: a score independent");
    expect(b.score() == 1000U, "iso: b score independent");
    a.process_action(make_action(2, GestureLabel::Up, 2000), out);
    expect(a.score() == 1000U, "iso: a unaffected by b");
}

// 13. Invalid / duplicate / regressing inputs.
void test_invalid_inputs() {
    ScoreResult out{};
    std::vector<ScoreResult> misses{};

    // Invalid config: windows not strictly increasing.
    RhythmJudgeConfig bad{};
    bad.perfect_window_ms = 200;
    bad.great_window_ms = 200;
    bad.good_window_ms = 300;
    RhythmJudge bad_j(bad);
    bad_j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    expect(bad_j.process_action(
        make_action(1, GestureLabel::Up, 1000), out) ==
        JudgeStatus::RejectedInvalid, "inv: bad config rejected");

    // Song-time regression.
    RhythmJudge j(default_config());
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    j.advance_song_time(2000, misses);
    expect(j.advance_song_time(1500, misses) == JudgeStatus::RejectedInvalid,
           "inv: song time regression rejected");

    // Not started.
    RhythmJudge idle(default_config());
    expect(idle.process_action(
        make_action(1, GestureLabel::Up, 1000), out) ==
        JudgeStatus::NotStarted, "inv: not started");

    // Invalid beatmap -> stays idle.
    BeatMap invalid_bm(std::vector<BeatNote>{
        make_note(1, 1000, GestureLabel::Unknown)
    });
    expect(!invalid_bm.valid(), "inv: unknown action invalidates beatmap");
    RhythmJudge inv_bm_j(default_config());
    inv_bm_j.reset(invalid_bm, 1);
    expect(inv_bm_j.state() == GameState::Idle, "inv: invalid beatmap idle");
    expect(inv_bm_j.process_action(
        make_action(1, GestureLabel::Up, 1000), out) ==
        JudgeStatus::NotStarted, "inv: invalid beatmap rejects action");
}

// 14. Finish song settles all pending notes.
void test_finish_song_settlement() {
    BeatMap bm(std::vector<BeatNote>{
        make_note(1, 1000, GestureLabel::Up),
        make_note(2, 2000, GestureLabel::Up),
        make_note(3, 3000, GestureLabel::Up)
    });
    RhythmJudge j(default_config());
    j.reset(bm, 1);
    ScoreResult out{};
    j.process_action(make_action(1, GestureLabel::Up, 1000), out);
    std::vector<ScoreResult> settlements{};
    j.finish_song(settlements);
    expect(settlements.size() == 2U, "finish: two pending settled");
    expect(j.state() == GameState::Finished, "finish: state finished");
    expect(j.miss_count() == 2U, "finish: misses counted");
    // Idempotent.
    j.finish_song(settlements);
    expect(settlements.empty(), "finish: idempotent");
}

// 15. Deterministic replay: same sequence -> same result.
void test_deterministic_replay() {
    auto run_once = []() -> std::uint32_t {
        BeatMap bm(std::vector<BeatNote>{
            make_note(1, 1000, GestureLabel::Up),
            make_note(2, 2000, GestureLabel::Down),
            make_note(3, 3000, GestureLabel::Left)
        });
        RhythmJudge j(default_config());
        j.reset(bm, 1);
        ScoreResult out{};
        std::vector<ScoreResult> misses{};
        j.process_action(make_action(1, GestureLabel::Up, 1100), out);
        j.advance_song_time(2100, misses);
        j.process_action(make_action(2, GestureLabel::Down, 2050), out);
        j.process_action(make_action(3, GestureLabel::Right, 3000), out);
        j.advance_song_time(4000, misses);
        std::vector<ScoreResult> settlements{};
        j.finish_song(settlements);
        return j.score();
    };
    const std::uint32_t s1 = run_once();
    const std::uint32_t s2 = run_once();
    expect(s1 == s2, "replay: identical scores");
    expect(s1 > 0U, "replay: non-trivial score");
}

// 16. Unknown-direction action does not match.
void test_unknown_action_no_match() {
    RhythmJudge j(default_config());
    j.reset(single_note(1, 1000, GestureLabel::Up), 1);
    ScoreResult out{};
    expect(j.process_action(make_action(1, GestureLabel::Unknown, 1000), out) ==
           JudgeStatus::RejectedNoMatch, "unk: unknown direction no match");
    expect(j.score() == 0U, "unk: no score for unknown");
}

// 17. Unmatched action does not break combo or double-penalize.
void test_unmatched_action_safe() {
    BeatMap bm(std::vector<BeatNote>{
        make_note(1, 1000, GestureLabel::Up),
        make_note(2, 2000, GestureLabel::Up)
    });
    RhythmJudge j(default_config());
    j.reset(bm, 1);
    ScoreResult out{};
    j.process_action(make_action(1, GestureLabel::Up, 1000), out);
    expect(j.combo() == 1U, "safe: combo 1 after hit");
    // Unmatched action (no pending note within window for this direction).
    expect(j.process_action(make_action(2, GestureLabel::Down, 5000), out) ==
           JudgeStatus::RejectedNoMatch, "safe: unmatched rejected");
    expect(j.combo() == 1U, "safe: combo preserved on no-match");
    expect(j.score() == 1000U, "safe: score unchanged on no-match");
}

}  // namespace

int main() {
    test_judgement_tiers();
    test_window_boundaries();
    test_early_late_symmetry();
    test_direction_match();
    test_event_no_duplicate();
    test_note_no_duplicate();
    test_adjacent_same_direction();
    test_deterministic_multi_candidate();
    test_timeout_miss();
    test_pause_no_settlement();
    test_reset_no_residual();
    test_player_isolation();
    test_invalid_inputs();
    test_finish_song_settlement();
    test_deterministic_replay();
    test_unknown_action_no_match();
    test_unmatched_action_safe();

    std::cout << checks - failures << "/" << checks
              << " C5 checks passed\n";
    return failures == 0 ? 0 : 1;
}
