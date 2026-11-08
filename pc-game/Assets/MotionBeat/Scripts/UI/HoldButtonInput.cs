using System;
using UnityEngine;
using UnityEngine.EventSystems;

namespace MotionBeat.Runtime.UI
{
    public sealed class HoldButtonInput : MonoBehaviour, IPointerDownHandler, IPointerUpHandler, IPointerExitHandler
    {
        public Action<bool> Changed;
        private bool pressed;
        public void OnPointerDown(PointerEventData data)
        {
            if (data.button != PointerEventData.InputButton.Left || pressed) return;
            pressed = true; Changed?.Invoke(true);
        }
        public void OnPointerUp(PointerEventData data) { Release(); }
        public void OnPointerExit(PointerEventData data) { Release(); }
        private void OnDisable() { Release(); }
        private void Release() { if (!pressed) return; pressed = false; Changed?.Invoke(false); }
    }
}
