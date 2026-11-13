#!/usr/bin/env python3
"""把 16-bit PCM WAV 转成 C 数组头文件。

    python3 firmware/sf32lb52/tools/wav_to_c.py \
        firmware/sf32lb52/assets/drum_hit.wav \
        firmware/sf32lb52/src/mb_drum.h drum_pcm
"""
import sys
import wave


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__)

    src, dst, name = sys.argv[1], sys.argv[2], sys.argv[3]

    w = wave.open(src, "rb")
    if w.getsampwidth() != 2:
        raise SystemExit("只支持 16-bit PCM")
    ch, sr, n = w.getnchannels(), w.getframerate(), w.getnframes()
    data = w.readframes(n)
    samples = [int.from_bytes(data[i:i + 2], "little", signed=True)
               for i in range(0, len(data), 2)]

    name_u = name.upper()
    lines = [
        "/* 自动生成，勿手改：%s -> %d ch, %d Hz, %d 帧 (%.1f ms) */"
        % (src.rsplit("/", 1)[-1], ch, sr, n, 1000.0 * n / sr),
        "#ifndef %s_H" % name_u,
        "#define %s_H" % name_u,
        "",
        "#define %s_RATE     %d" % (name_u, sr),
        "#define %s_CHANNELS %d" % (name_u, ch),
        "#define %s_SAMPLES  %d" % (name_u, n),
        "",
        "static const short %s[%d] = {" % (name, len(samples)),
    ]
    for i in range(0, len(samples), 16):
        lines.append("    " + ",".join(str(v) for v in samples[i:i + 16]) + ",")
    lines += ["};", "", "#endif", ""]

    with open(dst, "w") as f:
        f.write("\n".join(lines))
    print("wrote %s: %d samples (%.1f ms)" % (dst, len(samples), 1000.0 * n / sr))


if __name__ == "__main__":
    main()
