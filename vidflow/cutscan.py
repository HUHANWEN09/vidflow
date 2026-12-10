"""cutscan: look for bad cuts in a voice-over.

找配音里「切口有声」的地方：把整条音频里连续的数字静音（样本值为 0）找出来，
看静音两侧 20 ms 的电平；任一侧高于阈值，说明是在说话中间硬切的，会听到咔哒/卡顿。
命中返回退出码 1。通常用于 voice-splice 之前的素材，或任何拼接后的配音。
"""
import json

import numpy as np

from ._audio import SR, db, read_mono


def scan(path, min_ms=50, loud_db=-35.0, eps=1e-6):
    x = read_mono(path)
    z = (np.abs(x) < eps).astype(int)
    d = np.diff(np.r_[0, z, 0])
    starts, ends = np.where(d == 1)[0], np.where(d == -1)[0]
    w = int(.02 * SR)
    rows = []
    for s, e in zip(starts, ends):
        if (e - s) / SR * 1000 < min_ms:
            continue
        pre, post = db(x[max(0, s - w):s]), db(x[e:e + w])
        rows.append({"at_sec": round(s / SR, 3), "silence_sec": round((e - s) / SR, 3),
                     "before_db": round(pre, 1), "after_db": round(post, 1),
                     "loud_cut": bool(pre > loud_db or post > loud_db)})
    return {"file": str(path), "duration_sec": round(len(x) / SR, 3), "silent_runs": rows,
            "hits": sum(r["loud_cut"] for r in rows)}


def add_arguments(ap):
    ap.add_argument("input", help="音频文件 / audio file")
    ap.add_argument("--min-ms", type=float, default=50, help="只看不短于这么久的数字静音（毫秒，默认 50）")
    ap.add_argument("--loud-db", type=float, default=-35.0, help="静音两侧高于此电平算切口有声（默认 -35 dB）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")


def run(args):
    res = scan(args.input, args.min_ms, args.loud_db)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        for r in res["silent_runs"]:
            flag = "  <<< 切口有声" if r["loud_cut"] else ""
            print(f'{r["at_sec"]:7.2f}s 静音 {r["silence_sec"]:.2f}s 前20ms {r["before_db"]:6.1f}dB '
                  f'后20ms {r["after_db"]:6.1f}dB{flag}')
        print(f'共 {len(res["silent_runs"])} 段数字静音，{res["hits"]} 处切口有声 / hits: {res["hits"]}')
    return 1 if res["hits"] else 0
