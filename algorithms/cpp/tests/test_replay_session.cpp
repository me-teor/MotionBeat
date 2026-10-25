#include "motionbeat/replay_session.hpp"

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

ReplaySessionConfig make_config() {
    ReplaySessionConfig c{};
    // 保留原有测试的 IMU 数据流参数
    c.stream.accel_tau_ms = 1.0f;
    c.stream.gyro_tau_ms = 1.0f;
    c.stream.max_gap_ms = 100;

    // 显式指定测试使用的方向映射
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

struct ReplayOutcome {
    std::vector<ReplayEvent> events;
    std::uint32_t total_samples;
    std::uint32_t total_events;
};

ReplayOutcome run_replay(const std::vector<IMUSample>& samples) {
    GestureReplaySession session(make_config());
    std::vector<ReplayEvent> events;
    for (const auto& s : samples) {
        ReplayEvent ev{};
        const auto st = session.process_sample(s, ev);
        if (st == ReplaySampleStatus::EventEmitted ||
            st == ReplaySampleStatus::NoGesture) {
            events.push_back(ev);
        }
    }
    std::vector<ReplayEvent> pending;
    session.finish(pending);
    for (const auto& ev : pending) {
        events.push_back(ev);
    }
    ReplayOutcome out{};
    out.events = events;
    out.total_samples = session.total_samples();
    out.total_events = session.total_events();
    return out;
}

// 1. Synthetic Up gesture produces EventEmitted with label Up.
void test_up_gesture_emits() {
    GestureReplaySession session(make_config());
    std::vector<ReplayEvent> events;
    for (const auto& s : make_up_gesture()) {
        ReplayEvent ev{};
        const auto st = session.process_sample(s, ev);
        if (st == ReplaySampleStatus::EventEmitted ||
            st == ReplaySampleStatus::NoGesture) {
            events.push_back(ev);
        }
    }
    bool found_up = false;
    for (const auto& ev : events) {
        if (ev.classify_status == ClassifyStatus::Accepted &&
            ev.gesture.label == GestureLabel::Up) {
            found_up = true;
        }
    }
    expect(found_up, "up: emitted Up gesture");
    expect(session.total_events() >= 1, "up: total_events >= 1");
}

// 2. Quiet samples produce no events.
void test_quiet_no_events() {
    GestureReplaySession session(make_config());
    std::vector<IMUSample> quiet;
    for (int i = 0; i < 20; ++i) {
        quiet.push_back(mk_sample(1, static_cast<std::uint32_t>(i + 1),
            1000 + i * 20, 0, 0, 1, 0, 0, 0));
    }
    for (const auto& s : quiet) {
        ReplayEvent ev{};
        session.process_sample(s, ev);
    }
    expect(session.total_events() == 0, "quiet: no events");
}

// 3. Deterministic: same input twice -> same output.
void test_deterministic() {
    const auto out1 = run_replay(make_up_gesture());
    const auto out2 = run_replay(make_up_gesture());
    expect(out1.events.size() == out2.events.size(),
           "det: same event count");
    if (out1.events.size() == out2.events.size()) {
        for (std::size_t i = 0; i < out1.events.size(); ++i) {
            expect(out1.events[i].gesture.label == out2.events[i].gesture.label,
                   "det: same label");
            expect(out1.events[i].gesture.timestamp_ms ==
                   out2.events[i].gesture.timestamp_ms,
                   "det: same timestamp");
        }
    }
}

// 4. Reset clears state.
void test_reset() {
    GestureReplaySession session(make_config());
    for (const auto& s : make_up_gesture()) {
        ReplayEvent ev{};
        session.process_sample(s, ev);
    }
    expect(session.total_samples() > 0, "reset: samples before reset");
    session.reset();
    expect(session.total_samples() == 0, "reset: samples cleared");
    expect(session.total_events() == 0, "reset: events cleared");
    expect(session.last_gesture_label() == GestureLabel::Unknown,
           "reset: label cleared");
}

// 5. Ambiguous gesture -> NoGesture (Unknown).
void test_ambiguous_no_gesture() {
    GestureReplaySession session(make_config());
    std::vector<ReplayEvent> events;
    for (const auto& s : make_ambiguous_gesture()) {
        ReplayEvent ev{};
        const auto st = session.process_sample(s, ev);
        if (st == ReplaySampleStatus::EventEmitted ||
            st == ReplaySampleStatus::NoGesture) {
            events.push_back(ev);
        }
    }
    bool has_accepted = false;
    for (const auto& ev : events) {
        if (ev.classify_status == ClassifyStatus::Accepted &&
            ev.gesture.label != GestureLabel::Unknown) {
            has_accepted = true;
        }
    }
    expect(!has_accepted, "ambig: no accepted directional gesture");
}

// 6. finish() drains in-flight segment.
void test_finish_drains() {
    GestureReplaySession session(make_config());
    // Feed only the active portion (no quiet tail).
    auto gesture = make_up_gesture();
    // Truncate to just the active samples (remove quiet tail).
    gesture.resize(8);
    for (const auto& s : gesture) {
        ReplayEvent ev{};
        session.process_sample(s, ev);
    }
    // No event yet because segment hasn't ended.
    const std::uint32_t events_before = session.total_events();
    std::vector<ReplayEvent> pending;
    session.finish(pending);
    expect(!pending.empty(), "finish: pending events produced");
    expect(session.total_events() > events_before,
           "finish: events increased after drain");
}

// 7. Multi-instance isolation.
void test_multi_instance() {
    GestureReplaySession a(make_config());
    GestureReplaySession b(make_config());
    for (const auto& s : make_up_gesture(1, 1000, 1)) {
        ReplayEvent ev{};
        a.process_sample(s, ev);
    }
    for (const auto& s : make_up_gesture(2, 1000, 1)) {
        ReplayEvent ev{};
        b.process_sample(s, ev);
    }
    expect(a.device_id() == 1, "iso: a device 1");
    expect(b.device_id() == 2, "iso: b device 2");
    expect(a.total_events() >= 1, "iso: a has events");
    expect(b.total_events() >= 1, "iso: b has events");
}

// 8. finish() sets flushed flag on drained events.
void test_finish_sets_flushed() {
    GestureReplaySession session(make_config());
    auto gesture = make_up_gesture();
    gesture.resize(8);
    for (const auto& s : gesture) {
        ReplayEvent ev{};
        session.process_sample(s, ev);
    }
    std::vector<ReplayEvent> pending;
    session.finish(pending);
    expect(!pending.empty(), "flushed: events produced");
    for (const auto& ev : pending) {
        expect(ev.flushed, "flushed: flag is true");
    }
}

// 9. Normal (non-flushed) events have flushed=false.
void test_normal_events_not_flushed() {
    GestureReplaySession session(make_config());
    std::vector<ReplayEvent> events;
    for (const auto& s : make_up_gesture()) {
        ReplayEvent ev{};
        const auto st = session.process_sample(s, ev);
        if (st == ReplaySampleStatus::EventEmitted ||
            st == ReplaySampleStatus::NoGesture) {
            events.push_back(ev);
        }
    }
    for (const auto& ev : events) {
        expect(!ev.flushed, "notflushed: flag is false for normal events");
    }
}

// 10. RejectedUnknown events have segment_id > 0 and event_id == 0.
void test_rejected_unknown_segment_and_event_id() {
    const auto out = run_replay(make_ambiguous_gesture());
    bool found_rejected = false;
    for (const auto& ev : out.events) {
        if (ev.classify_status == ClassifyStatus::RejectedUnknown) {
            found_rejected = true;
            expect(ev.segment_id > 0, "unk_id: segment_id > 0");
            expect(ev.gesture.event_id == 0, "unk_id: event_id == 0");
        }
    }
    expect(found_rejected, "unk_id: ambiguous gesture produced RejectedUnknown");
}

// 11. Consecutive Unknown events have different segment_ids, both event_id == 0.
void test_consecutive_unknowns_different_segment_ids() {
    std::vector<IMUSample> samples;
    auto g1 = make_ambiguous_gesture(1, 1000, 1);
    auto g2 = make_ambiguous_gesture(1, 5000, 100);
    samples.insert(samples.end(), g1.begin(), g1.end());
    samples.insert(samples.end(), g2.begin(), g2.end());
    const auto out = run_replay(samples);
    std::vector<std::uint64_t> seg_ids;
    for (const auto& ev : out.events) {
        if (ev.classify_status == ClassifyStatus::RejectedUnknown) {
            expect(ev.gesture.event_id == 0, "consec_unk: event_id == 0");
            seg_ids.push_back(ev.segment_id);
        }
    }
    expect(seg_ids.size() >= 2, "consec_unk: at least 2 unknown events");
    if (seg_ids.size() >= 2) {
        expect(seg_ids[0] != seg_ids[1], "consec_unk: different segment_ids");
    }
}

// 12. Unknown then Accepted: different segment_ids, Accepted has non-zero event_id.
void test_unknown_then_accepted() {
    std::vector<IMUSample> samples;
    auto ambig = make_ambiguous_gesture(1, 1000, 1);
    auto up = make_up_gesture(1, 5000, 100);
    samples.insert(samples.end(), ambig.begin(), ambig.end());
    samples.insert(samples.end(), up.begin(), up.end());
    const auto out = run_replay(samples);
    bool found_unknown = false;
    bool found_accepted = false;
    std::uint64_t unknown_seg = 0;
    std::uint64_t accepted_seg = 0;
    for (const auto& ev : out.events) {
        if (ev.classify_status == ClassifyStatus::RejectedUnknown) {
            found_unknown = true;
            unknown_seg = ev.segment_id;
            expect(ev.gesture.event_id == 0, "unk_then_acc: unknown event_id == 0");
        } else if (ev.classify_status == ClassifyStatus::Accepted &&
                   ev.gesture.label != GestureLabel::Unknown) {
            found_accepted = true;
            accepted_seg = ev.segment_id;
            expect(ev.gesture.event_id > 0, "unk_then_acc: accepted event_id > 0");
        }
    }
    expect(found_unknown, "unk_then_acc: found unknown event");
    expect(found_accepted, "unk_then_acc: found accepted event");
    if (found_unknown && found_accepted) {
        expect(unknown_seg != accepted_seg, "unk_then_acc: different segment_ids");
    }
}

// 13. Multiple Accepted events have unique event_ids and segment_ids.
void test_multiple_accepted_unique_ids() {
    std::vector<IMUSample> samples;
    auto g1 = make_up_gesture(1, 1000, 1);
    auto g2 = make_up_gesture(1, 5000, 100);
    samples.insert(samples.end(), g1.begin(), g1.end());
    samples.insert(samples.end(), g2.begin(), g2.end());
    const auto out = run_replay(samples);
    std::vector<std::uint64_t> event_ids;
    std::vector<std::uint64_t> seg_ids;
    for (const auto& ev : out.events) {
        if (ev.classify_status == ClassifyStatus::Accepted &&
            ev.gesture.label != GestureLabel::Unknown) {
            expect(ev.gesture.event_id > 0, "multi_acc: event_id > 0");
            expect(ev.segment_id > 0, "multi_acc: segment_id > 0");
            event_ids.push_back(ev.gesture.event_id);
            seg_ids.push_back(ev.segment_id);
        }
    }
    expect(event_ids.size() >= 2, "multi_acc: at least 2 accepted events");
    if (event_ids.size() >= 2) {
        expect(event_ids[0] != event_ids[1], "multi_acc: unique event_ids");
        expect(seg_ids[0] != seg_ids[1], "multi_acc: unique segment_ids");
    }
}

// 14. Multi-instance: independent segment_id sequences, both start from 1.
void test_multi_instance_segment_ids() {
    GestureReplaySession a(make_config());
    GestureReplaySession b(make_config());
    std::vector<ReplayEvent> a_events;
    std::vector<ReplayEvent> b_events;
    for (const auto& s : make_up_gesture(1, 1000, 1)) {
        ReplayEvent ev{};
        const auto st = a.process_sample(s, ev);
        if (st == ReplaySampleStatus::EventEmitted ||
            st == ReplaySampleStatus::NoGesture) {
            a_events.push_back(ev);
        }
    }
    for (const auto& s : make_up_gesture(2, 1000, 1)) {
        ReplayEvent ev{};
        const auto st = b.process_sample(s, ev);
        if (st == ReplaySampleStatus::EventEmitted ||
            st == ReplaySampleStatus::NoGesture) {
            b_events.push_back(ev);
        }
    }
    if (!a_events.empty() && !b_events.empty()) {
        expect(a_events[0].segment_id == b_events[0].segment_id,
               "multi_seg: independent sessions start segment_id at 1");
    }
    expect(!a_events.empty(), "multi_seg: session a has events");
    expect(!b_events.empty(), "multi_seg: session b has events");
}

// 15. All emitted segments have segment_id >= 1, sequential and unique.
void test_segment_ids_sequential_unique() {
    std::vector<IMUSample> samples;
    auto g1 = make_ambiguous_gesture(1, 1000, 1);
    auto g2 = make_up_gesture(1, 5000, 100);
    auto g3 = make_ambiguous_gesture(1, 9000, 200);
    samples.insert(samples.end(), g1.begin(), g1.end());
    samples.insert(samples.end(), g2.begin(), g2.end());
    samples.insert(samples.end(), g3.begin(), g3.end());
    const auto out = run_replay(samples);
    std::vector<std::uint64_t> seg_ids;
    for (const auto& ev : out.events) {
        seg_ids.push_back(ev.segment_id);
    }
    expect(seg_ids.size() >= 2, "seq: at least 2 segments");
    for (std::size_t i = 0; i < seg_ids.size(); ++i) {
        expect(seg_ids[i] >= 1, "seq: segment_id >= 1");
    }
    for (std::size_t i = 1; i < seg_ids.size(); ++i) {
        expect(seg_ids[i] != seg_ids[i - 1], "seq: consecutive segment_ids differ");
    }
}

}  // namespace

int main() {
    test_up_gesture_emits();
    test_quiet_no_events();
    test_deterministic();
    test_reset();
    test_ambiguous_no_gesture();
    test_finish_drains();
    test_multi_instance();
    test_finish_sets_flushed();
    test_normal_events_not_flushed();
    test_rejected_unknown_segment_and_event_id();
    test_consecutive_unknowns_different_segment_ids();
    test_unknown_then_accepted();
    test_multiple_accepted_unique_ids();
    test_multi_instance_segment_ids();
    test_segment_ids_sequential_unique();

    std::cout << checks - failures << "/" << checks
              << " replay_session checks passed\n";
    return failures == 0 ? 0 : 1;
}
