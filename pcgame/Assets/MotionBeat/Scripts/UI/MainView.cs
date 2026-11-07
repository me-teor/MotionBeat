using System;
using System.Collections.Generic;
using System.Text;
using MotionBeat.Core;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace MotionBeat.Runtime.UI
{
    // Presentation only; game rules remain in GameFlowController and RhythmSession.
    public sealed partial class MainView : MonoBehaviour
    {
        private AppBootstrap app;
        private RectTransform stage, track, progressFill;
        private readonly Dictionary<GameState, GameObject> pages = new Dictionary<GameState, GameObject>();
        private readonly List<PlayerSlot> slots = new List<PlayerSlot>();
        private readonly List<HudSlot> hud = new List<HudSlot>();
        private readonly List<SongRow> songs = new List<SongRow>();
        private readonly List<ResultRow> results = new List<ResultRow>();
        private readonly List<NoteVisual> notes = new List<NoteVisual>();
        private readonly List<LaneVisual> lanes = new List<LaneVisual>();
        private readonly List<Poster> posters = new List<Poster>();
        private Text navigation, mode, footer, songTitle, songDetails, readyStatus, countdown, readySong, readyPlayers;
        private Text elapsed, focusPlayer, focusScore, focusAccuracy, playingTitle, playingDetails;
        private Text resultTitle, resultSubtitle, resultHero, resultHeroPlayer, resultSong, errorInfo, diagnostics, inputPlayerLabel, toolStatus;
        private Button startButton, previousButton, nextButton, reloadButton, addPlayerButton;
        private Button practiceToggleButton;
        private GameObject pausePanel, toolsPanel, practiceControls;
        private ArcadeGraphic trackGraphic, ambient;
        private int inputPlayer = 1;
        private bool built;
        private GameState lastState = (GameState)(-1);
        private float nextHud;
        private static readonly ActionCode[] Actions = { ActionCode.LEFT, ActionCode.UP, ActionCode.DOWN, ActionCode.RIGHT };
        private static readonly Color[] PlayerColors = { UiFactory.Accent, UiFactory.Violet, new Color32(255, 157, 183, 255), new Color32(100, 215, 231, 255) };
        private sealed class PlayerSlot { public string Id; public Text Name, State; public Button Ready, Join; public Image Accent; }
        private sealed class HudSlot { public Text Name, Score, Combo, Grade; public Image Accent; }
        private sealed class SongRow { public GameObject Root; public Button Button; public Text Title, Subtitle, Number, Selected; public Image Accent; public ArcadeGraphic Art; public int Index; }
        private sealed class ResultRow { public GameObject Root; public Text Rank, Player, Score, Accuracy, Combo, Counts; public Image Accent; }
        private sealed class Poster { public ArcadeGraphic Art; public Text Title, Index; }
        private sealed class NoteVisual { public RectTransform Root, Head; public ArcadeGraphic Icon, Tail; }
        private sealed class LaneVisual { public RectTransform Root, Target; public Text Name, Grade, Combo; public Image TargetFill; }

        private void Awake() { app = AppBootstrap.Ensure(); Build(); }
        private void OnEnable() { if (app == null) app = AppBootstrap.Ensure(); app.Updated += Refresh; Refresh(); }
        private void OnDisable() { if (app != null) app.Updated -= Refresh; }
        private void Update()
        {
            if (!built || app == null) return;
            if (Input.GetKeyDown(KeyCode.F2)) ToggleTools();
            if (Input.GetKeyDown(KeyCode.Escape) && !toolsPanel.activeSelf)
            {
                if (app.Flow.State == GameState.Playing) app.Send(CommandType.Pause);
                else if (app.Flow.State == GameState.Pause) app.Send(CommandType.Resume);
            }
            if (ambient != null) ambient.transform.localRotation = Quaternion.Euler(0, 0, -12 + Mathf.Sin(Time.unscaledTime * .18f) * 2);
            if (app.Flow.State == GameState.Ready) RefreshCountdown();
            if (app.Rhythm != null && (app.Flow.State == GameState.Playing || app.Flow.State == GameState.Pause))
            {
                DrawNotes();
                if (Time.unscaledTime >= nextHud) { nextHud = Time.unscaledTime + .033f; RefreshHud(); }
            }
        }
        private static RectTransform Box(string id, Transform parent, float x, float y, float w, float h, Color? fill = null)
            => UiFactory.Place(UiFactory.Box(id, parent, fill), x, y, w, h);
        private static Text L(string id, Transform parent, string value, float x, float y, float w, float h,
            int size = 20, Color? color = null, bool display = false, TextAnchor alignment = TextAnchor.MiddleLeft)
            => UiFactory.Label(id, parent, value, x, y, w, h, size, color, display, alignment);
        private static Button B(string id, Transform parent, string title, float x, float y, float w, float h, System.Action action, bool primary = false)
            => UiFactory.Action(id, parent, title, x, y, w, h, action, primary);
        private static ArcadeGraphic Graphic(string id, Transform parent, ArcadeShape shape, float x, float y, float w, float h, Color? accent = null, int variant = 0)
        {
            var rt = Box(id, parent, x, y, w, h);
            var graphic = rt.gameObject.AddComponent<ArcadeGraphic>(); graphic.Shape = shape;
            graphic.Accent = accent ?? UiFactory.Accent; graphic.Variant = variant; graphic.raycastTarget = false; return graphic;
        }
        private static void Rule(Transform parent, float x, float y, float w, Color? color = null)
        { var line = Box("Rule", parent, x, y, w, 1, color ?? UiFactory.Line); line.GetComponent<Image>().raycastTarget = false; }
        private static void Pill(Transform parent, string text, float x, float y, float w, Color color)
        {
            var rt = Box("Pill", parent, x, y, w, 28, new Color(color.r, color.g, color.b, .10f));
            L("PillText", rt, text, 8, 0, w - 16, 28, 13, color, false, TextAnchor.MiddleCenter);
        }
        private RectTransform Page(GameState state)
        {
            var page = Box(state + "Page", stage, 56, 118, 1488, 708); pages.Add(state, page.gameObject); return page;
        }
        private void AddPoster(string id, Transform parent, float x, float y, float width, float height)
        {
            var art = Graphic(id, parent, ArcadeShape.Poster, x, y, width, height);
            float scale = width / 432;
            var title = L("CoverTitle", art.transform, "PULSE", 22 * scale, height * .65f, width - 44 * scale, height * .22f,
                Mathf.RoundToInt(68 * scale), UiFactory.Ink, true);
            title.resizeTextForBestFit = true; title.resizeTextMinSize = 18; title.resizeTextMaxSize = Mathf.RoundToInt(68 * scale);
            var index = L("CoverIndex", art.transform, "MB / ORIGINAL 01", 22 * scale, 14 * scale, width - 44 * scale, 24 * scale,
                Mathf.Max(10, Mathf.RoundToInt(12 * scale)), UiFactory.Ink, true);
            L("CoverEdition", art.transform, "MOTIONBEAT / SOUND IN MOTION", 22 * scale, height * .9f, width - 44 * scale, height * .07f,
                Mathf.Max(9, Mathf.RoundToInt(11 * scale)), UiFactory.Ink, true);
            posters.Add(new Poster { Art = art, Title = title, Index = index });
        }
        private void Build()
        {
            var canvasRoot = UiFactory.Box("MotionBeat Canvas", transform, UiFactory.Background);
            var canvas = canvasRoot.gameObject.AddComponent<Canvas>(); canvas.renderMode = RenderMode.ScreenSpaceOverlay;
            var scaler = canvasRoot.gameObject.AddComponent<CanvasScaler>(); scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
            scaler.referenceResolution = new Vector2(1600, 900); scaler.screenMatchMode = CanvasScaler.ScreenMatchMode.Expand;
            canvasRoot.gameObject.AddComponent<GraphicRaycaster>();
            if (FindObjectOfType<EventSystem>() == null) new GameObject("EventSystem", typeof(EventSystem), typeof(StandaloneInputModule));
            FindObjectOfType<EventSystem>().sendNavigationEvents = false;
            var background = UiFactory.Box("StageBackground", canvasRoot); UiFactory.Stretch(background);
            var bg = background.gameObject.AddComponent<ArcadeGraphic>(); bg.Shape = ArcadeShape.Backdrop; bg.raycastTarget = false;
            stage = UiFactory.Box("ArcadeStage", canvasRoot); stage.anchorMin = stage.anchorMax = new Vector2(.5f, .5f);
            stage.pivot = new Vector2(.5f, .5f); stage.sizeDelta = new Vector2(1600, 900);
            BuildHeader(); BuildIdle(); BuildLobby(); BuildReady(); BuildPlaying(); BuildResult(); BuildError(); BuildFooter(); BuildPause(); BuildTools();
            built = true;
        }
        private void RefreshCountdown()
        {
            int seconds = Mathf.Max(1, Mathf.CeilToInt(app.CountdownRemaining)); countdown.text = seconds.ToString("D2");
            float part = app.CountdownRemaining - Mathf.Floor(app.CountdownRemaining);
            countdown.transform.localScale = Vector3.one * (1 + Mathf.Pow(part, 6) * .035f);
            readySong.text = app.Songs.Chart?.Title ?? "准备中";
            readyPlayers.text = app.Flow.Snapshot().Participants.Count.ToString("D2") + " PLAYERS LOCKED / 参赛名单已锁定";
        }
        public void ToggleTools()
        {
            bool opening = !toolsPanel.activeSelf;
            if (opening && app.Flow.State == GameState.Playing) app.Send(CommandType.Pause);
            toolsPanel.SetActive(opening); if (opening) RefreshTools();
        }
        private void SelectIndex(int index)
        { if (index != app.Songs.SelectedIndex && !app.Songs.Loading) app.SelectSong(index - app.Songs.SelectedIndex); }

        public void Refresh()
        {
            if (!built || app == null) return;
            var snapshot = app.Flow.Snapshot(); var room = app.Room.GetSnapshot();
            foreach (var page in pages) page.Value.SetActive(page.Key == snapshot.State || (page.Key == GameState.Playing && snapshot.State == GameState.Pause));
            pausePanel.SetActive(snapshot.State == GameState.Pause);
            if (snapshot.State != lastState) { lastState = snapshot.State; if (snapshot.State == GameState.Error || snapshot.State == GameState.Result) toolsPanel.SetActive(false); }
            navigation.text = snapshot.State == GameState.Idle ? "SOUND IN MOTION" : snapshot.State == GameState.Lobby ? "01 SELECT / 选曲" :
                snapshot.State == GameState.Ready ? "02 GET READY / 准备" : snapshot.State == GameState.Result ? "04 RESULTS / 成绩" :
                snapshot.State == GameState.Error ? "CONNECTION / 连接" : "03 ON STAGE / 演出";
            mode.text = snapshot.State == GameState.Result ? "PRACTICE SESSION / 练习成绩" : "LOCAL / 本地演示";
            RefreshSongs();
            int connected = 0, ready = 0;
            for (int i = 0; i < slots.Count; i++)
            {
                var slot = slots[i]; var p = i < room.Players.Count ? room.Players[i] : null;
                bool online = p != null && p.Connected;
                slot.Id = p?.PlayerId; slot.Name.text = online ? p.DisplayName : "等待加入";
                slot.State.text = online ? (p.Ready ? "READY / 已准备" : "等待准备") : "空闲席位";
                slot.State.color = online && p.Ready ? PlayerColors[i] : UiFactory.Muted;
                slot.Accent.color = online ? PlayerColors[i] : UiFactory.Line;
                slot.Ready.gameObject.SetActive(online); slot.Join.gameObject.SetActive(!online);
                slot.Ready.interactable = online && app.Songs.IsReady;
                slot.Ready.GetComponentInChildren<Text>().text = p != null && p.Ready ? "取消准备" : "准备";
                if (online) { connected++; if (p.Ready) ready++; }
            }
            startButton.interactable = snapshot.State == GameState.Lobby && connected > 0 && ready == connected && app.Songs.IsReady;
            addPlayerButton.interactable = connected < 4;
            readyStatus.text = !app.Songs.IsReady ? app.Songs.Description : ready == connected && connected > 0 ?
                "所有玩家已准备，舞台属于你们。" : ready.ToString("D2") + " / " + connected.ToString("D2") + " 已准备 · 请各位玩家点击准备";
            readyStatus.color = startButton.interactable ? UiFactory.Accent : UiFactory.Muted;
            if (snapshot.State == GameState.Ready) RefreshCountdown();
            foreach (var poster in posters)
            {
                int index = app.Songs.SelectedIndex;
                poster.Art.Variant = index % 2; poster.Art.Accent = index % 2 == 0 ? UiFactory.Accent : UiFactory.Violet; poster.Art.SetVerticesDirty();
                string title = app.Songs.Chart?.Title ?? "MOTION";
                string coverTitle = title.Split(' ')[0].ToUpperInvariant(); if (coverTitle.Length > 10) coverTitle = "MOTION";
                poster.Title.text = coverTitle; poster.Index.text = "MB / TRACK " + (index + 1).ToString("D2");
            }
            inputPlayerLabel.text = "P" + inputPlayer; RefreshHud();
            if (snapshot.State == GameState.Playing || snapshot.State == GameState.Pause) DrawNotes();
            RefreshResult(snapshot);
            errorInfo.text = snapshot.Reason + "\n重新连接后返回选曲，所有玩家需要重新准备。";
            footer.text = snapshot.State == GameState.Playing || snapshot.State == GameState.Pause ?
                "每条轨道对应一位玩家 · 按图示完成动作 · 旋转长音持续至尾部" :
                snapshot.State == GameState.Lobby ? "选择歌曲 → 玩家准备 → 开始演出                                 更换歌曲后需重新准备" :
                "MOTIONBEAT / LOCAL RHYTHM EXPERIENCE                                      本地演示";
            if (toolsPanel.activeSelf) RefreshTools();
        }
        private void RefreshSongs()
        {
            var chart = app.Songs.Chart;
            songTitle.text = chart?.Title ?? (app.Songs.Loading ? "正在载入曲库…" : "没有可用歌曲");
            songDetails.text = chart == null ? app.Songs.Description : chart.Difficulty + " / " + (chart.DurationMs / 1000).ToString("0") + " 秒 · " + chart.Notes.Count + " 个目标";
            previousButton.interactable = nextButton.interactable = reloadButton.interactable = !app.Songs.Loading;
            int first = Mathf.Clamp(app.Songs.SelectedIndex - 1, 0, Mathf.Max(0, app.Songs.Entries.Count - 3));
            for (int i = 0; i < songs.Count; i++)
            {
                var row = songs[i]; row.Index = first + i;
                bool exists = row.Index < app.Songs.Entries.Count; row.Root.SetActive(exists); if (!exists) continue;
                var entry = app.Songs.Entries[row.Index]; bool selected = row.Index == app.Songs.SelectedIndex;
                row.Title.text = selected && chart != null ? chart.Title : entry.Title == "01-pulse" ? "Pulse 起步练习" : entry.Title == "02-orbit" ? "Orbit 节奏练习" : entry.Title;
                row.Subtitle.text = selected && chart != null ? chart.Difficulty + " / " + chart.Notes.Count + " NOTES" : "LOCAL TRACK / 本地曲目";
                row.Number.text = (row.Index + 1).ToString("D2"); row.Selected.text = selected ? "NOW SELECTED / 已选" : "选择 →";
                row.Accent.color = selected ? UiFactory.Accent : UiFactory.Line;
                row.Button.targetGraphic.color = selected ? new Color32(39, 43, 38, 255) : UiFactory.Surface;
                row.Button.interactable = !app.Songs.Loading;
                row.Art.Variant = row.Index % 2; row.Art.Accent = row.Index % 2 == 0 ? UiFactory.Accent : UiFactory.Violet; row.Art.SetVerticesDirty();
            }
        }
        private void RefreshTools()
        {
            practiceToggleButton.GetComponentInChildren<Text>().text = practiceControls.activeSelf ? "收起模拟动作按钮" : "显示模拟动作按钮";
            toolStatus.text = "状态 " + app.Flow.State + " / 当前操作玩家 P" + inputPlayer + "\n" + app.LastMessage;
            var sb = new StringBuilder(); var events = app.RecentEvents;
            for (int i = Math.Max(0, events.Count - 7); i < events.Count; i++) sb.AppendLine(events[i]); diagnostics.text = sb.ToString();
        }
        private static string TimeString(double ms) { int seconds = (int)Math.Max(0, ms / 1000); return (seconds / 60).ToString("D2") + ":" + (seconds % 60).ToString("D2"); }
        private static int PlayerIndex(string id) { int number; return id != null && id.Length > 1 && int.TryParse(id.Substring(1), out number) ? Mathf.Clamp(number - 1, 0, 3) : 0; }
    }
}
