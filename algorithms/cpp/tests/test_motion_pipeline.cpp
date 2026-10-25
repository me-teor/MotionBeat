#include "motionbeat/motion_pipeline.hpp"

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

PipelineConfig make_config() {
    PipelineConfig c{};
    // Near-pass-through filter so synthetic data behaves predictably.
    c.stream.accel_tau_ms = 1.0f;
    c.stream.gyro_tau_ms = 1.0f;
    c.stream.max_gap_ms = 100;
    // Explicit +1 signs: tests must not depend on header defaults.
    c.classifier.coords.horizontal_sign = 1.0f;
    c.classifier.coords.vertical_sign = 1.0f;
    return c;
}

IMUSample mk_sample(
    std::uint32_t device, std::uint32_t seq, std::uint64_t ts,
    float ax, float ay, float az, float gx, float gy, float gz
) {
    IMUSample s{};
    s.device_id = device;
    s.sequence = seq;
    s.timestamp_ms = ts;
    s.accel_g = {ax, ay, az};
    s.gyro_dps = {gx, gy, gz};
    return s;
}

// Up gesture: vertical (Y) accel positive-then-negative, gyro_y large.
// Peak gyro is at the first active sample (t0+20) since gyro is constant.
std::vector<IMUSample> make_up_gesture(
    std::uint32_t device = 1,
    std::uint64_t t0 = 1000,
    std::uint32_t seq0 = 1
) {
    const std::uint32_t d = device;
    std::vector<IMUSample> v;
    v.push_back(mk_sample(d, seq0,     t0,        0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 1, t0 + 20,   0, 2.0f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 2, t0 + 40,   0, 1.5f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 3, t0 + 60,   0, 0.5f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 4, t0 + 80,   0,-0.5f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 5, t0 + 100,  0,-1.0f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 6, t0 + 120,  0,-0.5f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 7, t0 + 140,  0, 0,    1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 8, t0 + 160,  0, 0,    1, 0, 30,  0));
    v.push_back(mk_sample(d, seq0 + 9, t0 + 180,  0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 10,t0 + 200,  0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 11,t0 + 220,  0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 12,t0 + 260,  0, 0,    1, 0, 0,   0));
    return v;
}

// Ambiguous gesture: equal energy on X and Y -> classifier returns Unknown.
std::vector<IMUSample> make_ambiguous_gesture(
    std::uint32_t device = 1,
    std::uint64_t t0 = 1000,
    std::uint32_t seq0 = 1
) {
    const std::uint32_t d = device;
    std::vector<IMUSample> v;
    v.push_back(mk_sample(d, seq0,     t0,        0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 1, t0 + 20,   2.0f, 2.0f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 2, t0 + 40,   1.0f, 1.0f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 3, t0 + 60,   0.5f, 0.5f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 4, t0 + 80,  -0.5f,-0.5f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 5, t0 + 100, -1.0f,-1.0f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 6, t0 + 120, -0.5f,-0.5f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 7, t0 + 140,  0, 0,    1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 8, t0 + 160,  0, 0,    1, 0, 30,  0));
    v.push_back(mk_sample(d, seq0 + 9, t0 + 180,  0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 10,t0 + 200,  0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 11,t0 + 220,  0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 12,t0 + 260,  0, 0,    1, 0, 0,   0));
    return v;
}

// Gesture interrupted by a large sampling gap during active motion.
std::vector<IMUSample> make_interrupted_gesture(
    std::uint32_t device = 1,
    std::uint64_t t0 = 1000,
    std::uint32_t seq0 = 1
) {
    const std::uint32_t d = device;
    std::vector<IMUSample> v;
    v.push_back(mk_sample(d, seq0,     t0,        0, 0,    1, 0, 0,   0));
    v.push_back(mk_sample(d, seq0 + 1, t0 + 20,   0, 2.0f, 1, 0, 100, 0));
    v.push_back(mk_sample(d, seq0 + 2, t0 + 40,   0, 1.5f, 1, 0, 100, 0));
    // 200ms gap exceeds max_sample_gap_ms (80) -> data interrupted.
    v.push_back(mk_sample(d, seq0 + 3, t0 + 240,  0, 0,    1, 0, 0,   0));
    return v;
}

BeatNote note(std::uint32_t id, std::uint64_t t, GestureLabel a) {
    BeatNote n{};
    n.note_id = id;
    n.target_time_ms = t;
    n.expected_action = a;
    return n;
}

BeatMap single_note(std::uint32_t id, std::uint64_t t, GestureLabel a) {
    return BeatMap(std::vector<BeatNote>{note(id, t, a)});
}

// Run a sample sequence through the pipeline; return the last status and
// capture any emitted ScoreResult.
PipelineStatus run_sequence(
    MotionPipeline& p, const std::vector<IMUSample>& samples,
    ScoreResult& out
) {
    PipelineStatus last = PipelineStatus::Accepted;
    for (const auto& s : samples) {
        last = p.process_sample(s, out);
    }
    return last;
}

// 1. A valid synthetic action flows C2->C4 and emits a gesture.
void test_valid_action_emits_gesture() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    const PipelineStatus last = run_sequence(p, make_up_gesture(), out);
    expect(last == PipelineStatus::GestureEmitted, "e2e: gesture emitted");
    expect(p.last_gesture_label() == GestureLabel::Up, "e2e: label is up");
}

// 2. The recognized event reaches C5 and produces a ScoreResult.
void test_event_reaches_judge() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    run_sequence(p, make_up_gesture(), out);
    expect(out.note_id == 1U, "e2e: matched note id");
    expect(out.player_id == 1U, "e2e: player id set");
    expect(p.score() > 0U, "e2e: score increased");
}

// 3. Correct direction + time yields expected scoring.
void test_correct_direction_time_scores() {
    MotionPipeline p(make_config());
    // Peak timestamp is t0+20 = 1020 with offset 0 -> song time 1020.
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    run_sequence(p, make_up_gesture(), out);
    expect(out.judgement == Judgement::Perfect, "e2e: perfect timing");
    expect(out.score_delta == 1000U, "e2e: perfect score delta");
    expect(p.combo() == 1U, "e2e: combo one");
}

// 4. Wrong direction is not counted as a hit.
void test_wrong_direction_not_counted() {
    MotionPipeline p(make_config());
    // Beatmap expects Down, action is Up.
    p.start(single_note(1, 1020, GestureLabel::Down), 1, 1, TimeMap{0});
    ScoreResult out{};
    const PipelineStatus last = run_sequence(p, make_up_gesture(), out);
    expect(last == PipelineStatus::GestureRejected, "e2e: wrong dir rejected");
    expect(p.score() == 0U, "e2e: no score for wrong direction");
    expect(p.combo() == 0U, "e2e: no combo for wrong direction");
}

// 5. UNKNOWN does not produce a valid directional hit.
void test_unknown_no_hit() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    const PipelineStatus last = run_sequence(p, make_ambiguous_gesture(), out);
    expect(last == PipelineStatus::NoGesture, "e2e: ambiguous -> no gesture");
    expect(p.last_gesture_label() == GestureLabel::Unknown,
           "e2e: unknown label");
    expect(p.score() == 0U, "e2e: no score for unknown");
}

// 6. Abnormally terminated action is not scored as a complete gesture.
void test_abnormal_not_scored() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    const PipelineStatus last = run_sequence(
        p, make_interrupted_gesture(), out
    );
    expect(last == PipelineStatus::NoGesture, "e2e: interrupt -> no gesture");
    expect(p.score() == 0U, "e2e: no score on interrupt");
}

// 7. Duplicate samples and data gaps do not cause duplicate scoring.
void test_duplicates_and_gaps_safe() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};

    auto gesture = make_up_gesture();
    // Inject a duplicate-timestamp sample after the first; C2 rejects it.
    auto dup = gesture[1];
    dup.sequence = gesture[1].sequence;  // same seq -> duplicate
    gesture.insert(gesture.begin() + 2, dup);

    PipelineStatus last = PipelineStatus::Accepted;
    for (const auto& s : gesture) {
        last = p.process_sample(s, out);
    }
    expect(p.score() == 1000U, "e2e: duplicate sample does not double score");
    expect(p.perfect_count() == 1U, "e2e: single perfect despite duplicate");
}

// 8. One action cannot consume the same note twice.
void test_no_double_consume() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    run_sequence(p, make_up_gesture(), out);
    expect(p.score() == 1000U, "consume: first action scored");
    // A second full gesture arrives; the only note is already hit.
    ScoreResult out2{};
    const PipelineStatus last = run_sequence(
        p, make_up_gesture(1, 3000, 100), out2
    );
    expect(last == PipelineStatus::GestureRejected,
           "consume: second gesture no note available");
    expect(p.score() == 1000U, "consume: score unchanged after second");
}

// 9. reset() allows an independent new round.
void test_reset_independent_round() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    run_sequence(p, make_up_gesture(), out);
    expect(p.score() == 1000U, "reset: scored in round 1");

    p.reset();
    expect(p.state() == GameState::Idle, "reset: idle after reset");
    expect(p.score() == 0U, "reset: score cleared");

    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out2{};
    run_sequence(p, make_up_gesture(), out2);
    expect(p.score() == 1000U, "reset: independent round 2 scores");
}

// 10. Replaying the same sequence yields identical results.
void test_deterministic_replay() {
    auto run_once = []() -> std::uint32_t {
        MotionPipeline p(make_config());
        p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
        ScoreResult out{};
        run_sequence(p, make_up_gesture(), out);
        return p.score();
    };
    const std::uint32_t s1 = run_once();
    const std::uint32_t s2 = run_once();
    expect(s1 == s2, "replay: identical scores");
    expect(s1 == 1000U, "replay: expected score");
}

// 11. Multiple device instances do not leak state.
void test_multi_instance_isolation() {
    MotionPipeline a(make_config());
    MotionPipeline b(make_config());
    a.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    b.start(single_note(1, 1020, GestureLabel::Up), 2, 2, TimeMap{0});
    ScoreResult out{};
    run_sequence(a, make_up_gesture(1, 1000, 1), out);
    run_sequence(b, make_up_gesture(2, 1000, 1), out);
    expect(a.player_id() == 1U, "iso: a player");
    expect(b.player_id() == 2U, "iso: b player");
    expect(a.device_id() == 1U, "iso: a device");
    expect(b.device_id() == 2U, "iso: b device");
    expect(a.score() == 1000U, "iso: a score");
    expect(b.score() == 1000U, "iso: b score");
    // Feed a second gesture to a only; b must be unaffected.
    run_sequence(a, make_up_gesture(1, 3000, 100), out);
    expect(b.score() == 1000U, "iso: b unaffected by a");
}

// 12. Not started rejects samples.
void test_not_started() {
    MotionPipeline p(make_config());
    ScoreResult out{};
    expect(p.process_sample(mk_sample(1, 1, 1000, 0, 0, 1, 0, 0, 0), out) ==
           PipelineStatus::NotStarted, "nostart: rejects sample");
}

// 13. advance_song_time settles timed-out notes through the pipeline.
void test_advance_settles_timeout() {
    MotionPipeline p(make_config());
    p.start(single_note(1, 1020, GestureLabel::Up), 1, 1, TimeMap{0});
    ScoreResult out{};
    std::vector<ScoreResult> misses{};
    // No action; advance well past the note window (1020 + 350 + 1).
    p.advance_song_time(1400, misses);
    expect(misses.size() == 1U, "advance: timeout miss settled");
    expect(p.miss_count() == 1U, "advance: miss count");
    expect(p.combo() == 0U, "advance: combo reset on miss");
}

// 14. finish_song settles leftover notes.
void test_finish_song_settlement() {
    BeatMap bm(std::vector<BeatNote>{
        note(1, 1020, GestureLabel::Up),
        note(2, 5000, GestureLabel::Up)
    });
    MotionPipeline p(make_config());
    p.start(bm, 1, 1, TimeMap{0});
    ScoreResult out{};
    run_sequence(p, make_up_gesture(), out);  // hits note 1
    std::vector<ScoreResult> settlements{};
    p.finish_song(settlements);
    expect(settlements.size() == 1U, "finish: one pending settled");
    expect(p.state() == GameState::Finished, "finish: state finished");
    expect(p.miss_count() == 1U, "finish: miss counted");
}

}  // namespace

int main() {
    test_valid_action_emits_gesture();
    test_event_reaches_judge();
    test_correct_direction_time_scores();
    test_wrong_direction_not_counted();
    test_unknown_no_hit();
    test_abnormal_not_scored();
    test_duplicates_and_gaps_safe();
    test_no_double_consume();
    test_reset_independent_round();
    test_deterministic_replay();
    test_multi_instance_isolation();
    test_not_started();
    test_advance_settles_timeout();
    test_finish_song_settlement();

    std::cout << checks - failures << "/" << checks
              << " C6 checks passed\n";
    return failures == 0 ? 0 : 1;
}
