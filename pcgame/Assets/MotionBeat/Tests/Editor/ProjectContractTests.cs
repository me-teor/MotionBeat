using System.IO;
using MotionBeat.Core;
using MotionBeat.Editor;
using MotionBeat.Runtime;
using MotionBeat.Runtime.UI;
using NUnit.Framework;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;

namespace MotionBeat.Tests
{
    public sealed class ProjectContractTests
    {
        [Test]
        public void BuildScenesArePresentInCorrectOrder()
        {
            Assert.That(EditorBuildSettings.scenes.Length, Is.EqualTo(2));
            Assert.That(EditorBuildSettings.scenes[0].path, Is.EqualTo(ProjectSetup.BootstrapScene));
            Assert.That(EditorBuildSettings.scenes[1].path, Is.EqualTo(ProjectSetup.MainScene));
            Assert.That(File.Exists(ProjectSetup.BootstrapScene));
            Assert.That(File.Exists(ProjectSetup.MainScene));
        }

        [Test]
        public void BootstrapSceneHasExactlyOneEntry()
        {
            EditorSceneManager.OpenScene(ProjectSetup.BootstrapScene);
            Assert.That(Object.FindObjectsOfType<BootstrapEntry>().Length, Is.EqualTo(1));
        }

        [Test]
        public void MainSceneHasExactlyOneView()
        {
            EditorSceneManager.OpenScene(ProjectSetup.MainScene);
            Assert.That(Object.FindObjectsOfType<MainView>().Length, Is.EqualTo(1));
        }

        [Test]
        public void SampleChartHasUniqueOrderedKnownActions()
        {
            var json = File.ReadAllText("Samples/Contracts/chart.sample.json");
            var chart = JsonUtility.FromJson<ChartSample>(json);
            Assert.That(chart.schemaVersion, Is.EqualTo(1));
            Assert.That(chart.notes, Has.Length.EqualTo(3));
            var ids = new System.Collections.Generic.HashSet<string>();
            int previous = -1;
            foreach (var note in chart.notes)
            {
                Assert.That(ids.Add(note.noteId));
                Assert.That(note.timeMs, Is.GreaterThan(previous)); previous = note.timeMs;
                Assert.That(System.Enum.TryParse<ActionCode>(note.action, out _));
            }
        }

        [Test]
        public void ImuSampleUsesDeclaredIdentityAndUnits()
        {
            var frame = JsonUtility.FromJson<ImuFrame>(File.ReadAllText("Samples/Contracts/imu-frame.sample.json"));
            Assert.That(frame.protocolVersion, Is.EqualTo(1));
            Assert.That(frame.playerId, Is.EqualTo("P1"));
            Assert.That(frame.deviceId, Is.EqualTo("MOCK-001"));
            Assert.That(frame.sampleTimeMs, Is.GreaterThan(0));
            Assert.That(frame.ay, Is.EqualTo(9.80665).Within(0.00001));
        }
    }
}
