using System.Collections;
using System.IO;
using MotionBeat.Core;
using MotionBeat.Runtime;
using NUnit.Framework;
using UnityEngine;
using UnityEngine.SceneManagement;
using UnityEngine.TestTools;

namespace MotionBeat.Tests
{
    public sealed class VisualSmokeTests
    {
        [UnityTest]
        public IEnumerator CapturePagesAtReferenceAndSmallResolution()
        {
            Assert.That(SystemInfo.graphicsDeviceType, Is.Not.EqualTo(UnityEngine.Rendering.GraphicsDeviceType.Null),
                "Visual tests require a graphics device; use Run-Unity.ps1 -Task VisualTests.");
            if (AppBootstrap.Instance != null) Object.Destroy(AppBootstrap.Instance.gameObject);
            yield return null;
            yield return SceneManager.LoadSceneAsync("Main");
            yield return null;
            var app = AppBootstrap.Instance;
            while(app.Songs.Loading) yield return null;
            Assert.That(app.Songs.IsReady, Is.True, app.Songs.Description);
            app.Music.Muted = true;
            Capture("01-connection", 1440, 900);
            app.Connect();
            app.AddPlayer(); app.AddPlayer(); app.AddPlayer();
            Capture("02-lobby-four-players", 1440, 900);
            Assert.That(GameObject.Find("ToolsPanel"), Is.Null, "Development drawer must start closed.");
            string initialChart = app.Songs.Chart.ChartId;
            GameObject.Find("SongChoice1").GetComponent<UnityEngine.UI.Button>().onClick.Invoke();
            while(app.Songs.Loading) yield return null;
            Assert.That(app.Songs.Chart.ChartId, Is.Not.EqualTo(initialChart));
            Capture("10-song-orbit", 1600, 900);
            Capture("11-lobby-1280x720", 1280, 720);
            GameObject.Find("SongChoice0").GetComponent<UnityEngine.UI.Button>().onClick.Invoke();
            while(app.Songs.Loading) yield return null;
            foreach (var p in app.Room.GetSnapshot().Players) app.ToggleReady(p.PlayerId);
            Capture("12-lobby-ready", 1600, 900);
            app.Send(CommandType.Start);
            Assert.That(GameObject.Find("Countdown").GetComponent<UnityEngine.UI.Text>().text, Is.Not.Empty);
            Capture("03-ready", 1440, 900);
            app.Send(CommandType.CompletePreparation, CommandSource.System);
            while(app.Music.SongMs < 1500) yield return null;
            app.SubmitAction("P1", ActionCode.LEFT);
            while(app.Music.SongMs < 1570) yield return null;
            app.SubmitAction("P2", ActionCode.LEFT);
            while(app.Music.SongMs < 1640) yield return null;
            app.SubmitAction("P3", ActionCode.LEFT);
            yield return new WaitForSecondsRealtime(.16f);
            Capture("04-playing-four-players", 1440, 900);
            Capture("05-playing-1280x720", 1280, 720);
            Capture("13-playing-1600x900", 1600, 900);
            app.Send(CommandType.Pause);
            Capture("06-pause", 1440, 900);
            app.Send(CommandType.Resume);
            int clockwise=-1,counterclockwise=-1;
            for(int i=0;i<app.Rhythm.Chart.Notes.Count;i++)
            {
                if(app.Rhythm.Chart.Notes[i].Action==ActionCode.CIRCLE_CW)clockwise=i;
                if(app.Rhythm.Chart.Notes[i].Action==ActionCode.CIRCLE_CCW)counterclockwise=i;
            }
            Assert.That(clockwise,Is.GreaterThanOrEqualTo(0));Assert.That(counterclockwise,Is.GreaterThanOrEqualTo(0));
            while(app.Music.SongMs<app.Rhythm.Chart.Notes[clockwise].TargetMs)yield return null;
            app.SetVirtualHold("P1",ActionCode.CIRCLE_CW,true);
            app.SetVirtualHold("P2",ActionCode.CIRCLE_CW,true);
            app.SetVirtualHold("P3",ActionCode.CIRCLE_CW,true);
            yield return new WaitForSecondsRealtime(.18f);
            app.SetVirtualHold("P2",ActionCode.CIRCLE_CW,false);
            app.DisconnectPlayer("P4");
            yield return new WaitForSecondsRealtime(.22f);
            Capture("16-clockwise-player-lanes",1600,900);
            Capture("18-hold-1280x720",1280,720);
            while(app.Music.SongMs<app.Rhythm.Chart.Notes[counterclockwise].TargetMs)yield return null;
            app.SetVirtualHold("P1",ActionCode.CIRCLE_CW,false);
            app.SetVirtualHold("P1",ActionCode.CIRCLE_CCW,true);
            yield return new WaitForSecondsRealtime(.35f);
            Capture("17-counterclockwise-player-lanes",1600,900);
            while(app.Flow.State == GameState.Playing) yield return null;
            Assert.That(app.Flow.State, Is.EqualTo(GameState.Result));
            Capture("07-result", 1440, 900);
            Capture("09-result-1280x720", 1280, 720);
            Capture("14-result-1600x900", 1600, 900);
            app.Send(CommandType.ServiceFault, CommandSource.System, reason: "模拟服务故障");
            Capture("08-error", 1440, 900);
            Object.FindObjectOfType<MotionBeat.Runtime.UI.MainView>().ToggleTools();
            Capture("15-developer-tools", 1600, 900);
            Object.Destroy(app.gameObject);
            yield return null;
        }

        private static void Capture(string name, int width, int height)
        {
            var canvas = Object.FindObjectOfType<Canvas>();
            var camera = Camera.main;
            Assert.That(canvas, Is.Not.Null); Assert.That(camera, Is.Not.Null);
            var target = new RenderTexture(width, height, 24);
            target.antiAliasing = 4;
            var resolved = new RenderTexture(width, height, 0);
            var previousTarget = camera.targetTexture;
            var previousMode = canvas.renderMode;
            var previousCamera = canvas.worldCamera;
            var previousActive = RenderTexture.active;
            Texture2D image = null;
            try
            {
                camera.targetTexture = target;
                canvas.renderMode = RenderMode.ScreenSpaceCamera;
                canvas.worldCamera = camera;
                canvas.planeDistance = 5;
                Canvas.ForceUpdateCanvases();
                Object.FindObjectOfType<MotionBeat.Runtime.UI.MainView>().Refresh();
                Canvas.ForceUpdateCanvases();
                foreach(var text in Object.FindObjectsOfType<UnityEngine.UI.Text>())
                    if(text.gameObject.activeInHierarchy && !string.IsNullOrEmpty(text.text))
                        Assert.That(text.preferredHeight, Is.LessThanOrEqualTo(text.rectTransform.rect.height + 1),
                            "Clipped text: " + text.name);
                camera.Render();
                Graphics.Blit(target, resolved);
                RenderTexture.active = resolved;
                image = new Texture2D(width, height, TextureFormat.RGB24, false);
                image.ReadPixels(new Rect(0, 0, width, height), 0, 0); image.Apply();
                Directory.CreateDirectory("Artifacts/Previews");
                File.WriteAllBytes("Artifacts/Previews/" + name + ".png", image.EncodeToPNG());
                Assert.That(new FileInfo("Artifacts/Previews/" + name + ".png").Length, Is.GreaterThan(5000));
            }
            finally
            {
                camera.targetTexture = previousTarget;
                canvas.renderMode = previousMode; canvas.worldCamera = previousCamera;
                RenderTexture.active = previousActive;
                if (image != null) Object.DestroyImmediate(image);
                target.Release(); Object.DestroyImmediate(target);
                resolved.Release(); Object.DestroyImmediate(resolved);
            }
        }
    }
}
