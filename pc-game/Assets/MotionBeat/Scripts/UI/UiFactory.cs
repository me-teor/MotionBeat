using System;
using UnityEngine;
using UnityEngine.UI;

namespace MotionBeat.Runtime.UI
{
    public static class UiFactory
    {
        public static readonly Color Background = new Color32(10, 11, 18, 255);
        public static readonly Color Surface = new Color32(24, 25, 38, 255);
        public static readonly Color Accent = new Color32(221, 255, 90, 255);
        public static readonly Color Violet = new Color32(165, 144, 255, 255);
        public static readonly Color Ink = new Color32(246, 246, 240, 255);
        public static readonly Color Muted = new Color32(149, 151, 169, 255);
        public static readonly Color Line = new Color32(51, 52, 69, 255);
        private static Font font;
        private static Font displayFont;
        public static Font DisplayFont => displayFont != null ? displayFont :
            (displayFont = UnityEngine.Font.CreateDynamicFontFromOSFont(new[] { "Bahnschrift", "Arial", "Microsoft YaHei" }, 64));

        private static Font Font
        {
            get
            {
                if (font == null)
                    font = UnityEngine.Font.CreateDynamicFontFromOSFont(new[] { "Microsoft YaHei", "SimHei", "Arial" }, 20);
                return font;
            }
        }

        public static RectTransform Box(string name, Transform parent, Color? fill = null)
        {
            var go = new GameObject(name, typeof(RectTransform));
            var rt = go.GetComponent<RectTransform>(); rt.SetParent(parent, false);
            if (fill.HasValue) { var im = go.AddComponent<Image>(); im.color = fill.Value; im.raycastTarget = true; }
            return rt;
        }

        // Fixed design coordinates live in a centered, aspect-preserving 1600 x 900 stage.
        public static RectTransform Place(RectTransform rt, float x, float y, float width, float height)
        {
            rt.anchorMin = rt.anchorMax = new Vector2(0, 1);
            rt.pivot = new Vector2(0, 1); rt.anchoredPosition = new Vector2(x, -y);
            rt.sizeDelta = new Vector2(width, height); return rt;
        }

        public static Text Label(string id, Transform parent, string value, float x, float y, float w, float h,
            int size = 20, Color? color = null, bool display = false, TextAnchor alignment = TextAnchor.MiddleLeft)
        {
            var text = Text(id, parent, value, size, color, h, display ? FontStyle.Bold : FontStyle.Normal);
            Place(text.rectTransform, x, y, w, h);
            if (display) text.font = DisplayFont;
            text.alignment = alignment;
            return text;
        }

        public static Button Action(string id, Transform parent, string title, float x, float y, float w, float h,
            System.Action clicked, bool primary = false)
        {
            var rt = Place(Box(id, parent, primary ? Accent : new Color32(37, 39, 55, 255)), x, y, w, h);
            var button = rt.gameObject.AddComponent<Button>();
            button.targetGraphic = rt.GetComponent<Image>();
            button.navigation = new Navigation { mode = Navigation.Mode.None };
            var colors = button.colors;
            colors.highlightedColor = new Color(1, 1, 1, 1);
            colors.pressedColor = new Color(.72f, .72f, .72f, 1);
            colors.disabledColor = new Color(.45f, .45f, .45f, .6f); button.colors = colors;
            var label = Text("Label", rt, title, 18, primary ? Background : Ink, h, FontStyle.Bold);
            label.alignment = TextAnchor.MiddleCenter; Stretch(label.rectTransform, 8, 8, 2, 2);
            button.onClick.AddListener(() => clicked());
            rt.gameObject.AddComponent<ArcadeButtonMotion>();
            return button;
        }

        public static void Stretch(RectTransform rt, float left = 0, float right = 0, float top = 0, float bottom = 0)
        {
            rt.anchorMin = Vector2.zero; rt.anchorMax = Vector2.one;
            rt.offsetMin = new Vector2(left, bottom); rt.offsetMax = new Vector2(-right, -top);
        }

        public static Text Text(string name, Transform parent, string value, int size = 20, Color? color = null,
            float height = 38, FontStyle style = FontStyle.Normal)
        {
            var rt = Box(name, parent);
            var text = rt.gameObject.AddComponent<Text>(); text.font = Font; text.text = value;
            text.fontSize = size; text.color = color ?? Ink; text.fontStyle = style;
            text.alignment = TextAnchor.MiddleLeft; text.horizontalOverflow = HorizontalWrapMode.Wrap;
            text.verticalOverflow = VerticalWrapMode.Truncate; text.raycastTarget = false;
            var layout = rt.gameObject.AddComponent<LayoutElement>(); layout.minHeight = height; layout.preferredHeight = height;
            return text;
        }

        public static Button Button(string id, Transform parent, string title, Action clicked, float width = 160, bool primary = false)
        {
            var rt = Box(id, parent, primary ? Accent : new Color32(44, 64, 88, 255));
            var button = rt.gameObject.AddComponent<Button>();
            var colors = button.colors;
            colors.highlightedColor = new Color(0.85f, 1f, 1f); colors.pressedColor = new Color(0.65f, 0.8f, 0.85f);
            colors.disabledColor = new Color(0.5f, 0.5f, 0.5f, 0.45f); button.colors = colors;
            var label = Text("Label", rt, title, 17, primary ? Background : Ink, 42, FontStyle.Bold);
            label.alignment = TextAnchor.MiddleCenter; Stretch(label.rectTransform, 6, 6);
            var element = rt.gameObject.AddComponent<LayoutElement>();
            element.minWidth = width; element.preferredWidth = width; element.minHeight = 42; element.preferredHeight = 42;
            button.onClick.AddListener(() => clicked()); return button;
        }

        public static HorizontalLayoutGroup Row(string name, Transform parent, float height = 48)
        {
            var rt = Box(name, parent); var row = rt.gameObject.AddComponent<HorizontalLayoutGroup>();
            row.spacing = 10; row.childAlignment = TextAnchor.MiddleLeft;
            row.childControlWidth = true; row.childControlHeight = true;
            row.childForceExpandWidth = false; row.childForceExpandHeight = false;
            var e = rt.gameObject.AddComponent<LayoutElement>(); e.preferredHeight = height; e.minHeight = height;
            return row;
        }

        public static VerticalLayoutGroup Column(string name, Transform parent, bool panel = false)
        {
            var rt = Box(name, parent, panel ? Surface : (Color?)null);
            var column = rt.gameObject.AddComponent<VerticalLayoutGroup>(); column.spacing = 8;
            column.childControlWidth = true; column.childControlHeight = true;
            column.childForceExpandWidth = true; column.childForceExpandHeight = false;
            if (panel) column.padding = new RectOffset(18, 18, 14, 14);
            return column;
        }
    }
}
