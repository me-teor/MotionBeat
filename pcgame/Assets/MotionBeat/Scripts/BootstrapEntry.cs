using System.Collections;
using UnityEngine;
using UnityEngine.SceneManagement;

namespace MotionBeat.Runtime
{
    public sealed class BootstrapEntry : MonoBehaviour
    {
        private IEnumerator Start()
        {
            AppBootstrap.Ensure();
            yield return SceneManager.LoadSceneAsync("Main");
        }
    }
}
