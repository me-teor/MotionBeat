using System;
using System.IO;
using MotionBeat.Runtime;
using MotionBeat.Runtime.UI;
using UnityEditor;
using UnityEditor.SceneManagement;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace MotionBeat.Editor
{
    public static class ProjectSetup
    {
        public const string BootstrapScene = "Assets/MotionBeat/Scenes/Bootstrap.unity";
        public const string MainScene = "Assets/MotionBeat/Scenes/Main.unity";

        [MenuItem("MotionBeat/生成或检查基础场景")]
        public static void Generate()
        {
            Directory.CreateDirectory("Assets/MotionBeat/Scenes");
            Directory.CreateDirectory("Assets/MotionBeat/Prefabs");
            AssetDatabase.Refresh();
            // Existing scene edits are never overwritten by rerunning this menu.
            if (!File.Exists(BootstrapScene))
            {
                var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                new GameObject("BootstrapEntry").AddComponent<BootstrapEntry>();
                EditorSceneManager.SaveScene(scene, BootstrapScene);
            }
            if (!File.Exists(MainScene))
            {
                var scene = EditorSceneManager.NewScene(NewSceneSetup.EmptyScene, NewSceneMode.Single);
                var camera = new GameObject("Main Camera").AddComponent<Camera>();
                camera.clearFlags = CameraClearFlags.SolidColor;
                camera.backgroundColor = UiFactory.Background;
                camera.orthographic = true;
                camera.gameObject.AddComponent<AudioListener>();
                new GameObject("MainView").AddComponent<MainView>();
                EditorSceneManager.SaveScene(scene, MainScene);
            }
            EditorBuildSettings.scenes = new[]
            {
                new EditorBuildSettingsScene(BootstrapScene, true),
                new EditorBuildSettingsScene(MainScene, true)
            };
            PlayerSettings.companyName = "MotionBeat";
            PlayerSettings.productName = "MotionBeat PC Prototype";
            PlayerSettings.bundleVersion = "0.4.1";
            PlayerSettings.defaultScreenWidth = 1600;
            PlayerSettings.defaultScreenHeight = 900;
            PlayerSettings.fullScreenMode = FullScreenMode.Windowed;
            PlayerSettings.runInBackground = true;
            QualitySettings.antiAliasing = 4;
            PlayerSettings.SetScriptingBackend(UnityEditor.Build.NamedBuildTarget.Standalone, ScriptingImplementation.Mono2x);
            EditorSettings.serializationMode = SerializationMode.ForceText;
            EditorSettings.enterPlayModeOptionsEnabled = false;
            AssetDatabase.SaveAssets();
            EditorSceneManager.OpenScene(BootstrapScene);
            Directory.CreateDirectory("Artifacts");
            File.WriteAllText("Artifacts/setup-result.json", "{\"success\":true,\"unity\":\"" + Application.unityVersion +
                "\",\"scenes\":[\"Bootstrap\",\"Main\"],\"mode\":\"KeyboardPractice\",\"stage\":\"1-7\"}");
            Debug.Log("MOTIONBEAT_SETUP_OK " + Application.unityVersion);
        }

        [MenuItem("MotionBeat/构建 Windows 节奏游戏")]
        public static void BuildWindows()
        {
            Generate();
            var report = BuildPipeline.BuildPlayer(new BuildPlayerOptions
            {
                scenes = new[] { BootstrapScene, MainScene },
                locationPathName = "Builds/Windows/MotionBeatPC.exe",
                target = BuildTarget.StandaloneWindows64,
                options = BuildOptions.Development
            });
            if (report.summary.result != UnityEditor.Build.Reporting.BuildResult.Succeeded)
                throw new InvalidOperationException("Windows build failed: " + report.summary.result);
            Debug.Log("MOTIONBEAT_BUILD_OK " + report.summary.totalSize);
        }
    }
}
