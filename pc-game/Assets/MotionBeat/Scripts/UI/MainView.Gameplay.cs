using System;
using MotionBeat.Core;
using UnityEngine;
using UnityEngine.UI;

namespace MotionBeat.Runtime.UI
{
    public sealed partial class MainView
    {
        private void BuildPlaying()
        {
            var page = Page(GameState.Playing);
            L("NowPlaying", page, "NOW PLAYING", 0, 0, 340, 26, 14, UiFactory.Muted, true);
            AddPoster("PlayingCover", page, 0, 44, 310, 256);
            playingTitle = L("PlayingTitle", page, "", 0, 319, 344, 76, 29);
            playingDetails = L("PlayingDetails", page, "", 0, 408, 344, 30, 15, UiFactory.Muted);
            Rule(page, 0, 459, 310);
            focusPlayer = L("FocusPlayer", page, "PLAYER 01", 0, 479, 344, 28, 15, UiFactory.Accent);
            focusScore = L("FocusScore", page, "000000", 0, 513, 344, 66, 57, UiFactory.Ink, true);
            focusAccuracy = L("FocusAccuracy", page, "", 0, 584, 344, 28, 15, UiFactory.Muted);
            trackGraphic = Graphic("NoteTrack", page, ArcadeShape.Track, 388, 0, 650, 612);
            track = trackGraphic.rectTransform; track.gameObject.AddComponent<RectMask2D>();
            for (int i = 0; i < 4; i++)
            {
                var lane = new LaneVisual { Root = Box("PlayerLane" + i, track, 0, 0, 650, 612) };
                lane.Name = L("LanePlayer", lane.Root, "", 0, 6, 100, 30, 16, PlayerColors[i], true, TextAnchor.MiddleCenter);
                lane.Target = Box("PlayerTarget", lane.Root, 0, 522, 100, 22, new Color(1, 1, 1, .08f));
                lane.TargetFill = lane.Target.GetComponent<Image>(); lane.TargetFill.raycastTarget = false;
                lane.Grade = L("LaneJudgment", lane.Root, "", 0, 454, 150, 30, 18, PlayerColors[i], true, TextAnchor.MiddleCenter);
                lane.Combo = L("LaneCombo", lane.Root, "", 0, 486, 150, 24, 13, UiFactory.Ink, true, TextAnchor.MiddleCenter);
                lanes.Add(lane);
            }
            L("RankingHeading", page, "LIVE RANKING", 1080, 0, 408, 32, 18, UiFactory.Ink, true);
            for (int i = 0; i < 4; i++)
            {
                var rt = Box("LiveRankRow" + i, page, 1080, 53 + i * 81, 408, 68);
                L("LiveRankNumber", rt, "", 0, 4, 48, 52, 28, UiFactory.Accent, true);
                L("LiveRankPlayer", rt, "", 65, 0, 135, 33, 18);
                L("LiveRankScore", rt, "", 202, 1, 206, 46, 29, UiFactory.Ink, true, TextAnchor.MiddleRight);
                L("LiveRankRate", rt, "", 66, 34, 332, 23, 13, UiFactory.Muted);
                Rule(rt, 0, 66, 408);
            }
            elapsed = L("Elapsed", page, "", 1080, 405, 408, 34, 20, UiFactory.Muted, true);
            practiceControls = Box("PracticeControls", page, 1080, 449, 408, 155).gameObject;
            var clockwiseButton = B("ClockwiseHoldButton", practiceControls.transform, "顺时针", 0, 0, 194, 38, () => { });
            var counterclockwiseButton = B("CounterclockwiseHoldButton", practiceControls.transform, "逆时针", 214, 0, 194, 38, () => { });
            BindHoldButton(clockwiseButton, ActionCode.CIRCLE_CW);
            BindHoldButton(counterclockwiseButton, ActionCode.CIRCLE_CCW);
            B("CyclePlayerButton", page, "切换视角", 1080, 504, 112, 38, () => { inputPlayer = inputPlayer % 4 + 1; Refresh(); });
            inputPlayerLabel = L("InputPlayer", page, "P1", 1212, 504, 80, 38, 22, UiFactory.Accent, true);
            B("MuteButton", page, "声音", 1362, 504, 126, 38, () => { app.Music.Muted = !app.Music.Muted; Refresh(); });
            for (int i = 0; i < 4; i++)
            {
                int index = i;
                var button = B("Action" + Actions[i], practiceControls.transform, "", i * 72, 111, 61, 44, () => app.SubmitAction("P" + inputPlayer, Actions[index]));
                var arrow = Graphic("InputArrow", button.transform, ArcadeShape.Arrow, 17, 8, 27, 27, PlayerColors[i], i); arrow.color = PlayerColors[i];
            }
            practiceControls.SetActive(false);
            B("PauseButton", page, "Ⅱ", 1380, 560, 108, 44, () => app.Send(CommandType.Pause), true);
            for (int i = 0; i < 4; i++)
            {
                var rt = Box("ScoreCard" + (i + 1), page, i * 378, 638, 354, 72, UiFactory.Surface);
                var slot = new HudSlot();
                slot.Accent = Box("PlayerRail", rt, 0, 0, 3, 72, PlayerColors[i]).GetComponent<Image>();
                slot.Name = L("ScorePlayer", rt, "P" + (i + 1), 17, 8, 66, 25, 15, PlayerColors[i], true);
                slot.Grade = L("PlayerGrade", rt, "", 94, 8, 241, 25, 13, UiFactory.Muted, true, TextAnchor.MiddleRight);
                slot.Score = L("ScoreText", rt, "000000", 17, 33, 190, 34, 26, UiFactory.Ink, true);
                slot.Combo = L("PlayerCombo", rt, "", 199, 39, 135, 24, 13, UiFactory.Muted, true, TextAnchor.MiddleRight); hud.Add(slot);
            }
        }
        private PlayerScoreSnapshot FindScore(string id)
        {
            if (app.Rhythm == null) return null;
            foreach (var p in app.Rhythm.Scores()) if (p.PlayerId == id) return p;
            return null;
        }
        private void RefreshHud()
        {
            if (app.Rhythm == null) { progressFill.sizeDelta = new Vector2(0, 3); return; }
            var session = app.Rhythm; double now = Math.Max(0, app.Music.SongMs);
            progressFill.sizeDelta = new Vector2(1488 * Mathf.Clamp01((float)(now / session.Chart.DurationMs)), 3);
            playingTitle.text = session.Chart.Title; playingDetails.text = session.Chart.Notes.Count + " NOTES / 玩家独立轨道";
            elapsed.text = TimeString(now) + " / " + TimeString(session.Chart.DurationMs) + (app.Music.Muted ? "  静音" : "");
            var focused = FindScore("P" + inputPlayer);
            focusPlayer.text = "PLAYER " + inputPlayer.ToString("D2");
            focusScore.text = focused == null ? "------" : focused.Score.ToString("D6");
            focusAccuracy.text = focused == null ? "未参加本局" : "达成率 " + focused.Accuracy.ToString("F1") + "% / MAX " + focused.MaxCombo;
            focusPlayer.color = PlayerColors[inputPlayer - 1];
            var last = focused?.LastJudgment;
            double age = last == null ? 9999 : now - last.AtSongMs;
            trackGraphic.Pulse = age < 250 && last.Grade != Grade.Miss ? Mathf.Exp(-(float)age / 90) : 0; trackGraphic.SetVerticesDirty();
            var ranks = session.Rankings();
            for (int i = 0; i < 4; i++)
            {
                var row = pages[GameState.Playing].transform.Find("LiveRankRow" + i);
                bool exists = i < ranks.Count; row.gameObject.SetActive(exists); if (!exists) continue;
                var rank = ranks[i]; var p = rank.Player;
                row.Find("LiveRankNumber").GetComponent<Text>().text = p.Dnf ? "—" : rank.Rank?.ToString("D2") ?? "—";
                row.Find("LiveRankPlayer").GetComponent<Text>().text = p.PlayerId + (p.Dnf ? " / DNF" : "");
                row.Find("LiveRankScore").GetComponent<Text>().text = p.Score.ToString("D6");
                row.Find("LiveRankRate").GetComponent<Text>().text = p.Dnf ? "已离场" : "达成率 " + p.Accuracy.ToString("F1") + "%";
            }
            for (int i = 0; i < hud.Count; i++)
            {
                var slot = hud[i]; var p = FindScore("P" + (i + 1));
                slot.Accent.color = p == null || p.Dnf ? UiFactory.Line : PlayerColors[i];
                slot.Name.text = "P" + (i + 1) + (p != null && p.Dnf ? " DNF" : "");
                slot.Score.text = p == null ? "------" : p.Score.ToString("D6");
                slot.Combo.text = p == null ? "待下局" : p.Combo + " COMBO";
                bool holding = false;
                if (p != null && !p.Dnf) for (int n = 0; n < session.Chart.Notes.Count; n++)
                    if (session.NoteState(p.PlayerId, n) == NotePlayState.Holding) { holding = true; break; }
                slot.Grade.text = p == null ? "未参赛" : p.Dnf ? "已离场" : holding ? "HOLD" : p.LastJudgment != null && now - p.LastJudgment.AtSongMs < 700 ? p.LastJudgment.Grade.ToString().ToUpperInvariant() : "";
                slot.Grade.color = p != null && !p.Dnf ? PlayerColors[i] : UiFactory.Muted;
            }
        }
        private void RefreshResult(SessionSnapshot snapshot)
        {
            bool completed = snapshot.Outcome == RoundOutcome.Completed;
            resultTitle.text = completed ? "STAGE COMPLETE" : "SESSION ENDED";
            resultTitle.color = completed ? UiFactory.Accent : UiFactory.Violet;
            resultSong.text = app.Rhythm?.Chart.Title ?? "";
            var result = app.Rhythm?.Result;
            PlayerScoreSnapshot best = null;
            if (result != null && result.Rankings.Count > 0) best = result.Rankings[0].Player;
            resultHero.text = best == null ? "------" : best.Score.ToString("D6");
            resultHeroPlayer.text = best == null ? "" : (completed && !best.Dnf ? "本局领先 / " : "本局得分 / ") + best.DisplayName;
            resultSubtitle.text = completed ? "练习评分 / 相同成绩允许并列；DNF 玩家不授予名次。" : "提前结束 / 保留已有统计，本局不授予名次。";
            for (int i = 0; i < results.Count; i++)
            {
                var row = results[i]; bool exists = result != null && i < result.Rankings.Count;
                row.Root.SetActive(exists); if (!exists) continue;
                var rank = result.Rankings[i]; var p = rank.Player;
                row.Rank.text = p.Dnf ? "DNF" : rank.Rank?.ToString("D2") ?? "—";
                row.Rank.fontSize = p.Dnf ? 21 : 30; row.Rank.color = p.Dnf ? UiFactory.Muted : UiFactory.Accent;
                row.Player.text = p.PlayerId + " " + p.DisplayName;
                row.Score.text = p.Score.ToString("D6"); row.Accuracy.text = p.Accuracy.ToString("F1") + "%"; row.Combo.text = p.MaxCombo.ToString();
                row.Counts.text = "PERFECT " + p.Perfect + "  GREAT " + p.Great + "  GOOD " + p.Good + "  MISS " + p.Miss;
                row.Accent.color = p.Dnf ? UiFactory.Line : PlayerColors[PlayerIndex(p.PlayerId)];
            }
        }
        private void BindHoldButton(Button button, ActionCode action)
        {
            string capturedPlayer = null;
            button.gameObject.AddComponent<HoldButtonInput>().Changed = pressed =>
            {
                if (pressed) capturedPlayer = "P" + inputPlayer;
                if (app != null && capturedPlayer != null) app.SetVirtualHold(capturedPlayer, action, pressed);
                if (!pressed) capturedPlayer = null;
            };
        }
        private void RefreshLanes(double now)
        {
            var session = app.Rhythm; int count = session.PlayerIds.Count;
            trackGraphic.LaneCount = count;
            var colors = new Color[count];
            for (int i = 0; i < lanes.Count; i++)
            {
                var lane = lanes[i]; lane.Root.gameObject.SetActive(i < count); if (i >= count) continue;
                string id = session.PlayerIds[i]; int player = PlayerIndex(id);
                var score = FindScore(id); bool dnf = score != null && score.Dnf;
                Color color = dnf ? UiFactory.Muted : PlayerColors[player]; colors[i] = color;
                float width = 650f / count, center = LaneX(i, 535, count);
                lane.Root.name = "PlayerLane_" + id;
                UiFactory.Place(lane.Name.rectTransform, LaneX(i, 20, count) - width * .30f, 7, width * .6f, 28);
                lane.Name.text = id + (dnf ? " / DNF" : ""); lane.Name.color = color;
                UiFactory.Place(lane.Target, center - width * .36f, 525, width * .72f, 19);
                lane.TargetFill.color = new Color(color.r, color.g, color.b, dnf ? .025f : .14f);
                UiFactory.Place(lane.Grade.rectTransform, center - width * .43f, 453, width * .86f, 32);
                lane.Grade.fontSize = count > 2 ? 17 : 23; lane.Grade.color = color;
                UiFactory.Place(lane.Combo.rectTransform, center - width * .43f, 487, width * .86f, 24);
                bool holding = false;
                for (int n = 0; n < session.Chart.Notes.Count; n++)
                    if (session.NoteState(id, n) == NotePlayState.Holding)
                    {
                        holding = true; var note = session.Chart.Notes[n];
                        lane.Grade.text = "HOLD " + Mathf.Clamp01((float)((now - note.TargetMs) / note.DurationMs)).ToString("P0");
                        break;
                    }
                if (!holding) lane.Grade.text = dnf ? "DNF" : score?.LastJudgment != null && now - score.LastJudgment.AtSongMs < 650 ? score.LastJudgment.Grade.ToString().ToUpperInvariant() : "";
                lane.Combo.text = !dnf && score != null && score.Combo > 0 ? score.Combo + " COMBO" : "";
                lane.Grade.transform.SetAsLastSibling(); lane.Combo.transform.SetAsLastSibling();
            }
            trackGraphic.LaneColors = colors; trackGraphic.SetVerticesDirty();
        }
        private NoteVisual CreateNoteVisual()
        {
            var visual = new NoteVisual { Root = Box("PlayerNote", track, 0, 0, 650, 612) };
            visual.Tail = Graphic("HoldTrail", visual.Root, ArcadeShape.HoldTrail, 0, 0, 650, 612);
            visual.Head = Box("NoteHead", visual.Root, 0, 0, 72, 72);
            visual.Icon = Graphic("NoteIcon", visual.Head, ArcadeShape.Arrow, 0, 0, 64, 64);
            var iconRect = visual.Icon.rectTransform;
            iconRect.anchorMin = iconRect.anchorMax = iconRect.pivot = new Vector2(.5f, .5f); iconRect.anchoredPosition = Vector2.zero;
            return visual;
        }
        private void DrawNotes()
        {
            var session = app.Rhythm; if (session == null) return;
            int used = 0, count = session.PlayerIds.Count; double now = app.Music.SongMs;
            RefreshLanes(now);
            for (int lane = 0; lane < count; lane++)
            {
                string playerId = session.PlayerIds[lane]; int player = PlayerIndex(playerId);
                for (int index = 0; index < session.Chart.Notes.Count; index++)
                {
                    var note = session.Chart.Notes[index]; var state = session.NoteState(playerId, index);
                    if (state != NotePlayState.Pending && state != NotePlayState.Holding) continue;
                    double delta = note.TargetMs - now; if (delta > 2300) break; if (delta < -330 && state != NotePlayState.Holding) continue;
                    if (used == notes.Count) notes.Add(CreateNoteVisual());
                    var visual = notes[used++]; visual.Root.gameObject.SetActive(true);
                    visual.Root.name = "Note_" + playerId + "_" + note.Id;
                    double headTime = state == NotePlayState.Holding ? Math.Max(now, note.TargetMs) : note.TargetMs;
                    float y = NoteY(headTime - now), x = LaneX(lane, y, count);
                    float depth = Mathf.Clamp01((float)((headTime - now) / 2300));
                    visual.Head.anchorMin = visual.Head.anchorMax = new Vector2(0, 1);
                    visual.Head.pivot = new Vector2(.5f, .5f); visual.Head.anchoredPosition = new Vector2(x, -y);
                    visual.Head.localScale = Vector3.one * Mathf.Lerp(1, .65f, depth);
                    visual.Icon.Shape = note.IsHold ? ArcadeShape.Rotation : ArcadeShape.Arrow;
                    visual.Icon.Variant = note.IsHold ? note.Action == ActionCode.CIRCLE_CW ? 0 : 1 : Array.IndexOf(Actions, note.Action);
                    visual.Icon.color = PlayerColors[player];
                    visual.Icon.transform.localRotation = note.IsHold && state == NotePlayState.Holding ?
                        Quaternion.Euler(0, 0, (float)(now - note.TargetMs) * .12f * (note.Action == ActionCode.CIRCLE_CW ? -1 : 1)) : Quaternion.identity;
                    visual.Tail.gameObject.SetActive(note.IsHold);
                    if (note.IsHold)
                    {
                        float tailY = NoteY(note.EndMs - now), tailX = LaneX(lane, tailY, count);
                        visual.Tail.HoldHead = new Vector2(x, -y); visual.Tail.HoldTail = new Vector2(tailX, -tailY);
                        float width = Mathf.Min(118, 650f / count * .64f);
                        visual.Tail.HeadWidth = width * Mathf.Lerp(1, .65f, depth);
                        visual.Tail.TailWidth = width * Mathf.Lerp(1, .65f, Mathf.Clamp01((float)((note.EndMs - now) / 2300)));
                        visual.Tail.Variant = visual.Icon.Variant; visual.Tail.Accent = PlayerColors[player]; visual.Tail.SetVerticesDirty();
                    }
                    visual.Icon.SetVerticesDirty();
                }
            }
            for (int i = used; i < notes.Count; i++) notes[i].Root.gameObject.SetActive(false);
            foreach (var lane in lanes) if (lane.Root.gameObject.activeSelf) lane.Root.SetAsLastSibling();
        }
        private static float NoteY(double deltaMs) => 612 - 78 - (float)(deltaMs / 2300) * (612 - 96);
        private static float LaneX(int lane, float fromTop, int count) => Mathf.Lerp(650 * (lane + .5f) / count,
            650 * (.2f + .6f / count * (lane + .5f)), Mathf.Clamp01((612 - fromTop) / 612));
    }
}
