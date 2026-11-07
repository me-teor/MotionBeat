using MotionBeat.Core;
using UnityEngine;

namespace MotionBeat.Runtime
{
    public static class PracticeKeyboard
    {
        public static readonly KeyCode[,] Taps = {
            { KeyCode.LeftArrow, KeyCode.UpArrow, KeyCode.DownArrow, KeyCode.RightArrow },
            { KeyCode.A, KeyCode.W, KeyCode.S, KeyCode.D },
            { KeyCode.J, KeyCode.I, KeyCode.K, KeyCode.L },
            { KeyCode.Keypad4, KeyCode.Keypad8, KeyCode.Keypad2, KeyCode.Keypad6 } };
        public static readonly KeyCode[,] Rotations = {
            { KeyCode.Q, KeyCode.E }, { KeyCode.R, KeyCode.Y },
            { KeyCode.U, KeyCode.O }, { KeyCode.Keypad7, KeyCode.Keypad9 } };
        public static readonly ActionCode[] TapActions = { ActionCode.LEFT, ActionCode.UP, ActionCode.DOWN, ActionCode.RIGHT };
        public static readonly ActionCode[] RotationActions = { ActionCode.CIRCLE_CW, ActionCode.CIRCLE_CCW };
        public static readonly string[] TapHints = { "方向键", "A W S D", "J I K L", "NUM 4 8 2 6" };
        public static readonly string[] RotationHints = { "Q / E", "R / Y", "U / O", "NUM 7 / 9" };
        public static string RotationKey(int player, bool clockwise) => new[] { "Q", "E", "R", "Y", "U", "O", "7", "9" }[player * 2 + (clockwise ? 0 : 1)];
    }
}
