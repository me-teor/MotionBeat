using System.Collections;
using System.IO;
using System.Collections.Generic;
using MotionBeat.Core;
using MotionBeat.Runtime;
using MotionBeat.Runtime.UI;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;
using UnityEngine.UI;
using UnityEngine.EventSystems;
namespace MotionBeat.Tests
{
    public sealed class WorkflowPlayTests
    {
        [UnitySetUp] public IEnumerator LoadMain()
        {
            if(AppBootstrap.Instance!=null) Object.Destroy(AppBootstrap.Instance.gameObject);
            yield return null; yield return SceneManager.LoadSceneAsync("Main");yield return null;
            var app=AppBootstrap.Instance;float until=Time.realtimeSinceStartup+10;
            while(app.Songs.Loading && Time.realtimeSinceStartup<until)yield return null;
            Assert.That(app.Songs.IsReady,Is.True,app.Songs.Description);app.Music.Muted=true;
        }
        [UnityTearDown] public IEnumerator Cleanup() { if(AppBootstrap.Instance!=null)Object.Destroy(AppBootstrap.Instance.gameObject);yield return null; }
        private static void Start(AppBootstrap app,int players=1)
        {
            app.Connect();for(int i=1;i<players;i++)app.AddPlayer();foreach(var p in app.Room.GetSnapshot().Players)app.ToggleReady(p.PlayerId);
            Click("StartButton");Assert.That(app.Flow.State,Is.EqualTo(GameState.Ready));
        }
        private static IEnumerator UntilSong(AppBootstrap app,double ms)
        {
            float until=Time.realtimeSinceStartup+20;
            while(app.Music.SongMs<ms && Time.realtimeSinceStartup<until)yield return null;
            Assert.That(app.Music.SongMs,Is.GreaterThanOrEqualTo(ms),"DSP clock failed to progress");
        }
        [UnityTest] public IEnumerator ButtonsPlayRealAudioPauseAndNaturallySettle()
        {
            var app=AppBootstrap.Instance;Start(app);
            yield return new WaitForSecondsRealtime(3.2f);Assert.That(app.Flow.State,Is.EqualTo(GameState.Playing));
            yield return UntilSong(app,500);Assert.That(app.Music.SamplePosition,Is.GreaterThan(0));
            Assert.That(GameObject.Find("NoteTrack").GetComponent<ArcadeGraphic>().LaneCount,Is.EqualTo(1));
            Assert.That(GameObject.Find("PlayerLane_P1"),Is.Not.Null);
            Click("PauseButton");double before=app.Music.SongMs;int sample=app.Music.SamplePosition;
            yield return new WaitForSecondsRealtime(.4f);Assert.That(app.Music.SongMs,Is.EqualTo(before).Within(.1));Assert.That(app.Music.SamplePosition,Is.EqualTo(sample).Within(1024));
            Assert.That(app.SubmitAction("P1",ActionCode.LEFT),Is.EqualTo(GestureDisposition.Paused));
            Click("ResumeButton");yield return UntilSong(app,before+200);Assert.That(app.Flow.PhaseId,Is.EqualTo(2));
            float until=Time.realtimeSinceStartup+18;while(app.Flow.State==GameState.Playing && Time.realtimeSinceStartup<until)yield return null;
            Assert.That(app.Flow.State,Is.EqualTo(GameState.Result));Assert.That(app.Rhythm.Result.Outcome,Is.EqualTo(RoundOutcome.Completed));
            var p=app.Rhythm.Scores()[0];Assert.That(p.Miss,Is.EqualTo(app.Songs.Chart.Notes.Count));Assert.That(p.Score,Is.Zero);
            Click("BackToLobbyButton");Assert.That(app.Flow.State,Is.EqualTo(GameState.Lobby));Assert.That(app.Rhythm,Is.Null);
        }
        [UnityTest] public IEnumerator FourPlayersScoreSeparatelyAndDnfDoesNotStopOthers()
        {
            var app=AppBootstrap.Instance;Start(app,4);app.Send(CommandType.CompletePreparation,CommandSource.System);
            yield return UntilSong(app,1500);Assert.That(app.SubmitAction("P1",ActionCode.LEFT),Is.EqualTo(GestureDisposition.Hit));
            Assert.That(app.SubmitAction("P2",ActionCode.LEFT),Is.EqualTo(GestureDisposition.Hit));
            Assert.That(app.Rhythm.Scores()[0].Score,Is.GreaterThan(0));Assert.That(app.Rhythm.Scores()[2].Score,Is.Zero);
            app.DisconnectPlayer("P1");Assert.That(app.Flow.State,Is.EqualTo(GameState.Playing));Assert.That(app.Rhythm.Scores()[0].Dnf,Is.True);
            app.Send(CommandType.EndRound);Assert.That(app.Rhythm.Result.Outcome,Is.EqualTo(RoundOutcome.Aborted));
            foreach(var rank in app.Rhythm.Result.Rankings)Assert.That(rank.Rank,Is.Null);
        }
        [UnityTest] public IEnumerator SongSelectionResetsReadyAndLoadsDifferentAudio()
        {
            var app=AppBootstrap.Instance;app.Connect();app.ToggleReady("P1");var old=app.Songs.Chart.ChartId;
            Click("NextSongButton");while(app.Songs.Loading)yield return null;
            Assert.That(app.Songs.IsReady,Is.True,app.Songs.Description);Assert.That(app.Songs.Chart.ChartId,Is.Not.EqualTo(old));
            Assert.That(app.Room.GetSnapshot().Find("P1").Ready,Is.False);Assert.That(GameObject.Find("StartButton").GetComponent<Button>().interactable,Is.False);
        }
        [UnityTest] public IEnumerator PauseDuringScheduledPrerollResumesWithoutSkipping()
        {
            var app=AppBootstrap.Instance;Start(app);app.Send(CommandType.CompletePreparation,CommandSource.System);app.Send(CommandType.Pause);
            double before=app.Music.SongMs;Assert.That(before,Is.LessThan(0));yield return new WaitForSecondsRealtime(.3f);
            app.Send(CommandType.Resume);Assert.That(app.Music.SongMs,Is.EqualTo(before).Within(30));yield return UntilSong(app,350);
            Assert.That(app.Music.SamplePosition,Is.GreaterThan(0));
        }
        [UnityTest] public IEnumerator ViewReloadDoesNotDuplicateAppOrCommands()
        {
            var app=AppBootstrap.Instance;app.Connect();
            for(int i=0;i<3;i++){yield return SceneManager.LoadSceneAsync("Main");yield return null;Assert.That(Object.FindObjectsOfType<AppBootstrap>().Length,Is.EqualTo(1));Assert.That(Object.FindObjectsOfType<MainView>().Length,Is.EqualTo(1));}
            Click("PlayerReadyButton");Click("StartButton");Click("ToolsButton");Click("ReplayCommandButton");Click("CloseToolsButton");Assert.That(app.LastAck.IsReplay,Is.True);
            yield return new WaitForSecondsRealtime(3.2f);Assert.That(app.Flow.RoundsStarted,Is.EqualTo(1));
        }
        [UnityTest] public IEnumerator BootstrapLoadsMainAndKeepsSingleApp()
        {
            yield return SceneManager.LoadSceneAsync("Bootstrap");for(int i=0;i<30 && SceneManager.GetActiveScene().name!="Main";i++)yield return null;
            Assert.That(SceneManager.GetActiveScene().name,Is.EqualTo("Main"));Assert.That(Object.FindObjectsOfType<AppBootstrap>().Length,Is.EqualTo(1));
        }
        [UnityTest] public IEnumerator InvalidResourcesNeverBecomeReady()
        {
            string folder=Path.GetFullPath("Artifacts/InvalidSongs/Test");Directory.CreateDirectory(folder);
            string original=Path.Combine(Application.streamingAssetsPath,"Songs/01-pulse");
            File.Copy(Path.Combine(original,"music.wav"),Path.Combine(folder,"music.wav"),true);
            var good=File.ReadAllText(Path.Combine(original,"chart.json"));var library=new SongLibrary();
            foreach(string json in new[]{good.Replace("\"audioHash\": \"","\"audioHash\": \"bad"),good.Replace("\"LEFT\"","\"FLY\""),good.Replace("\"schemaVersion\": 1","\"schemaVersion\": 2"),good.Replace("music.wav","missing.wav")})
            {
                File.WriteAllText(Path.Combine(folder,"chart.json"),json);yield return library.Reload(Path.GetDirectoryName(folder));
                Assert.That(library.IsReady,Is.False);Assert.That(library.Error,Is.Not.Empty);
            }
            library.Dispose();
        }
        [Test] public void KeyboardKeepsWasdAndUsesQeWithoutConflicts()
        {
            Assert.That(PracticeKeyboard.Rotations[0,0],Is.EqualTo(KeyCode.Q));
            Assert.That(PracticeKeyboard.Rotations[0,1],Is.EqualTo(KeyCode.E));
            Assert.That(PracticeKeyboard.Taps[1,0],Is.EqualTo(KeyCode.A));
            Assert.That(PracticeKeyboard.Taps[1,1],Is.EqualTo(KeyCode.W));
            Assert.That(PracticeKeyboard.Taps[1,2],Is.EqualTo(KeyCode.S));
            Assert.That(PracticeKeyboard.Taps[1,3],Is.EqualTo(KeyCode.D));
            var keys=new HashSet<KeyCode>();
            for(int p=0;p<4;p++)
            {
                for(int a=0;a<4;a++) Assert.That(keys.Add(PracticeKeyboard.Taps[p,a]),Is.True);
                for(int a=0;a<2;a++) Assert.That(keys.Add(PracticeKeyboard.Rotations[p,a]),Is.True);
            }
            Assert.That(keys.Count,Is.EqualTo(24));
        }
        [UnityTest] public IEnumerator PlayerLanesFollowLockedPlayersAndDoNotReuseDnfLane()
        {
            var app=AppBootstrap.Instance;Start(app,2);app.Send(CommandType.CompletePreparation,CommandSource.System);yield return null;
            Assert.That(GameObject.Find("NoteTrack").GetComponent<ArcadeGraphic>().LaneCount,Is.EqualTo(2));
            Assert.That(GameObject.Find("PlayerLane_P1"),Is.Not.Null);Assert.That(GameObject.Find("PlayerLane_P2"),Is.Not.Null);
            Assert.That(GameObject.Find("PracticeControls"),Is.Null,"Manual input controls should be hidden by default.");
            Assert.That(GameObject.Find("LaneKey"),Is.Null);
            Assert.That(GameObject.Find("RotationKey"),Is.Null);
            var p1=GameObject.Find("Note_P1_n001").transform.Find("NoteHead").GetComponent<RectTransform>();
            var p2=GameObject.Find("Note_P2_n001").transform.Find("NoteHead").GetComponent<RectTransform>();
            Assert.That(p1.anchoredPosition.x,Is.LessThan(p2.anchoredPosition.x));
            app.DisconnectPlayer("P1");app.AddPlayer();yield return null;
            Assert.That(GameObject.Find("Note_P1_n001"),Is.Null);
            Assert.That(GameObject.Find("PlayerLane_P1"),Is.Not.Null);
            Assert.That(GameObject.Find("PlayerLane_P3"),Is.Null);
            Assert.That(app.Rhythm.PlayerIds.Count,Is.EqualTo(2));
        }
        [UnityTest] public IEnumerator RotationPointerHoldPauseResumeAndPlayerIsolation()
        {
            var app=AppBootstrap.Instance;Start(app,2);app.Send(CommandType.CompletePreparation,CommandSource.System);
            Click("ToolsButton");Assert.That(app.Flow.State,Is.EqualTo(GameState.Pause));
            Click("TogglePracticeControlsButton");Click("CloseToolsButton");Click("ResumeButton");
            int index=-1;for(int i=0;i<app.Rhythm.Chart.Notes.Count;i++)if(app.Rhythm.Chart.Notes[i].Action==ActionCode.CIRCLE_CW){index=i;break;}
            Assert.That(index,Is.GreaterThanOrEqualTo(0));var note=app.Rhythm.Chart.Notes[index];
            yield return UntilSong(app,note.TargetMs);
            var button=GameObject.Find("ClockwiseHoldButton");
            var pointer=new PointerEventData(EventSystem.current){button=PointerEventData.InputButton.Left};
            ExecuteEvents.Execute(button,pointer,ExecuteEvents.pointerDownHandler);
            app.SetVirtualHold("P2",ActionCode.CIRCLE_CW,true);
            Assert.That(app.Rhythm.NoteState("P1",index),Is.EqualTo(NotePlayState.Holding));
            Assert.That(app.Rhythm.NoteState("P2",index),Is.EqualTo(NotePlayState.Holding));
            yield return UntilSong(app,note.TargetMs+200);
            app.SetVirtualHold("P2",ActionCode.CIRCLE_CW,false);
            Assert.That(app.Rhythm.NoteState("P2",index),Is.EqualTo(NotePlayState.Miss));
            app.Send(CommandType.Pause);double paused=app.Music.SongMs;
            ExecuteEvents.Execute(button,pointer,ExecuteEvents.pointerUpHandler);
            yield return new WaitForSecondsRealtime(.25f);
            Assert.That(app.Music.SongMs,Is.EqualTo(paused).Within(.1));
            app.Send(CommandType.Resume);
            ExecuteEvents.Execute(button,pointer,ExecuteEvents.pointerDownHandler);
            yield return UntilSong(app,note.EndMs+50);
            Assert.That(app.Rhythm.NoteState("P1",index),Is.EqualTo(NotePlayState.Hit));
            Assert.That(app.Rhythm.Scores()[0].Score,Is.EqualTo(1000));
            Assert.That(app.Rhythm.Scores()[1].Score,Is.Zero);
            ExecuteEvents.Execute(button,pointer,ExecuteEvents.pointerUpHandler);
        }
        private static void Click(string name)
        {
            foreach(var b in Object.FindObjectsOfType<Button>())if(b.name==name && b.gameObject.activeInHierarchy && b.interactable){b.onClick.Invoke();return;}
            Assert.Fail("Active button not found: "+name);
        }
    }
}
