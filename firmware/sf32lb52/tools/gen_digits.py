#!/usr/bin/env python3
"""把 SF Compact Rounded Bold 的 0-9 转成 4bpp alpha 位图头文件。

    python3 firmware/sf32lb52/tools/gen_digits.py \
        --font "/System/Library/Fonts/SFCompactRounded.ttf" \
        --height 132 --out firmware/sf32lb52/src/mb_digits.h

字形来自 macOS 自带字体，仅用于本项目的非商业演示；换机器时换一个字体路径即可，
输出格式不变。
"""
import argparse

from PIL import Image, ImageDraw, ImageFont

DIGITS = "0123456789"


def render_digit(font, ch, target_h):
    im = Image.new("L", (500, 400), 0)
    ImageDraw.Draw(im).text((60, 60), ch, font=font, fill=255)
    box = im.getbbox()
    if box is None:
        raise SystemExit("字体里画不出 %r" % ch)
    g = im.crop(box)
    if g.height != target_h:
        g = g.resize((max(1, round(g.width * target_h / g.height)), target_h), Image.LANCZOS)
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--font", default="/System/Library/Fonts/SFCompactRounded.ttf")
    ap.add_argument("--variation", default="Bold")
    ap.add_argument("--height", type=int, default=132)
    ap.add_argument("--out", default="firmware/sf32lb52/src/mb_digits.h")
    args = ap.parse_args()

    # 先按大字号量一遍，按最高字形缩放到目标高度
    probe = ImageFont.truetype(args.font, 400)
    if args.variation:
        probe.set_variation_by_name(args.variation)
    tallest = 0
    for ch in DIGITS:
        im = Image.new("L", (600, 600), 0)
        ImageDraw.Draw(im).text((50, 50), ch, font=probe, fill=255)
        tallest = max(tallest, im.getbbox()[3] - im.getbbox()[1])

    size = int(400 * args.height / tallest)
    font = ImageFont.truetype(args.font, size)
    if args.variation:
        font.set_variation_by_name(args.variation)

    glyphs = [render_digit(font, ch, args.height) for ch in DIGITS]

    out = []
    out.append("/* 自动生成，勿手改。")
    out.append(" * 字形：%s %s，高 %d px，4bpp alpha（每字节 2 像素，高四位在左）。"
               % (args.font.rsplit("/", 1)[-1], args.variation, args.height))
    out.append(" * 生成：python3 firmware/sf32lb52/tools/gen_digits.py --height %d */" % args.height)
    out.append("#ifndef MB_DIGITS_H")
    out.append("#define MB_DIGITS_H")
    out.append("")
    out.append("#define MB_GLYPH_H %d" % args.height)
    out.append("")
    out.append("typedef struct {")
    out.append("    rt_uint16_t w;")
    out.append("    const rt_uint8_t *bits;   /* w*h 个 4bit 像素，行优先 */")
    out.append("} mb_glyph_t;")
    out.append("")

    for i, g in enumerate(glyphs):
        w, h = g.width, g.height
        px = list(g.getdata())
        packed = []
        for y in range(h):
            row = px[y * w:(y + 1) * w]
            for x in range(0, w, 2):
                hi = row[x] >> 4
                lo = (row[x + 1] >> 4) if x + 1 < w else 0
                packed.append((hi << 4) | lo)
        out.append("static const rt_uint8_t mb_glyph_%d[%d] = {" % (i, len(packed)))
        for k in range(0, len(packed), 24):
            out.append("    " + ",".join("0x%02x" % v for v in packed[k:k + 24]) + ",")
        out.append("};")
        out.append("")

    out.append("static const mb_glyph_t MB_DIGITS[10] = {")
    for i, g in enumerate(glyphs):
        out.append("    { %d, mb_glyph_%d }," % (g.width, i))
    out.append("};")
    out.append("")
    out.append("#endif /* MB_DIGITS_H */")

    with open(args.out, "w") as f:
        f.write("\n".join(out) + "\n")
    print("wrote %s (%d glyphs, %d px tall, widths %s)"
          % (args.out, len(glyphs), args.height, [g.width for g in glyphs]))


if __name__ == "__main__":
    main()
