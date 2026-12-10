"""voice-splice: insert or delete pauses in a voice-over without audible clicks.

配音插停顿 / 删停顿，不留咔哒声：
  1. 切点在给定位置 ±120 ms 内找 10 ms 帧 RMS 最低的位置（尽量切在静处）；
  2. 每个切口两侧做 8 ms 淡出 / 淡入；
  3. 插入的停顿不用数字静音，而用这条配音里最安静的一小段底噪循环填充；
  4. 返回实际切点，方便把字幕/画面时间轴换算到新音频上。

Edit list: ``[(position_sec, length_sec), ...]``
  length > 0  → delete ``[pos, pos + length]`` from the source
  length < 0  → insert ``-length`` seconds of room tone at ``pos``
Output is mono, 48 kHz, 16-bit WAV.
"""
import json
import sys

import numpy as np

from ._audio import SR, db, read_mono, write_wav

SEARCH = 0.12      # seconds searched on each side of the requested position
FRAME = 0.01       # RMS frame
TONE_WIN = 0.3     # room-tone window


def _quiet_point(x, t, span=SEARCH):
    """Centre of the quietest 10 ms frame within ±span of t."""
    f = int(FRAME * SR)
    c = int(t * SR)
    best, best_t = None, c
    lo, hi = max(0, c - int(span * SR)), min(len(x) - f, c + int(span * SR))
    for s in range(lo, max(lo, hi), f // 2):
        e = float(np.mean(x[s:s + f] ** 2))
        if best is None or e < best:
            best, best_t = e, s + f // 2
    return best_t / SR


def _room_tone_segment(x):
    """Quietest *non-digital-silence* 300 ms window; falls back to the quietest window overall."""
    w = int(TONE_WIN * SR)
    hop = int(FRAME * SR)
    if len(x) <= w:
        return x.copy() if len(x) else np.zeros(w)
    best, best_s, fb_best, fb_s = None, None, None, 0
    for s in range(0, len(x) - w, hop):
        seg = x[s:s + w]
        e = float(np.mean(seg ** 2))
        if fb_best is None or e < fb_best:
            fb_best, fb_s = e, s
        if np.mean(np.abs(seg) < 0.5 / 32768) > 0.2:    # skip digital silence / fade tails, keep real noise
            continue
        if best is None or e < best:
            best, best_s = e, s
    s = best_s if best_s is not None else fb_s
    return x[s:s + w].copy()


def _room_tone(x, n):
    """``n`` samples of looped room tone taken from x."""
    seg = _room_tone_segment(x)
    level = db(seg)
    fd = min(int(0.02 * SR), len(seg) // 2)
    if fd > 0:
        seg[:fd] *= np.linspace(0, 1, fd)
        seg[-fd:] *= np.linspace(1, 0, fd)
    out = np.zeros(n)
    step = max(1, len(seg) - fd)
    for s in range(0, n, step):
        k = min(len(seg), n - s)
        out[s:s + k] += seg[:k]
    return out, level


def splice(src, edits, out, fade=0.008):
    """Apply edits to ``src`` and write ``out``. Returns ``(edits_used, report, room_tone_db)``."""
    x = read_mono(src)
    if len(x) == 0:
        raise ValueError("输入音频为空 / input audio is empty")
    used = []
    for pos, length in sorted((float(p), float(l)) for p, l in edits):
        if pos < 0 or pos * SR > len(x):
            raise ValueError(f"位置 {pos}s 超出音频范围 / position out of range")
        if length > 0:   # deletion keeps its length; slide the window so both ends land on the quietest spot
            if (pos + length) * SR > len(x):
                raise ValueError(f"删除区间 {pos}+{length}s 超出音频范围 / delete range out of range")
            f = int(FRAME * SR)
            best, best_a = None, pos
            for a in np.arange(max(0, pos - SEARCH), pos + SEARCH, 0.005):
                ia, ib = int(a * SR), int((a + length) * SR)
                if ib + f > len(x) or ia + f > len(x):
                    continue
                e = max(np.mean(x[ia:ia + f] ** 2), np.mean(x[ib - f:ib] ** 2), np.mean(x[ib:ib + f] ** 2))
                if best is None or e < best:
                    best, best_a = e, a
            used.append((round(float(best_a), 4), length))
        elif length < 0:
            used.append((round(_quiet_point(x, pos), 4), length))
    used.sort()
    for (p1, l1), (p2, _) in zip(used, used[1:]):
        if l1 > 0 and p1 + l1 > p2:
            raise ValueError("相邻编辑区间重叠，请拉开距离 / overlapping edits")

    fn = int(fade * SR)

    def fade_out(a):
        a = a.copy()
        k = min(fn, len(a))
        if k:
            a[len(a) - k:] *= np.linspace(1, 0, k)
        return a

    def fade_in(a):
        a = a.copy()
        k = min(fn, len(a))
        if k:
            a[:k] *= np.linspace(0, 1, k)
        return a

    pieces, report, prev, tone_db = [], [], 0, None
    for pos, length in used:
        p = int(pos * SR)
        seg = x[prev:p]
        pieces.append(fade_in(fade_out(seg)) if pieces else fade_out(seg))
        pre = db(x[max(0, p - int(.02 * SR)):p])
        if length < 0:
            tone, tone_db = _room_tone(x, int(-length * SR))
            pieces.append(fade_in(fade_out(tone)))
            prev = p
            post = db(x[p:p + int(.02 * SR)])
        else:
            q = int((pos + length) * SR)
            prev = q
            post = db(x[q:q + int(.02 * SR)])
        report.append({"source_sec": pos, "length_sec": length, "kind": "insert" if length < 0 else "delete",
                       "level_before_db": round(pre, 1), "level_after_db": round(post, 1),
                       "loud_cut": bool(pre > -35 or post > -35)})
    pieces.append(fade_in(x[prev:]))
    y = np.concatenate(pieces)

    # digital silence that was already in the recording (gaps between takes) → room tone, to avoid "drop-outs"
    z = (np.abs(y) < 1.5 / 32768).astype(int)
    d = np.diff(np.r_[0, z, 0])
    starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
    replaced = 0
    for a, b in zip(starts, ends):
        if b - a < int(.02 * SR):
            continue
        tone, tone_db = _room_tone(x, b - a)
        y[a:b] = fade_in(fade_out(tone))
        replaced += 1
    write_wav(out, y)
    return used, report, {"room_tone_db": None if tone_db is None else round(tone_db, 1),
                          "digital_silence_runs_replaced": replaced}


def time_map(edits_used):
    """Return f(source_sec) → output_sec for the actual cut points."""
    def f(t):
        shift = 0.0
        for pos, length in edits_used:
            if length < 0 and t >= pos:
                shift += -length
            elif length > 0:
                if t >= pos + length:
                    shift -= length
                elif t > pos:
                    return pos + shift
        return t + shift
    return f


def parse_edit(s):
    pos, length = s.split(":")
    return float(pos), float(length)


def add_arguments(ap):
    ap.add_argument("input", help="输入音频（ffmpeg 能读的任意格式） / input audio")
    ap.add_argument("output", help="输出 WAV（单声道 48 kHz 16 bit） / output WAV")
    ap.add_argument("--edit", action="append", default=[], metavar="POS:LEN",
                    help="位置秒:长度秒；长度>0 删除，<0 插入停顿。可重复，如 --edit 3.2:-0.4 --edit 8.0:0.3")
    ap.add_argument("--edits", help="JSON 文件：[[pos, len], ...] / edit list as JSON")


def run(args):
    edits = [parse_edit(e) for e in args.edit]
    if args.edits:
        edits += [tuple(e) for e in json.load(open(args.edits, encoding="utf-8"))]
    if not edits:
        print("没有编辑项：至少给一个 --edit 或 --edits / no edits given", file=sys.stderr)
        return 2
    used, report, extra = splice(args.input, edits, args.output)
    out = {"output": str(args.output), "edits": report, **extra,
           "note": "loud_cut=true 表示切口两侧 20 ms 电平高于 -35 dB，建议换位置或人工听一遍"}
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 1 if any(r["loud_cut"] for r in report) else 0
