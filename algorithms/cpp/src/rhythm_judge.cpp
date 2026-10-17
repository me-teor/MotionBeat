#include "motionbeat/rhythm_judge.hpp"

#include <cstdint>
#include <limits>

namespace motionbeat {

namespace {

Judgement judge_delta(std::int64_t abs_delta, const RhythmJudgeConfig& c) noexcept {
    if (abs_delta <= static_cast<std::int64_t>(c.perfect_window_ms)) {
        return Judgement::Perfect;
    }
    if (abs_delta <= static_cast<std::int64_t>(c.great_window_ms)) {
        return Judgement::Great;
    }
    if (abs_delta <= static_cast<std::int64_t>(c.good_window_ms)) {
        return Judgement::Good;
    }
    return Judgement::Miss;
}

std::uint32_t score_for(Judgement j, const RhythmJudgeConfig& c) noexcept {
    switch (j) {
        case Judgement::Perfect: return c.perfect_score;
        case Judgement::Great:   return c.great_score;
        case Judgement::Good:    return c.good_score;
        default:                 return c.miss_score;
    }
}

}  // namespace

BeatMap::BeatMap(std::vector<BeatNote> notes) noexcept
    : notes_(std::move(notes)) {
    valid_ = true;
    for (std::size_t i = 0; i < notes_.size(); ++i) {
        const BeatNote& n = notes_[i];
        if (n.expected_action == GestureLabel::Unknown) {
            valid_ = false;
            break;
        }
        for (std::size_t j = 0; j < i; ++j) {
            if (notes_[j].note_id == n.note_id) {
                valid_ = false;
                break;
            }
        }
        if (!valid_) break;
        if (i > 0 && notes_[i].target_time_ms < notes_[i - 1].target_time_ms) {
            valid_ = false;
            break;
        }
    }
    if (!valid_) {
        notes_.clear();
    }
}

bool BeatMap::valid() const noexcept { return valid_; }
std::size_t BeatMap::size() const noexcept { return notes_.size(); }

const BeatNote& BeatMap::note(std::size_t index) const noexcept {
    return notes_[index];
}

const std::vector<BeatNote>& BeatMap::notes() const noexcept {
    return notes_;
}

// =====================================================================

RhythmJudge::RhythmJudge(RhythmJudgeConfig config) noexcept
    : config_(config) {}

bool RhythmJudge::valid_config() const noexcept {
    return config_.perfect_window_ms > 0U &&
           config_.perfect_window_ms < config_.great_window_ms &&
           config_.great_window_ms < config_.good_window_ms;
}

void RhythmJudge::reset() noexcept {
    player_id_ = 0;
    state_ = GameState::Idle;
    notes_.clear();
    processed_events_.clear();
    last_song_time_ms_ = 0;
    score_ = 0;
    combo_ = 0;
    max_combo_ = 0;
    perfect_count_ = 0;
    great_count_ = 0;
    good_count_ = 0;
    miss_count_ = 0;
}

void RhythmJudge::reset(
    const BeatMap& beatmap, std::uint32_t player_id
) noexcept {
    reset();
    player_id_ = player_id;
    if (beatmap.valid()) {
        notes_.reserve(beatmap.size());
        for (std::size_t i = 0; i < beatmap.size(); ++i) {
            notes_.push_back(NoteState{beatmap.note(i), NoteStatus::Pending});
        }
        state_ = GameState::Running;
    }
    // invalid beatmap -> stay Idle
}

JudgeStatus RhythmJudge::process_action(
    const ActionInput& action, ScoreResult& output
) noexcept {
    output = ScoreResult{};

    if (!valid_config()) {
        return JudgeStatus::RejectedInvalid;
    }
    if (state_ == GameState::Idle) {
        return JudgeStatus::NotStarted;
    }
    if (state_ == GameState::Paused) {
        return JudgeStatus::Paused;
    }
    if (state_ == GameState::Finished) {
        return JudgeStatus::Finished;
    }

    if (processed_events_.count(action.event_id) > 0U) {
        return JudgeStatus::RejectedDuplicate;
    }
    processed_events_.insert(action.event_id);

    if (action.label == GestureLabel::Unknown) {
        return JudgeStatus::RejectedNoMatch;
    }

    std::size_t best = notes_.size();
    std::int64_t best_abs = std::numeric_limits<std::int64_t>::max();
    for (std::size_t i = 0; i < notes_.size(); ++i) {
        if (notes_[i].status != NoteStatus::Pending) continue;
        if (notes_[i].note.expected_action != action.label) continue;
        const std::int64_t delta =
            static_cast<std::int64_t>(action.song_time_ms) -
            static_cast<std::int64_t>(notes_[i].note.target_time_ms);
        const std::int64_t abs_delta = delta < 0 ? -delta : delta;
        if (abs_delta < best_abs) {
            best_abs = abs_delta;
            best = i;
        }
    }

    if (best == notes_.size()) {
        return JudgeStatus::RejectedNoMatch;
    }
    if (best_abs > static_cast<std::int64_t>(config_.good_window_ms)) {
        return JudgeStatus::RejectedNoMatch;
    }

    const Judgement j = judge_delta(best_abs, config_);
    const std::int64_t delta =
        static_cast<std::int64_t>(action.song_time_ms) -
        static_cast<std::int64_t>(notes_[best].note.target_time_ms);
    apply_hit(best, j, delta, output);
    return JudgeStatus::Accepted;
}

void RhythmJudge::apply_hit(
    std::size_t idx, Judgement j, std::int64_t delta_ms, ScoreResult& output
) noexcept {
    notes_[idx].status = NoteStatus::Hit;
    const std::uint32_t delta_score = score_for(j, config_);
    score_ += delta_score;
    ++combo_;
    if (combo_ > max_combo_) {
        max_combo_ = combo_;
    }
    if (j == Judgement::Perfect) {
        ++perfect_count_;
    } else if (j == Judgement::Great) {
        ++great_count_;
    } else if (j == Judgement::Good) {
        ++good_count_;
    }

    output.player_id = player_id_;
    output.note_id = notes_[idx].note.note_id;
    output.judgement = j;
    output.timing_error_ms = static_cast<float>(delta_ms);
    output.score_delta = delta_score;
    output.combo = combo_;
}

JudgeStatus RhythmJudge::advance_song_time(
    std::uint64_t song_time_ms, std::vector<ScoreResult>& misses
) noexcept {
    misses.clear();
    if (!valid_config()) {
        return JudgeStatus::RejectedInvalid;
    }
    if (state_ == GameState::Idle) {
        return JudgeStatus::NotStarted;
    }
    if (state_ == GameState::Paused) {
        return JudgeStatus::Paused;
    }
    if (state_ == GameState::Finished) {
        return JudgeStatus::Finished;
    }
    if (song_time_ms < last_song_time_ms_) {
        return JudgeStatus::RejectedInvalid;
    }

    last_song_time_ms_ = song_time_ms;
    for (std::size_t i = 0; i < notes_.size(); ++i) {
        if (notes_[i].status != NoteStatus::Pending) continue;
        const std::uint64_t target = notes_[i].note.target_time_ms;
        if (song_time_ms >= target &&
            (song_time_ms - target) > config_.good_window_ms) {
            apply_miss(i, misses.emplace_back());
        }
    }
    return JudgeStatus::Accepted;
}

void RhythmJudge::apply_miss(
    std::size_t idx, ScoreResult& output
) noexcept {
    notes_[idx].status = NoteStatus::Missed;
    combo_ = 0;
    ++miss_count_;
    score_ += config_.miss_score;

    output.player_id = player_id_;
    output.note_id = notes_[idx].note.note_id;
    output.judgement = Judgement::Miss;
    output.timing_error_ms = 0.0f;
    output.score_delta = config_.miss_score;
    output.combo = 0;
}

void RhythmJudge::pause() noexcept {
    if (state_ == GameState::Running) {
        state_ = GameState::Paused;
    }
}

void RhythmJudge::resume() noexcept {
    if (state_ == GameState::Paused) {
        state_ = GameState::Running;
    }
}

void RhythmJudge::finish_song(
    std::vector<ScoreResult>& settlements
) noexcept {
    settlements.clear();
    if (state_ == GameState::Finished) {
        return;
    }
    if (state_ == GameState::Idle) {
        state_ = GameState::Finished;
        return;
    }
    for (std::size_t i = 0; i < notes_.size(); ++i) {
        if (notes_[i].status != NoteStatus::Pending) continue;
        apply_miss(i, settlements.emplace_back());
    }
    state_ = GameState::Finished;
}

std::uint32_t RhythmJudge::player_id() const noexcept { return player_id_; }
std::uint32_t RhythmJudge::score() const noexcept { return score_; }
std::uint32_t RhythmJudge::combo() const noexcept { return combo_; }
std::uint32_t RhythmJudge::max_combo() const noexcept { return max_combo_; }
std::uint32_t RhythmJudge::perfect_count() const noexcept { return perfect_count_; }
std::uint32_t RhythmJudge::great_count() const noexcept { return great_count_; }
std::uint32_t RhythmJudge::good_count() const noexcept { return good_count_; }
std::uint32_t RhythmJudge::miss_count() const noexcept { return miss_count_; }
GameState RhythmJudge::state() const noexcept { return state_; }

}  // namespace motionbeat
