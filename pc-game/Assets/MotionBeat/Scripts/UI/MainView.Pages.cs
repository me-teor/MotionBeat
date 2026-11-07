using MotionBeat.Core;
using UnityEngine;
using UnityEngine.UI;

namespace MotionBeat.Runtime.UI
{
    public sealed partial class MainView
    {
        private void BuildHeader()
        {
            var mark = Graphic("BrandMark", stage, ArcadeShape.Slant, 56, 31, 41, 38); mark.color = UiFactory.Accent;
            L("BrandLetters", stage, "M", 57, 30, 40, 39, 24, UiFactory.Background, true, TextAnchor.MiddleCenter);
            L("Brand", stage, "MOTIONBEAT", 111, 25, 260, 49, 26, UiFactory.Ink, true);
            navigation = L("Navigation", stage, "", 570, 27, 520, 45, 16, UiFactory.Muted, false, TextAnchor.MiddleCenter);
            mode = L("Mode", stage, "LOCAL / 本地演示", 1238, 29, 306, 39, 14, UiFactory.Accent, false, TextAnchor.MiddleRight);
            Rule(stage, 56, 94, 1488);
            progressFill = Box("MusicProgress", stage, 56, 93, 0, 3, UiFactory.Accent);
        }
        private void BuildIdle()
        {
            var page = Page(GameState.Idle);
            L("Eyebrow", page, "MOVE YOUR BODY. FIND YOUR BEAT.", 0, 54, 710, 30, 15, UiFactory.Accent, true);
            L("HeroMotion", page, "MOTION", -5, 98, 830, 152, 132, UiFactory.Ink, true);
            L("HeroBeat", page, "BEAT_", -5, 231, 760, 158, 132, UiFactory.Accent, true);
            L("HeroChinese", page, "让身体，跟上节拍。", 2, 412, 720, 53, 31);
            L("HeroDescription", page, "从第一拍开始。与伙伴一起，进入你的节奏舞台。", 2, 478, 740, 36, 18, UiFactory.Muted);
            B("ConnectButton", page, "进入舞台 →", 0, 552, 314, 68, () => app.Connect(), true);
            Pill(page, "本地练习 · 1—4 人", 335, 572, 195, UiFactory.Violet);
            ambient = Graphic("HeroOrbit", page, ArcadeShape.Orbit, 760, 10, 690, 596);
            L("HeroOrbitNumber", page, "01", 964, 203, 265, 120, 90, UiFactory.Ink, true, TextAnchor.MiddleCenter);
            L("HeroOrbitCaption", page, "FIND YOUR FREQUENCY", 928, 323, 337, 30, 13, UiFactory.Violet, true, TextAnchor.MiddleCenter);
            Rule(page, 815, 620, 630);
            L("HeroFootnote", page, "RHYTHM / MOVEMENT / CONNECTION", 815, 636, 630, 30, 14, UiFactory.Muted, true);
        }
        private void BuildLobby()
        {
            var page = Page(GameState.Lobby);
            L("SelectHeading", page, "SELECT MUSIC", 0, 0, 420, 48, 37, UiFactory.Ink, true);
            L("SelectSubheading", page, "选择你的下一段节奏", 0, 52, 420, 28, 17, UiFactory.Muted);
            previousButton = B("PreviousSongButton", page, "‹", 332, 8, 44, 38, () => app.SelectSong(-1));
            nextButton = B("NextSongButton", page, "›", 388, 8, 44, 38, () => app.SelectSong(1));
            AddPoster("SelectedCover", page, 0, 94, 432, 388);
            songTitle = L("SongTitle", page, "曲库加载中", 474, 2, 1014, 55, 35);
            songDetails = L("SongInfo", page, "", 476, 60, 1012, 36, 17, UiFactory.Muted);
            L("LibraryLabel", page, "LOCAL COLLECTION", 476, 112, 620, 28, 14, UiFactory.Muted, true);
            Pill(page, "LOCAL TRACKS", 1356, 110, 132, UiFactory.Violet);
            for (int i = 0; i < 3; i++)
            {
                var row = new SongRow();
                row.Button = B("SongChoice" + i, page, "", 474, 154 + i * 105, 1014, 94, () => SelectIndex(row.Index));
                row.Root = row.Button.gameObject;
                row.Accent = Box("SelectionRail", row.Root.transform, 0, 0, 4, 94, UiFactory.Accent).GetComponent<Image>();
                row.Number = L("TrackNumber", row.Root.transform, "", 18, 16, 42, 60, 24, UiFactory.Muted, true);
                row.Art = Graphic("SongThumbnail", row.Root.transform, ArcadeShape.Poster, 76, 10, 74, 74);
                row.Title = L("TrackTitle", row.Root.transform, "", 174, 13, 620, 39, 24);
                row.Subtitle = L("TrackSubtitle", row.Root.transform, "本地原创练习曲", 176, 54, 630, 25, 14, UiFactory.Muted);
                row.Selected = L("TrackSelection", row.Root.transform, "", 822, 25, 168, 42, 15, UiFactory.Accent, false, TextAnchor.MiddleRight);
                foreach (var graphic in row.Root.GetComponentsInChildren<Graphic>()) if (graphic != row.Button.targetGraphic) graphic.raycastTarget = false;
                songs.Add(row);
            }
            L("PlayerDockHeading", page, "组队准备", 0, 507, 660, 28, 19);
            addPlayerButton = B("AddPlayerButton", page, "+ 添加玩家", 1328, 500, 160, 37, () => app.AddPlayer());
            for (int i = 0; i < 4; i++)
            {
                var rt = Box("LobbySlot" + (i + 1), page, i * 378, 550, 354, 85, UiFactory.Surface);
                var slot = new PlayerSlot();
                slot.Accent = Box("PlayerRail", rt, 0, 0, 3, 85, PlayerColors[i]).GetComponent<Image>();
                L("PlayerId", rt, "P" + (i + 1), 17, 10, 55, 30, 20, PlayerColors[i], true);
                slot.Name = L("PlayerName", rt, "", 75, 10, 255, 30, 18);
                slot.State = L("PlayerState", rt, "", 17, 45, 181, 27, 14, UiFactory.Muted);
                slot.Ready = B("PlayerReadyButton", rt, "准备", 218, 41, 118, 33, () => app.ToggleReady(slot.Id));
                slot.Join = B("JoinSlotButton", rt, "+ 加入", 218, 41, 118, 33, () => app.AddPlayer());
                slots.Add(slot);
            }
            readyStatus = L("ReadyStatus", page, "", 0, 654, 730, 42, 18, UiFactory.Muted);
            reloadButton = B("ReloadSongsButton", page, "刷新曲库", 998, 654, 176, 48, () => app.ReloadSongs());
            startButton = B("StartButton", page, "开始演出 →", 1194, 646, 294, 64, () => app.Send(CommandType.Start), true);
        }
        private void BuildReady()
        {
            var page = Page(GameState.Ready);
            Graphic("ReadyOrbit", page, ArcadeShape.Orbit, 500, 20, 488, 488, UiFactory.Violet);
            L("ReadyEyebrow", page, "GET READY", 450, 36, 588, 48, 28, UiFactory.Accent, true, TextAnchor.MiddleCenter);
            countdown = L("Countdown", page, "03", 494, 132, 500, 252, 188, UiFactory.Ink, true, TextAnchor.MiddleCenter);
            readySong = L("ReadySong", page, "", 180, 436, 1128, 54, 35, UiFactory.Ink, false, TextAnchor.MiddleCenter);
            readyPlayers = L("ReadyPlayers", page, "", 380, 503, 728, 34, 16, UiFactory.Violet, false, TextAnchor.MiddleCenter);
            L("ReadyHelp", page, "跟随音符方向；旋转长音持续至尾部。", 260, 558, 968, 34, 19, UiFactory.Muted, false, TextAnchor.MiddleCenter);
            B("CancelReadyButton", page, "返回选曲", 644, 634, 200, 48, () => app.Send(CommandType.CancelPreparation));
        }
        private void BuildResult()
        {
            var page = Page(GameState.Result);
            L("ResultEyebrow", page, "THE LAST NOTE.", 0, 0, 420, 31, 14, UiFactory.Violet, true);
            resultTitle = L("ResultTitle", page, "STAGE COMPLETE", 0, 38, 1488, 62, 44, UiFactory.Accent, true);
            AddPoster("ResultCover", page, 0, 137, 360, 328);
            resultSong = L("ResultSong", page, "", 0, 488, 370, 89, 31);
            L("ResultScope", page, "练习成绩 · 本局结算", 0, 596, 370, 32, 17, UiFactory.Muted);
            resultHero = L("ResultHero", page, "000000", 430, 119, 675, 85, 72, UiFactory.Ink, true);
            resultHeroPlayer = L("ResultHeroPlayer", page, "", 1120, 146, 368, 50, 18, UiFactory.Accent, false, TextAnchor.MiddleRight);
            Rule(page, 430, 220, 1058);
            L("RankColumn", page, "名次", 447, 232, 74, 30, 15, UiFactory.Muted);
            L("PlayerColumn", page, "玩家", 530, 232, 225, 30, 15, UiFactory.Muted);
            L("ScoreColumn", page, "得分", 805, 232, 248, 30, 15, UiFactory.Muted, false, TextAnchor.MiddleRight);
            L("RateColumn", page, "达成率", 1110, 232, 190, 30, 15, UiFactory.Muted, false, TextAnchor.MiddleCenter);
            L("ComboColumn", page, "最大连击", 1348, 232, 125, 30, 15, UiFactory.Muted, false, TextAnchor.MiddleCenter);
            for (int i = 0; i < 4; i++)
            {
                var rt = Box("ResultRow" + i, page, 430, 275 + i * 84, 1058, 74, UiFactory.Surface);
                var row = new ResultRow { Root = rt.gameObject };
                row.Accent = Box("ResultRail", rt, 0, 0, 3, 74, PlayerColors[i]).GetComponent<Image>();
                row.Rank = L("ResultRank", rt, "", 17, 8, 74, 54, 30, UiFactory.Accent, true);
                row.Player = L("ResultPlayer", rt, "", 100, 5, 225, 34, 19);
                row.Counts = L("ResultCounts", rt, "", 100, 40, 550, 25, 13, UiFactory.Muted);
                row.Score = L("ResultScore", rt, "", 375, 8, 248, 36, 27, UiFactory.Ink, true, TextAnchor.MiddleRight);
                row.Accuracy = L("ResultAccuracy", rt, "", 680, 10, 190, 40, 23, UiFactory.Violet, true, TextAnchor.MiddleCenter);
                row.Combo = L("ResultCombo", rt, "", 918, 10, 125, 40, 23, UiFactory.Ink, true, TextAnchor.MiddleCenter); results.Add(row);
            }
            resultSubtitle = L("ResultInfo", page, "", 430, 619, 1058, 30, 15, UiFactory.Muted);
            B("BackToLobbyButton", page, "返回选曲 →", 1194, 658, 294, 53, () => app.Send(CommandType.ReturnToLobby), true);
        }
        private void BuildError()
        {
            var page = Page(GameState.Error);
            L("ErrorCode", page, "SIGNAL LOST", 0, 77, 1100, 133, 100, UiFactory.Violet, true);
            L("ErrorTitle", page, "舞台暂时离线", 0, 233, 1100, 64, 39);
            errorInfo = L("ErrorInfo", page, "", 0, 329, 1000, 115, 21, UiFactory.Muted);
            B("RecoverButton", page, "重新连接并返回选曲 →", 0, 494, 360, 65, () => app.Send(CommandType.Recover, CommandSource.System), true);
            Graphic("ErrorOrbit", page, ArcadeShape.Orbit, 968, 105, 456, 456, UiFactory.Violet);
        }
        private void BuildFooter()
        {
            Rule(stage, 56, 846, 1488);
            footer = L("FooterHint", stage, "", 56, 858, 1060, 25, 13, UiFactory.Muted);
            B("ToolsButton", stage, "开发工具", 1374, 855, 170, 30, () => ToggleTools());
        }
    }
}
