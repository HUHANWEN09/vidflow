"""bgm: deterministic, code-generated background music (numpy only, nothing to license).

纯代码配乐铺底：同样的参数永远生成同样的音频，同时输出 beat_grid.json（每个拍点和小节线的精确时间），
方便把画面动作对齐到拍点。

风格：
  playful_marimba  轻快马林巴 + 弹性低音 + 轻鼓
  apple_pulse      极简科技律动：电钢琴垫 + 紧致轻鼓
  dark_cinema      暗调悬念脉冲 + 温暖次低音

默认带全程铺底和弦（--no-pad 可关），保证背景音乐不断档；``--mute-ranges`` 可在指定区间留真静音，
``--dropouts`` 可留自然空拍。输出 48 kHz 立体声 16-bit WAV，峰值约 -6 dBFS，留给人声混音。
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

from ._audio import write_wav

SR = 48000
TAU = 2.0 * np.pi

KEYS = {
    "C_major":  {"root": 0,  "mode": "major", "chords": [[0, 4, 7], [9, 12, 16], [5, 9, 12], [7, 11, 14]]},
    "F_major":  {"root": 5,  "mode": "major", "chords": [[0, 4, 7], [9, 12, 16], [5, 9, 12], [7, 11, 14]]},
    "D_minor":  {"root": 2,  "mode": "minor", "chords": [[0, 3, 7], [8, 12, 15], [10, 14, 17], [7, 10, 14]]},
    "A_minor":  {"root": 9,  "mode": "minor", "chords": [[0, 3, 7], [5, 9, 12], [0, 4, 7], [7, 11, 14]]},
    "G_minor":  {"root": 7,  "mode": "minor", "chords": [[0, 3, 7], [8, 12, 15], [3, 7, 10], [10, 14, 17]]},
}


def midi_to_hz(m: float) -> float:
    return 440.0 * (2.0 ** ((m - 69.0) / 12.0))


def lowpass_fft(x: np.ndarray, cutoff: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1.0 / SR)
    gain = 1.0 / (1.0 + (f / max(cutoff, 20.0)) ** 4)
    return np.fft.irfft(X * gain, len(x))


def highpass_fft(x: np.ndarray, cutoff: float) -> np.ndarray:
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1.0 / SR)
    gain = 1.0 / (1.0 + (max(cutoff, 10.0) / np.maximum(f, 1.0)) ** 4)
    return np.fft.irfft(X * gain, len(x))


def synth_kick(dur: float = 0.22, f_start: float = 138.0, f_end: float = 46.0, punch: float = 1.0) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    freq = f_end + (f_start - f_end) * np.exp(-t / 0.022)
    ph = np.cumsum(TAU * freq / SR)
    body = np.sin(ph) * np.exp(-t / 0.068)
    click = np.sin(TAU * 1800.0 * t) * np.exp(-t / 0.0025) * 0.22 * punch
    y = np.tanh((body + click) * 1.35)
    return y * np.minimum(1.0, t / 0.001)


def synth_rim(rng: np.random.Generator, bright: float = 1.0) -> np.ndarray:
    n = int(0.07 * SR)
    t = np.arange(n) / SR
    body = np.sin(TAU * (420.0 * bright) * t) * np.exp(-t / 0.009)
    snap = highpass_fft(rng.standard_normal(n), 2400.0) * np.exp(-t / 0.006) * 0.65
    return (body * 0.6 + snap * 0.55)


def synth_hat(rng: np.random.Generator, dur: float = 0.045) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    nz = highpass_fft(rng.standard_normal(n), 6800.0)
    return nz * np.exp(-t / (dur * 0.28)) * 0.35


def synth_marimba(hz: float, dur: float = 0.38) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    # 马林巴声学特征：基频 + 第4倍频强谐波 + 极短软槌敲击瞬态
    y = (
        np.sin(TAU * hz * t) * np.exp(-t / 0.115)
        + 0.26 * np.sin(TAU * hz * 3.98 * t) * np.exp(-t / 0.032)
        + 0.09 * np.sin(TAU * hz * 9.2 * t) * np.exp(-t / 0.012)
    )
    attack = np.minimum(1.0, t / 0.002)
    return y * attack * 0.65


def synth_epiano(hz: float, dur: float = 0.85) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    y = (
        np.sin(TAU * hz * t) * np.exp(-t / 0.42)
        + 0.22 * np.sin(TAU * hz * 2.0 * t) * np.exp(-t / 0.22)
        + 0.08 * np.sin(TAU * hz * 7.0 * t) * np.exp(-t / 0.025)
    )
    return y * np.minimum(1.0, t / 0.006) * 0.42


def synth_bass(hz: float, dur: float = 0.32, warm: bool = True) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n) / SR
    y = np.sin(TAU * hz * t) + 0.35 * np.sin(TAU * hz * 2.0 * t) + (0.12 * np.sin(TAU * hz * 3.0 * t) if not warm else 0.0)
    env = np.minimum(1.0, t / 0.005) * np.exp(-t / (dur * 0.48))
    return lowpass_fft(np.tanh(y * 1.15) * env, 420.0 if warm else 720.0) * 0.62



def synth_pad(hzs: list, dur: float, attack: float = 0.35, release: float = 0.45) -> np.ndarray:
    """持续铺底和弦：多个正弦 + 轻微失谐，慢起慢收，保证配乐从头到尾不断。"""
    n = int(dur * SR); t = np.arange(n) / SR
    sig = np.zeros(n)
    for k, hz in enumerate(hzs):  # 每个声部失谐量不同、旁瓣较轻，避免拍频同时抵消出空洞
        d = 0.37 + 0.23 * k
        for det, g, ph in ((0.0, 1.0, 0.0), (d, 0.3, 1.1 * k), (-d * 1.31, 0.3, 2.3 * k)):
            sig += g * np.sin(2 * math.pi * (hz + det) * t + ph)
    sig /= max(1, len(hzs)) * 2.0
    env = np.ones(n)
    a, r = int(attack * SR), int(release * SR)
    env[:a] = np.linspace(0, 1, a); env[-r:] = np.linspace(1, 0, r)
    return sig * env

def add_stereo(buf: np.ndarray, sig: np.ndarray, t_sec: float, gain: float = 1.0, pan: float = 0.0):
    i0 = int(round(t_sec * SR))
    if i0 < 0 or i0 >= len(buf):
        return
    m = min(len(sig), len(buf) - i0)
    if m <= 0:
        return
    p = float(np.clip(pan, -0.8, 0.8))
    gl = math.sqrt(0.5 * (1.0 - p)) * gain
    gr = math.sqrt(0.5 * (1.0 + p)) * gain
    buf[i0:i0 + m, 0] += sig[:m] * gl
    buf[i0:i0 + m, 1] += sig[:m] * gr


def parse_ranges(spec: str) -> list[tuple[float, float]]:
    if not spec:
        return []
    out = []
    for part in spec.split(","):
        part = part.strip()
        if "-" in part:
            a, b = part.split("-", 1)
            out.append((float(a), float(b)))
    return out


def apply_short_room(stereo: np.ndarray, mix: float = 0.16) -> np.ndarray:
    # 干净立体声早期反射，避免纯代码音频发干
    out = stereo.copy()
    taps = [(0.017, 0.42, 0.25), (0.031, 0.30, -0.35), (0.049, 0.22, 0.40), (0.073, 0.14, -0.25)]
    wet = np.zeros_like(stereo)
    for d_s, g, cross in taps:
        shift = int(d_s * SR)
        if shift < len(stereo):
            wet[shift:, 0] += (stereo[:-shift, 0] * (1 - abs(cross)) + stereo[:-shift, 1] * max(0, cross)) * g
            wet[shift:, 1] += (stereo[:-shift, 1] * (1 - abs(cross)) + stereo[:-shift, 0] * max(0, -cross)) * g
    wet[:, 0] = lowpass_fft(wet[:, 0], 3400.0)
    wet[:, 1] = lowpass_fft(wet[:, 1], 3200.0)
    return out + wet * mix


def build_bgm(bpm: float, dur: float, style: str, key_id: str, mute_ranges: list, dropout_ranges: list, seed: int = 42, pad: bool = True):
    rng = np.random.default_rng(seed)
    kcfg = KEYS[key_id]
    root_midi = 60 + kcfg["root"]  # C4 起
    chords = kcfg["chords"]
    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4.0
    n_samples = int(math.ceil((dur + 1.0) * SR))
    buf = np.zeros((n_samples, 2), dtype=np.float64)

    n_bars = int(math.ceil(dur / bar_sec))
    n_beats = int(math.ceil(dur / beat_sec))

    def in_any(t: float, ranges: list) -> bool:
        return any(a <= t < b for a, b in ranges)

    for bar in range(n_bars):
        chord = chords[bar % len(chords)]
        # 段落能量自然演化：前 2 小节轻起，中后段满能量，最后 1 小节自然收尾
        is_intro = (bar < 2 and n_bars >= 6)
        is_outro = (bar == n_bars - 1 and n_bars >= 4)
        energy = 0.72 if is_intro else (0.78 if is_outro else 1.0)

        for step in range(8):  # 八分音符网格
            t = bar * bar_sec + step * (beat_sec * 0.5)
            if t >= dur - 0.05:
                break
            if in_any(t, mute_ranges) or in_any(t, dropout_ranges):
                continue

            if style == "playful_marimba":
                # 4/4 轻快底鼓 + 2/4 拍清脆木边击 + 切分马林巴分解
                if step in (0, 4) or (not is_intro and step == 7 and bar % 2 == 1):
                    add_stereo(buf, synth_kick(0.20, 132, 48, 0.9), t, 0.52 * energy, 0.0)
                if step in (2, 6):
                    add_stereo(buf, synth_rim(rng, 1.05), t, 0.34 * energy, 0.12)
                if not is_intro and step % 2 == 1:
                    add_stereo(buf, synth_hat(rng, 0.038), t, 0.22 * energy, -0.18 if step == 1 else 0.18)
                # 马林巴和弦律动（避开闷低频，全部在 F4 及以上）
                arp_order = [0, 1, 2, 1, 0, 2, 1, 2]
                if step in (0, 1, 3, 4, 6) or (not is_intro and step == 7):
                    semi = chord[arp_order[step]]
                    hz = midi_to_hz(root_midi + semi + (12 if step in (3, 6) else 0))
                    pan = -0.25 if step % 2 == 0 else 0.25
                    add_stereo(buf, synth_marimba(hz, 0.30), t, 0.36 * energy, pan)
                if step in (0, 3, 4):
                    bhz = midi_to_hz(root_midi + chord[0] - 24)
                    add_stereo(buf, synth_bass(bhz, 0.28, warm=True), t, 0.38 * energy, 0.0)

            elif style == "apple_pulse":
                if step in (0, 4):
                    add_stereo(buf, synth_kick(0.18, 120, 46, 0.8), t, 0.45 * energy, 0.0)
                if step in (2, 6) and not is_intro:
                    add_stereo(buf, synth_rim(rng, 1.25), t, 0.26 * energy, 0.08)
                if step % 2 == 1:
                    add_stereo(buf, synth_hat(rng, 0.03), t, 0.18 * energy, 0.15)
                if step == 0:
                    for idx, semi in enumerate(chord):
                        hz = midi_to_hz(root_midi + semi)
                        add_stereo(buf, synth_epiano(hz, min(bar_sec * 0.9, 1.4)), t, 0.22 * energy, (idx - 1) * 0.22)
                if step in (0, 3, 6) and not is_outro:
                    hz = midi_to_hz(root_midi + chord[step % len(chord)] + 12)
                    add_stereo(buf, synth_marimba(hz, 0.22), t, 0.20 * energy, -0.20 if step == 3 else 0.20)
                if step in (0, 4):
                    bhz = midi_to_hz(root_midi + chord[0] - 24)
                    add_stereo(buf, synth_bass(bhz, 0.36, warm=True), t, 0.36 * energy, 0.0)

            else:  # dark_cinema
                if step == 0 or (not is_intro and step == 5):
                    add_stereo(buf, synth_kick(0.28, 110, 40, 0.7), t, 0.56 * energy, 0.0)
                if step in (1, 3, 5, 7):
                    add_stereo(buf, synth_rim(rng, 1.45), t, 0.18 * energy, -0.28 if step % 4 == 1 else 0.28)
                if step in (0, 2, 4, 6):
                    bhz = midi_to_hz(root_midi + chord[0] - 24)
                    add_stereo(buf, synth_bass(bhz, 0.24, warm=False), t, 0.38 * energy, 0.0)
                if step == 0:
                    for idx, semi in enumerate(chord):
                        hz = midi_to_hz(root_midi + semi)
                        add_stereo(buf, synth_epiano(hz, min(bar_sec * 0.95, 1.6)), t, 0.19 * energy, (idx - 1) * 0.30)

    # 全程铺底：每小节一个持续和弦，前后各叠 0.45 s 交叉淡化，配乐从头到尾不断
    if pad:
        for bar in range(n_bars):
            chord = chords[bar % len(chords)]
            t0 = max(0.0, bar * bar_sec - 0.45)
            hzs = [midi_to_hz(root_midi + chord[0] - 12)] + [midi_to_hz(root_midi + c) for c in chord]
            add_stereo(buf, synth_pad(hzs, bar_sec + 0.9), t0, 0.16, (-0.15 if bar % 2 else 0.15))
    # 自然收尾和弦与淡出
    buf = apply_short_room(buf, mix=0.15)
    buf = buf[:int(dur * SR)]

    # 可选的真静音区间（如重点句前留 0.4–0.6 s 空拍，混响尾音一起归零）
    for a, b in mute_ranges:
        i0, i1 = max(0, int(a * SR)), min(len(buf), int(b * SR))
        fade = max(1, int(0.010 * SR))
        if i1 > i0:
            buf[i0:i1] = 0.0
            if i0 >= fade:
                buf[i0 - fade:i0] *= np.linspace(1.0, 0.0, fade)[:, None]
            if i1 + fade <= len(buf):
                buf[i1:i1 + fade] *= np.linspace(0.0, 1.0, fade)[:, None]

    # 末尾极短防爆音淡出
    tail = min(len(buf), int(0.18 * SR))
    buf[-tail:] *= np.linspace(1.0, 0.0, tail)[:, None]

    # 柔和限幅，峰值留到 -6 dBFS 以便与人声/拟音混音时游刃有余
    peak = float(np.max(np.abs(buf))) or 1.0
    buf = np.tanh(buf / peak * 1.15) / math.tanh(1.15) * (10.0 ** (-6.0 / 20.0))

    semis = [0, 2, 4, 7, 9] if kcfg["mode"] == "major" else [0, 3, 5, 7, 10]
    penta = [round(midi_to_hz(root_midi + s), 2) for s in semis]
    penta += [round(f * 2.0, 2) for f in penta[:3]]

    grid = {
        "track": f"code_bgm_{style}_{int(bpm)}bpm",
        "duration_s": round(dur, 3),
        "bpm": round(bpm, 2),
        "beat_sec": round(beat_sec, 5),
        "bar_sec": round(bar_sec, 5),
        "phase_mode": "exact_code",
        "beat0": 0.0,
        "beat0_full": 0.0,
        "beat0_low": 0.0,
        "phase_diff_ms": 0.0,
        "phase_warning": False,
        "key": key_id.replace("_", " "),
        "pentatonic_hz": penta,
        "mute_ranges": [{"start_s": a, "end_s": b} for a, b in mute_ranges],
        "dropouts": [{"start_s": a, "end_s": b} for a, b in dropout_ranges],
        "beats": [round(k * beat_sec, 4) for k in range(n_beats)],
        "downbeats": [round(i * bar_sec, 4) for i in range(n_bars)],
    }
    return buf, grid


STYLES = ["playful_marimba", "apple_pulse", "dark_cinema"]


def add_arguments(ap):
    ap.add_argument("--bpm", type=float, default=124.0)
    ap.add_argument("--dur", type=float, default=20.0, help="时长（秒）")
    ap.add_argument("--style", choices=STYLES, default="playful_marimba")
    ap.add_argument("--key", choices=list(KEYS), default="D_minor")
    ap.add_argument("--mute-ranges", default="", help="真静音区间，如 '11.6-12.1,20-20.4'")
    ap.add_argument("--dropouts", default="", help="自然空拍（该区间不发声但保留铺底），如 '7.5-8.0'")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-pad", action="store_true", help="不加全程铺底和弦")
    ap.add_argument("--out", required=True, help="输出 WAV")
    ap.add_argument("--grid", help="同时输出 beat_grid.json")


def run(args):
    if args.dur <= 0 or args.bpm <= 0:
        print("bpm 和 dur 必须为正数", file=sys.stderr)
        return 2
    buf, grid = build_bgm(args.bpm, args.dur, args.style, args.key, parse_ranges(args.mute_ranges),
                          parse_ranges(args.dropouts), args.seed, not args.no_pad)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    write_wav(args.out, buf)
    if args.grid:
        Path(args.grid).parent.mkdir(parents=True, exist_ok=True)
        Path(args.grid).write_text(json.dumps(grid, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"out": args.out, "grid": args.grid, "bpm": args.bpm, "dur": args.dur,
                      "style": args.style, "key": grid["key"]}, ensure_ascii=False))
    return 0
