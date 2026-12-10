#!/usr/bin/env python3
"""Generate synthetic demo inputs into examples/out/ (no real recordings, no third-party media).

合成演示数据：不含任何真实录音或他人素材，全部由公式和 ffmpeg 测试源生成。
  voice.wav         假「配音」：几段类元音的嗡声 + 轻微底噪，段与段之间是真底噪（不是数字静音）
  voice_hardcut.wav 同一段配音，其中一处在发声中间硬切成数字静音（cutscan 应报警），另一处切在静处（应通过）
  good.mp4          竖屏 1080x1920 / 30 fps / H.264，运动画面 + 约 -14 LUFS 的音轨（qa 应通过）
  bad.mp4           黑首帧 + 静止画面 + 过短镜头 + 过轻音轨（qa 应失败）
  tagged.mp4        带标题/注释/encoder 元数据的小视频（clean 用）
"""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
OUT = HERE / "out"
SR = 48000
rng = np.random.default_rng(7)


def write_wav(path, x):
    import wave
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def voiced(dur, f0):
    t = np.arange(int(dur * SR)) / SR
    y = sum(a * np.sin(2 * np.pi * f0 * k * t) for k, a in ((1, 1), (2, .5), (3, .35), (5, .2)))
    env = np.minimum(1, t / .03) * np.minimum(1, (dur - t) / .05)
    return .25 * y / 2 * env * (1 + .1 * np.sin(2 * np.pi * 4 * t))


def floor(dur):
    return rng.standard_normal(int(dur * SR)) * 0.0006


def make_voice():
    parts = []
    for f0, d, gap in ((140, .9, .35), (165, .7, .30), (120, 1.1, .45), (150, .8, .30), (135, 1.0, 0.0)):
        parts += [voiced(d, f0) + floor(d), floor(gap)] if gap else [voiced(d, f0) + floor(d)]
    x = np.concatenate([floor(.3)] + parts + [floor(.3)])
    write_wav(OUT / "voice.wav", x)
    # hard cut: digital silence in the middle of a voiced stretch (bad) and in a gap (fine)
    y = x.copy()
    bad_at = int(1.0 * SR)                       # inside the first word (word spans ~0.3–1.2 s)
    y[bad_at:bad_at + int(.12 * SR)] = 0
    good_at = int(1.35 * SR)                     # inside the first gap (1.2–1.55 s)
    y[good_at:good_at + int(.10 * SR)] = 0
    write_wav(OUT / "voice_hardcut.wav", y)
    return len(x) / SR


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *args], check=True)


def tone_wav(path, dur, amp):
    t = np.arange(int(dur * SR)) / SR
    write_wav(path, amp * np.sin(2 * np.pi * 1000 * t) * (1 + .2 * np.sin(2 * np.pi * 3 * t)) / 1.2)


def make_videos():
    tone_wav(OUT / "_tone_loud.wav", 6, 0.308)
    tone_wav(OUT / "_tone_quiet.wav", 6, 0.01)
    enc = ["-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "aac", "-b:a", "128k"]
    ff("-f", "lavfi", "-i", "testsrc2=s=1080x1920:r=30:d=6", "-i", str(OUT / "_tone_loud.wav"), *enc, "-shortest",
       str(OUT / "good.mp4"))
    # bad: 1 s black, 2.5 s static grey (frozen), 4 x 0.4 s colour flashes → 6.1 s, quiet audio
    flt = ("color=c=black:s=1080x1920:r=30:d=1[a];color=c=0x808080:s=1080x1920:r=30:d=2.5[b];"
           "color=c=red:s=1080x1920:r=30:d=0.4[c];color=c=blue:s=1080x1920:r=30:d=0.4[d];"
           "color=c=green:s=1080x1920:r=30:d=0.4[e];color=c=yellow:s=1080x1920:r=30:d=0.4[f];"
           "[a][b][c][d][e][f]concat=n=6:v=1:a=0[v]")
    ff("-filter_complex", flt, "-i", str(OUT / "_tone_quiet.wav"), "-map", "[v]", "-map", "0:a", *enc, "-shortest",
       str(OUT / "bad.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=s=640x360:r=30:d=2", "-i", str(OUT / "_tone_loud.wav"), *enc, "-shortest",
       "-metadata", "title=Demo Title", "-metadata", "comment=made with a tool", "-metadata", "encoder=SomeEncoder 1.0",
       "-metadata:s:v", "handler_name=SomeHandler", str(OUT / "tagged.mp4"))
    for f in ("_tone_loud.wav", "_tone_quiet.wav"):
        (OUT / f).unlink()


def main():
    OUT.mkdir(exist_ok=True)
    d = make_voice()
    make_videos()
    print(json.dumps({"out": str(OUT), "voice_seconds": round(d, 2), "files": sorted(p.name for p in OUT.iterdir() if not p.name.startswith("."))}))


if __name__ == "__main__":
    sys.exit(main())
