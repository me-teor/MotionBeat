using UnityEngine;
using UnityEngine.UI;

namespace MotionBeat.Runtime.UI
{
    public enum ArcadeShape { Backdrop, Poster, Track, Arrow, Orbit, Slant, Wave, Rotation, HoldTrail }

    /// <summary>Original resolution-independent UI artwork. No borrowed game images or textures.</summary>
    [RequireComponent(typeof(CanvasRenderer))]
    public sealed class ArcadeGraphic : MaskableGraphic
    {
        public ArcadeShape Shape;
        public int Variant;
        public Color Accent = UiFactory.Accent;
        public float Pulse;
        public int LaneCount = 4;
        public Color[] LaneColors;
        public Vector2 HoldHead, HoldTail;
        public float HeadWidth, TailWidth;
        protected override void OnPopulateMesh(VertexHelper vh)
        {
            vh.Clear(); Rect r = rectTransform.rect;
            if (Shape == ArcadeShape.Arrow) { Arrow(vh, r, Variant, color); return; }
            if (Shape == ArcadeShape.Rotation) { Rotation(vh, r); return; }
            if (Shape == ArcadeShape.HoldTrail)
            {
                Vector2 a = HoldHead + Vector2.left * HeadWidth / 2, b = HoldHead + Vector2.right * HeadWidth / 2;
                Vector2 c = HoldTail + Vector2.right * TailWidth / 2, d = HoldTail + Vector2.left * TailWidth / 2;
                Quad(vh, a, b, c, d, Alpha(Accent, .40f), Alpha(Accent, .14f));
                Line(vh, a, d, 1.5f, Alpha(Accent, .75f)); Line(vh, b, c, 1.5f, Alpha(Accent, .75f));
                Line(vh, d, c, 4, Accent);
                for (int i = 1; i < 9; i++)
                {
                    float t = i / 9f;
                    Vector2 left = Vector2.Lerp(a, d, t), right = Vector2.Lerp(b, c, t);
                    if (Variant == 0) right.y += 8; else left.y += 8;
                    Line(vh, left, right, 2, Alpha(Accent, .23f));
                }
                return;
            }
            if (Shape == ArcadeShape.Slant)
            {
                Quad(vh, new Vector2(r.xMin + 20, r.yMin), new Vector2(r.xMax, r.yMin),
                    new Vector2(r.xMax - 20, r.yMax), new Vector2(r.xMin, r.yMax), color, color); return;
            }
            if (Shape == ArcadeShape.Track) { Track(vh, r); return; }
            if (Shape == ArcadeShape.Wave)
            {
                for (int i = 0; i < 70; i++)
                {
                    float x = r.xMin + r.width * i / 70;
                    float h = r.height * (.12f + .75f * Mathf.Abs(Mathf.Sin(i * 1.73f) * Mathf.Cos(i * .41f)));
                    RectFill(vh, new Rect(x, r.center.y - h / 2, r.width / 110, h), Alpha(Accent, i < 48 ? .8f : .22f));
                }
                return;
            }
            if (Shape == ArcadeShape.Backdrop)
            {
                Gradient(vh, r, new Color32(10, 11, 18, 255), new Color32(23, 20, 37, 255));
                for (int i = 0; i < 22; i++)
                {
                    float x = r.xMin + r.width * i / 16;
                    Line(vh, new Vector2(x, r.yMin), new Vector2(x + r.height * .6f, r.yMax), 1.1f, Alpha(UiFactory.Violet, .012f));
                }
                Ring(vh, new Vector2(r.xMax - 200, r.yMax - 240), r.width * .36f, r.width * .36f, 1.5f, .3f, 5.6f, Alpha(UiFactory.Violet, .025f));
                return;
            }
            bool poster = Shape == ArcadeShape.Poster;
            if (poster) Gradient(vh, r, new Color32(25, 26, 43, 255), Variant == 0 ? new Color32(66, 58, 91, 255) : new Color32(42, 39, 82, 255));
            Vector2 center = r.center + new Vector2(r.width * .06f, r.height * .07f);
            float unit = Mathf.Min(r.width, r.height);
            for (int i = 0; i < 19; i++)
            {
                float radius = unit * (.12f + i * .018f);
                Color c = Color.Lerp(Accent, UiFactory.Violet, i / 18f);
                c.a = poster ? .9f - i * .026f : .65f - i * .02f;
                Ring(vh, center, radius, radius * (.66f + .12f * Mathf.Sin(i * .15f)),
                    unit * .003f, -.1f + i * .055f, 5.5f + i * .055f, c);
            }
            Ring(vh, center, unit * .43f, unit * .43f, 1, 0, Mathf.PI * 2, Alpha(Accent, .22f));
            for (int i = 0; i < 36; i++)
            {
                float angle = i * Mathf.PI * 2 / 36;
                Vector2 direction = new Vector2(Mathf.Cos(angle), Mathf.Sin(angle));
                Line(vh, center + direction * unit * .448f, center + direction * unit * (i % 3 == 0 ? .464f : .456f), 1, Alpha(Accent, .45f));
            }
            if (poster)
            {
                for (int i = 0; i < 20; i++)
                {
                    float x = r.xMin + r.width * i / 19;
                    Line(vh, new Vector2(x, r.yMin), new Vector2(x, r.yMin + r.height * .1f), .7f, Alpha(Accent, .2f));
                }
                Line(vh, new Vector2(r.xMin, r.yMin + r.height * .21f), new Vector2(r.xMax, r.yMin + r.height * .21f), 1, Alpha(Accent, .4f));
                RectFill(vh, new Rect(r.xMax - 20, r.yMax - 20, 5, 5), Accent);
            }
        }
        private void Track(VertexHelper vh, Rect r)
        {
            Gradient(vh, r, new Color32(20, 21, 34, 255), new Color32(11, 12, 21, 255));
            int count = Mathf.Clamp(LaneCount, 1, 4);
            for (int i = 0; i < count; i++)
            {
                float top0 = r.xMin + r.width * (.20f + i * .6f / count);
                float top1 = top0 + r.width * .6f / count;
                float bottom0 = r.xMin + r.width * i / count;
                float bottom1 = bottom0 + r.width / count;
                Color laneColor = LaneColors != null && i < LaneColors.Length ? LaneColors[i] : Accent;
                Color c = Alpha(laneColor, .065f);
                Quad(vh, new Vector2(bottom0, r.yMin), new Vector2(bottom1, r.yMin), new Vector2(top1, r.yMax), new Vector2(top0, r.yMax), c, new Color(0, 0, 0, 0));
            }
            for (int i = 0; i <= count; i++)
                Line(vh, new Vector2(r.xMin + r.width * i / count, r.yMin),
                    new Vector2(r.xMin + r.width * (.2f + .6f * i / count), r.yMax), i == 0 || i == count ? 2 : 1, Alpha(UiFactory.Violet, .25f));
            for (int i = 1; i < 10; i++)
            {
                float t = i / 10f, half = r.width * Mathf.Lerp(.5f, .3f, t);
                Line(vh, new Vector2(r.center.x - half, r.yMin + r.height * t), new Vector2(r.center.x + half, r.yMin + r.height * t), 1, Alpha(UiFactory.Violet, .04f));
            }
            float line = r.yMin + 78;
            RectFill(vh, new Rect(r.xMin, line - 8, r.width, 18 + Pulse * 6), Alpha(Accent, .06f + Pulse * .08f));
            Line(vh, new Vector2(r.xMin, line), new Vector2(r.xMax, line), 3, Accent);
            Line(vh, new Vector2(r.xMin, line + 3), new Vector2(r.xMax, line + 3), 1, Alpha(Color.white, .8f));
        }
        private void Rotation(VertexHelper vh, Rect r)
        {
            Vector2 center = r.center; float radius = Mathf.Min(r.width, r.height) * .37f;
            bool clockwise = Variant == 0;
            float begin = clockwise ? 2.5f : .65f, end = clockwise ? -2.5f : 5.65f;
            Ring(vh, center, radius, radius, Mathf.Max(2, radius * .17f), begin, end, color);
            Vector2 tip = center + new Vector2(Mathf.Cos(end), Mathf.Sin(end)) * radius;
            Vector2 tangent = new Vector2(-Mathf.Sin(end), Mathf.Cos(end)) * (clockwise ? -1 : 1);
            Vector2 normal = new Vector2(-tangent.y, tangent.x);
            int start = vh.currentVertCount;
            Add(vh, tip + tangent * radius * .36f, color);
            Add(vh, tip - tangent * radius * .23f + normal * radius * .27f, color);
            Add(vh, tip - tangent * radius * .23f - normal * radius * .27f, color);
            vh.AddTriangle(start, start + 1, start + 2);
        }
        private static void Arrow(VertexHelper vh, Rect r, int direction, Color c)
        {
            // Arrow points up, then rotates into the four action directions.
            Vector2[] points = { new Vector2(-.45f, 0),new Vector2(0,.46f),new Vector2(.45f,0),new Vector2(.22f,-.22f),new Vector2(.13f,-.13f),new Vector2(.13f,-.44f),new Vector2(-.13f,-.44f),new Vector2(-.13f,-.13f),new Vector2(-.22f,-.22f) };
            float angle = direction == 0 ? 90 : direction == 2 ? 180 : direction == 3 ? -90 : 0;
            float rad = angle * Mathf.Deg2Rad; float size = Mathf.Min(r.width, r.height);
            Vector2 center = r.center; int offset = vh.currentVertCount;
            Add(vh, center, c);
            for (int i=0;i<points.Length;i++)
            {
                Vector2 p=points[i]*size;
                Add(vh, center + new Vector2(p.x*Mathf.Cos(rad)-p.y*Mathf.Sin(rad),p.x*Mathf.Sin(rad)+p.y*Mathf.Cos(rad)),c);
            }
            for(int i=0;i<points.Length;i++)vh.AddTriangle(offset,offset+1+i,offset+1+(i+1)%points.Length);
        }
        private static void Gradient(VertexHelper vh, Rect r, Color bottom, Color top) => Quad(vh, new Vector2(r.xMin,r.yMin),new Vector2(r.xMax,r.yMin),new Vector2(r.xMax,r.yMax),new Vector2(r.xMin,r.yMax),bottom,top);
        private static void RectFill(VertexHelper vh, Rect r, Color c) => Gradient(vh,r,c,c);
        private static void Quad(VertexHelper vh, Vector2 a, Vector2 b, Vector2 c, Vector2 d, Color bottom, Color top)
        {
            int i=vh.currentVertCount;Add(vh,a,bottom);Add(vh,b,bottom);Add(vh,c,top);Add(vh,d,top);vh.AddTriangle(i,i+1,i+2);vh.AddTriangle(i+2,i+3,i);
        }
        private static void Line(VertexHelper vh,Vector2 a,Vector2 b,float width,Color c)
        {
            Vector2 n=new Vector2(-(b-a).y,(b-a).x).normalized*width*.5f;
            Quad(vh,a-n,b-n,b+n,a+n,c,c);
        }
        private static void Ring(VertexHelper vh,Vector2 center,float rx,float ry,float width,float begin,float end,Color color)
        {
            const int segments=96;
            Vector2 previous=center+new Vector2(Mathf.Cos(begin)*rx,Mathf.Sin(begin)*ry);
            for(int i=1;i<=segments;i++)
            {
                float angle=Mathf.Lerp(begin,end,i/(float)segments);
                Vector2 current=center+new Vector2(Mathf.Cos(angle)*rx,Mathf.Sin(angle)*ry);
                Line(vh,previous,current,width,color);previous=current;
            }
        }
        private static void Add(VertexHelper vh,Vector2 p,Color color) { var v=UIVertex.simpleVert;v.position=p;v.color=color;v.uv0=Vector2.zero;vh.AddVert(v); }
        private static Color Alpha(Color color,float alpha) { color.a=alpha;return color; }
    }
}
