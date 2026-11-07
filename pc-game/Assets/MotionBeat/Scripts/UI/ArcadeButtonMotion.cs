using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;

namespace MotionBeat.Runtime.UI
{
    public sealed class ArcadeButtonMotion : MonoBehaviour, IPointerEnterHandler, IPointerExitHandler
    {
        private bool hovered;
        private Selectable selectable;
        private void Awake() { selectable = GetComponent<Selectable>(); }
        public void OnPointerEnter(PointerEventData data) { hovered = true; }
        public void OnPointerExit(PointerEventData data) { hovered = false; }
        private void OnDisable() { hovered = false; transform.localScale = Vector3.one; }
        private void Update()
        {
            float target = hovered && selectable != null && selectable.IsInteractable() ? 1.025f : 1;
            transform.localScale = Vector3.Lerp(transform.localScale, Vector3.one * target, 1 - Mathf.Exp(-18 * Time.unscaledDeltaTime));
        }
    }
}
