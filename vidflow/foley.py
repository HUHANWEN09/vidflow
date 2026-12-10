"""foley: code-synthesised sound effects (numpy only, no samples, no licensing questions).

代码合成的拟音：每种声音对应一个画面里的物理动作（纸撕、落地、咔哒、叮、湿笔、滴落、镜片闪、
闷砸、boing、塑料球、吱、通电咔、低嗡、blip、纸贴啪、木头吱嘎、金属当、裂、塑料碎、pop、问号 bloop）。
全部来自公式 + 固定随机种子：同一份事件表永远生成同一段声音。
本库刻意不提供没有画面来源的 whoosh / riser / 扫频 / 打字声。

事件 JSON::

    {"events": [{"t": 0.56, "kind": "tok", "pitch": 1.0, "gain": 0.8, "pan": -0.2}, ...]}

kind 见 ``vidflow foley --list``；pitch 为音高倍数（默认 1）；gain 为线性增益（默认 1）；
pan 为 -1..1；个别 kind 还认 dur / weight / seed。输出 48 kHz 立体声 16-bit WAV，
峰值留余量，不做响度归一化——电平由混音步骤决定。
"""
import json
import sys

import numpy as np

from ._audio import write_wav

SR = 48000
TAU = 2 * np.pi


def tt(d):
    return np.arange(int(d * SR)) / SR


def rng(seed):
    return np.random.default_rng(int(seed * 1000) % (2 ** 31))


def band(x, lo=None, hi=None):
    """FFT 掩码带通（柔边），合成短音够用。"""
    n = len(x); X = np.fft.rfft(x); f = np.fft.rfftfreq(n, 1 / SR); m = np.ones_like(f)
    if lo: m *= 1 / (1 + (lo / np.maximum(f, 1)) ** 4)
    if hi: m *= 1 / (1 + (f / hi) ** 4)
    return np.fft.irfft(X * m, n)


def env(n, a=0.002, d=0.1, curve=1.0):
    t = np.arange(n) / SR
    e = np.minimum(1, t / max(a, 1e-4)) * np.exp(-np.maximum(t - a, 0) / max(d, 1e-4) * curve)
    return e


def norm(x, p=1.0):
    m = np.max(np.abs(x)) or 1
    return x / m * p


def glide(f0, f1, n, k=6.0):
    t = np.arange(n) / SR
    return f1 + (f0 - f1) * np.exp(-k * t / (n / SR))


def osc(freq):  # freq 可为数组
    return np.sin(TAU * np.cumsum(np.broadcast_to(freq, freq.shape if hasattr(freq, 'shape') else (1,))) / SR)


# ---------------------------------------------------------------- 声音库
def paper_rip(p=1, seed=1, dur=0.2):
    r = rng(seed); n = int(dur * SR); x = r.standard_normal(n)
    cr = np.zeros(n); idx = r.integers(0, n, 60); cr[idx] = r.uniform(.5, 1.5, 60)
    cr = np.convolve(cr, np.exp(-np.arange(200) / 30), 'same')
    y = band(x * (0.35 + cr), 1800 * p, 7000 * p) * env(n, 0.01, dur * 0.45)
    return norm(y, .8)


def tok(p=1, seed=2):  # 木/硬纸数字落地
    n = int(0.12 * SR); f = glide(520 * p, 300 * p, n, 5)
    y = osc(f) * env(n, 0.001, 0.035) + 0.35 * osc(f * 2.71) * env(n, 0.001, 0.015)
    y += band(rng(seed).standard_normal(n), 800, 5000) * env(n, 0.0005, 0.004) * 0.6
    return norm(y, .9)


def click(p=1, seed=3):  # 零件咔哒拼上
    n = int(0.05 * SR); r = rng(seed)
    y = band(r.standard_normal(n), 2500 * p, 9000) * env(n, 0.0003, 0.004)
    y += 0.5 * osc(np.full(n, 3100 * p)) * env(n, 0.0005, 0.012)
    y2 = np.zeros(n); k = int(0.009 * SR); y2[k:] = y[:n - k] * 0.55  # 卡扣二段
    return norm(y + y2, .8)


def ding(p=1, seed=4, dur=0.9):
    n = int(dur * SR); f = 1760 * p
    y = osc(np.full(n, f)) * env(n, 0.002, 0.35) + 0.3 * osc(np.full(n, f * 2.76)) * env(n, 0.001, 0.12) + 0.12 * osc(np.full(n, f * 5.4)) * env(n, 0.001, 0.05)
    return norm(y, .7)


def wet_swipe(p=1, seed=5, dur=0.34):
    r = rng(seed); n = int(dur * SR); t = np.arange(n) / SR
    body = band(r.standard_normal(n), 300, 1600) * np.sin(np.pi * t / dur) ** 1.5
    bub = np.zeros(n)
    for k in range(9):
        s = int(r.uniform(0.05, dur - 0.03) * SR); m = int(0.025 * SR); fq = r.uniform(500, 1100)
        seg = osc(glide(fq * 1.3, fq, m, 4)) * env(m, 0.001, 0.008)
        bub[s:s + m] += seg[:n - s] * 0.35
    return norm(body + bub, .7)


def bloop(p=1, seed=6, dur=0.16):  # 粘稠滴落
    n = int(dur * SR); t = np.arange(n) / SR
    f = 260 * p + 420 * p * np.exp(-t / 0.025) - 80 * p * (t / dur)
    y = osc(f) * env(n, 0.003, 0.06) * (1 - 0.3 * np.exp(-t / 0.01))
    return norm(band(y, 120, 3000), .85)


def pling(p=1, seed=7):  # 汗滴
    n = int(0.22 * SR); t = np.arange(n) / SR
    f = 2400 * p * (1 + 0.25 * np.exp(-t / 0.01))
    return norm(osc(f) * env(n, 0.001, 0.06) + 0.2 * osc(f * 2.02) * env(n, 0.001, 0.02), .6)


def ting(p=1, seed=8, dur=0.6):  # 镜片一闪
    n = int(dur * SR)
    y = osc(np.full(n, 4180 * p)) * env(n, 0.002, 0.18) + 0.5 * osc(np.full(n, 6270 * p * 1.004)) * env(n, 0.002, 0.11) + 0.25 * osc(np.full(n, 8370 * p)) * env(n, 0.001, 0.06)
    return norm(y, .45)


def thud(p=1, seed=9, weight=1.0):  # 粗框闷砸
    n = int(0.3 * SR); f = glide(150 * p, 52 * p, n, 7)
    y = osc(f) * env(n, 0.001, 0.09) * weight
    y += band(rng(seed).standard_normal(n), 60, 900) * env(n, 0.0005, 0.03) * 0.9
    y += band(rng(seed + 1).standard_normal(n), 1500, 6000) * env(n, 0.0002, 0.005) * 0.25  # 边框木头边
    return norm(y, .95)


def boing(p=1, seed=10, dur=0.42):  # 字幕被压扁回弹
    n = int(dur * SR); t = np.arange(n) / SR
    f = 210 * p * (1 + 0.35 * np.sin(TAU * 13 * t) * np.exp(-t / 0.12)) * (1 + 0.25 * t / dur)
    y = osc(f) * env(n, 0.004, 0.16) + 0.25 * osc(f * 2) * env(n, 0.004, 0.08)
    return norm(y, .8)


def ball(p=1, seed=11):  # 空心塑料球
    r = rng(seed); n = int(0.06 * SR); f0 = r.uniform(900, 1700) * p
    y = osc(np.full(n, f0)) * env(n, 0.0005, 0.012) + 0.4 * osc(np.full(n, f0 * 1.58)) * env(n, 0.0005, 0.007)
    y += band(r.standard_normal(n), 2000, 8000) * env(n, 0.0002, 0.002) * 0.4
    return norm(y, .6)


def squeak(p=1, seed=12, dur=0.17):  # 挥手小吱
    n = int(dur * SR); t = np.arange(n) / SR
    f = (1500 + 700 * np.sin(np.pi * t / dur)) * p * (1 + 0.03 * np.sin(TAU * 38 * t))
    y = osc(f) + 0.35 * osc(f * 2) + 0.15 * osc(f * 3)
    return norm(y * np.sin(np.pi * t / dur) ** 0.8 * 0.7, .5)


def crt_click(p=1, seed=13):  # 显示器通电「咔」
    n = int(0.12 * SR); r = rng(seed); y = np.zeros(n)
    for o, a in ((0, 1), (0.014, .6)):
        k = int(o * SR); m = int(0.02 * SR); y[k:k + m] += band(r.standard_normal(m), 400, 5000) * env(m, 0.0003, 0.004) * a
    y += osc(glide(120, 60, n, 6)) * env(n, 0.001, 0.03) * 0.7
    return norm(y, .85)


def hum(p=1, seed=14, dur=3.0):  # CRT 低嗡（含显像管细丝声）
    n = int(dur * SR); t = np.arange(n) / SR
    y = 0.6 * osc(np.full(n, 100.0)) + 0.3 * osc(np.full(n, 200.0)) + 0.12 * osc(np.full(n, 300.0)) + 0.04 * osc(np.full(n, 2600.0))
    e = np.minimum(1, t / 0.25) * np.minimum(1, (dur - t) / 0.08)
    return norm(y * e, .35)


def blip(p=1, seed=15, dur=0.06):  # 老电脑方波 blip
    n = int(dur * SR); t = np.arange(n) / SR; f = 880 * p
    y = np.sign(np.sin(TAU * f * t)) * 0.6
    return norm(band(y, 200, 6000) * env(n, 0.001, 0.035), .45)


def slap(p=1, seed=16):  # 纸贴上「啪」
    r = rng(seed); n = int(0.07 * SR)
    y = band(r.standard_normal(n), 900 * p, 4500 * p) * env(n, 0.0004, 0.012)
    y += osc(glide(260 * p, 140 * p, n, 6)) * env(n, 0.001, 0.02) * 0.6
    return norm(y, .8)


def creak(p=1, seed=17, dur=0.28):  # 锤子抬起木头吱嘎（粘滑脉冲）
    r = rng(seed); n = int(dur * SR); y = np.zeros(n); t = 0.0
    while t < dur - 0.01:
        rate = 35 + 25 * np.sin(np.pi * t / dur) + r.uniform(-6, 6); k = int(t * SR)
        m = int(0.006 * SR); y[k:k + m] += np.exp(-np.arange(min(m, n - k)) / 40.0) * r.uniform(.6, 1)
        t += 1 / rate
    y = band(np.convolve(y, np.sin(TAU * 620 * p * np.arange(300) / SR) * np.exp(-np.arange(300) / 80), 'same'), 250, 3000)
    return norm(y * np.sin(np.pi * np.arange(n) / n) ** 0.5, .6)


def clang(p=1, seed=18, dur=1.6):  # 锤子「当！」+ 金属余响
    n = int(dur * SR); r = rng(seed); f = 330 * p; y = np.zeros(n)
    for k, (m, a, d) in enumerate(((1, 1, .9), (2.32, .7, .6), (4.25, .5, .4), (6.63, .35, .25), (9.38, .2, .15), (1.51, .4, .5))):
        y += a * osc(np.full(n, f * m * (1 + 0.001 * k))) * env(n, 0.0005, d)
    y += band(r.standard_normal(n), 1500, 9000) * env(n, 0.0003, 0.012) * 1.2  # 撞击瞬态
    y += osc(glide(110, 45, n, 9)) * env(n, 0.001, 0.08) * 1.3  # 重量感
    ir = r.standard_normal(int(0.7 * SR)) * np.exp(-np.arange(int(0.7 * SR)) / (0.22 * SR))
    wet = np.convolve(y, ir)[:n] * 0.012
    return norm(y + wet, .98)


def crack(p=1, seed=19):
    r = rng(seed); n = int(0.08 * SR); y = np.zeros(n)
    for k in r.integers(0, int(0.06 * SR), 7): y[k] += r.uniform(.5, 1)
    y = band(np.convolve(y, np.exp(-np.arange(120) / 15), 'same'), 1500, 9000)
    return norm(y, .7)


def shatter(p=1, seed=20, dur=0.5):  # 廉价塑料碎一地
    r = rng(seed); n = int(dur * SR); y = band(r.standard_normal(n), 1200, 7000) * env(n, 0.001, 0.05) * 0.5
    for k in range(70):
        s = int(dur * SR * (r.random() ** 2.2)); g = ball(r.uniform(1.4, 3.2), seed * 100 + k)
        e = min(n, s + len(g)); y[s:e] += g[:e - s] * r.uniform(.2, .7) * (1 - s / n)
    return norm(y, .9)


def pop(p=1, seed=21):  # 探头 pop
    n = int(0.09 * SR); f = glide(900 * p, 220 * p, n, 10)
    y = osc(f) * env(n, 0.001, 0.025) + band(rng(seed).standard_normal(n), 1000, 6000) * env(n, 0.0002, 0.002) * 0.4
    return norm(y, .8)


def q_bloop(p=1, seed=22, dur=0.26):  # 问号眼 bloop（上扬）
    n = int(dur * SR); t = np.arange(n) / SR
    f = (330 + 380 * (t / dur) ** 1.4) * p
    return norm(osc(f) * np.sin(np.pi * t / dur) ** 0.7 + 0.2 * osc(f * 2) * np.sin(np.pi * t / dur), .6)


KINDS = dict(paper_rip=paper_rip, tok=tok, click=click, ding=ding, wet_swipe=wet_swipe, bloop=bloop, pling=pling, ting=ting,
             thud=thud, boing=boing, ball=ball, squeak=squeak, crt_click=crt_click, hum=hum, blip=blip, slap=slap, creak=creak,
             clang=clang, crack=crack, shatter=shatter, pop=pop, q_bloop=q_bloop)


def render(events, dur):
    out = np.zeros((int(dur * SR) + SR, 2))
    for i, e in enumerate(events):
        fn = KINDS[e['kind']]; kw = dict(p=e.get('pitch', 1.0), seed=e.get('seed', i + 1))
        if 'dur' in e: kw['dur'] = e['dur']
        if e['kind'] == 'thud' and 'weight' in e: kw['weight'] = e['weight']
        y = fn(**kw) * e.get('gain', 1.0); pan = e.get('pan', 0.0)
        L, R = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
        s = int(e['t'] * SR); k = min(len(y), len(out) - s)
        if k <= 0: continue
        out[s:s + k, 0] += y[:k] * L * 1.414; out[s:s + k, 1] += y[:k] * R * 1.414
    out = out[:int(dur * SR)]
    m = np.max(np.abs(out))
    if m > 0.89: out *= 0.89 / m
    return out


def write(path, x):
    write_wav(path, x, SR)


def add_arguments(ap):
    ap.add_argument("--events", help="事件 JSON / events JSON")
    ap.add_argument("--out", help="输出 WAV / output WAV")
    ap.add_argument("--dur", type=float, help="总时长（秒），默认取最后一个事件 +2 秒")
    ap.add_argument("--list", action="store_true", help="列出所有 kind")


def run(args):
    if args.list:
        print("\n".join(sorted(KINDS)))
        return 0
    if not args.events or not args.out:
        print("需要 --events 和 --out（或用 --list）", file=sys.stderr)
        return 2
    data = json.load(open(args.events, encoding="utf-8"))
    ev = data["events"]
    if not ev:
        print("事件为空 / no events", file=sys.stderr)
        return 2
    bad = sorted({e.get("kind") for e in ev if e.get("kind") not in KINDS})
    if bad:
        print(f"未知 kind：{bad}；可用：{sorted(KINDS)}", file=sys.stderr)
        return 2
    dur = args.dur or data.get("duration") or (max(e["t"] for e in ev) + 2)
    write(args.out, render(ev, dur))
    print(json.dumps({"out": args.out, "events": len(ev), "dur": dur}, ensure_ascii=False))
    return 0
