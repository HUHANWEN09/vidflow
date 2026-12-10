"""qa: automatic checks on a finished video (ffmpeg / ffprobe only, runs in seconds).

成片机检：规格（分辨率/帧率/编码）、首帧不黑、黑帧、画面静止、镜头过短、响度与真峰值、长静默。
所有阈值都在 DEFAULTS 里，用 ``--thresholds my.json`` 覆盖其中任意项；``fps``/``codec`` 设为 null 即跳过。
退出码：0 全过（可有 WARN）；1 有 FAIL。
"""
import json
import re
import subprocess
import sys

from ._audio import require

DEFAULTS = {
    "orientation_size": {"vertical": [1080, 1920], "horizontal": [1920, 1080]},
    "fps": 30,                  # null = skip the frame-rate check
    "codec": "h264",            # null = skip the codec check
    "lufs": -14.0,
    "lufs_tol": 1.0,
    "true_peak_max": -1.0,
    "first_frame_luma_min": 20,  # mean luma (0-255) of the first frame; pure black is 16 in limited range
    "black_min_sec": 0.05,
    "freeze_max_sec": 1.5,
    "shot_min_sec": 1.0,
    "scene_threshold": 0.35,
    "silence_window_sec": 3.0,
    "silence_db": -48,
}


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def check_video(path, orientation="vertical", thresholds=None):
    th = {**DEFAULTS, **(thresholds or {})}
    ffmpeg, ffprobe = require("ffmpeg"), require("ffprobe")
    checks = []

    def add(name, ok, detail, severity="FAIL"):
        checks.append({"name": name, "status": "PASS" if ok else severity, "detail": detail})

    r = _run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)])
    if r.returncode != 0:
        add("ffprobe 可读性", False, r.stderr.strip()[-300:])
        return {"ok": False, "file": str(path), "checks": checks}
    info = json.loads(r.stdout)
    vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    au = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not vs:
        add("视频轨存在", False, "无视频轨")
        return {"ok": False, "file": str(path), "checks": checks}
    v = vs[0]
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    num, _, den = v.get("r_frame_rate", "0/1").partition("/")
    fps = round(float(num) / float(den or 1), 2) if float(den or 1) else 0.0
    dur = float(info.get("format", {}).get("duration", 0.0))
    codec = v.get("codec_name", "")

    if orientation != "any":
        ew, eh = th["orientation_size"][orientation]
        add("分辨率", (w, h) == (ew, eh), f"实际 {w}x{h}，期望 {ew}x{eh}")
    if th["fps"] is not None:
        add("帧率", abs(fps - th["fps"]) <= 0.1, f"实际 {fps}fps，期望 {th['fps']}fps，时长 {dur:.2f}s")
    if th["codec"] is not None:
        add("编码", codec == th["codec"], f"实际 {codec}，期望 {th['codec']}")
    add("音轨存在", bool(au), f"音频轨数 {len(au)}", severity="WARN")

    # first frame brightness
    r = _run([ffmpeg, "-hide_banner", "-i", str(path), "-frames:v", "1", "-vf",
              "signalstats,metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"])
    m = re.search(r"YAVG=([\d.]+)", r.stderr)
    yavg = float(m.group(1)) if m else 0.0
    add("首帧不黑", yavg >= th["first_frame_luma_min"], f"首帧平均亮度 {yavg:.1f}（需 ≥{th['first_frame_luma_min']}）")

    # black frames
    r = _run([ffmpeg, "-hide_banner", "-i", str(path), "-vf",
              f"blackdetect=d={th['black_min_sec']}:pix_th=0.06", "-an", "-f", "null", "-"])
    blk = re.findall(r"black_start:([\d.]+)\s+black_end:([\d.]+)\s+black_duration:([\d.]+)", r.stderr)
    add("无黑帧段", not blk, f"检出 {len(blk)} 处" + (f"：{[(a, b) for a, b, _ in blk[:3]]}" if blk else ""))

    # frozen picture
    lim = th["freeze_max_sec"]
    r = _run([ffmpeg, "-hide_banner", "-i", str(path), "-vf", f"freezedetect=n=-60dB:d={lim}", "-an", "-f", "null", "-"])
    fz = re.findall(r"freeze_start:\s*([\d.]+)", r.stderr)
    fzd = re.findall(r"freeze_duration:\s*([\d.]+)", r.stderr)
    add(f"画面静止不超过 {lim}s", not fzd, f"超限静止 {len(fzd)} 处" + (f"：起点 {fz[:3]}" if fzd else ""))

    # short shots
    lim = th["shot_min_sec"]
    r = _run([ffmpeg, "-hide_banner", "-i", str(path), "-vf",
              f"select='gt(scene,{th['scene_threshold']})',showinfo", "-an", "-f", "null", "-"])
    cuts = [0.0] + [float(t) for t in re.findall(r"pts_time:([\d.]+)", r.stderr)] + [dur]
    short = [(round(cuts[i], 2), round(cuts[i + 1] - cuts[i], 2)) for i in range(len(cuts) - 1)
             if cuts[i + 1] - cuts[i] < lim]
    add(f"镜头不短于 {lim}s", not short, f"切点 {len(cuts) - 2} 个；过短镜头（起点, 时长）：{short[:5]}", severity="WARN")

    if au:
        r = _run([ffmpeg, "-hide_banner", "-i", str(path), "-af", "ebur128=peak=true", "-f", "null", "-"])
        i_vals = re.findall(r"I:\s*(-?[\d.]+)\s*LUFS", r.stderr)
        tp_vals = re.findall(r"Peak:\s*(-?[\d.]+)\s*dBFS", r.stderr)
        lufs = float(i_vals[-1]) if i_vals else -99.0
        tp = float(tp_vals[-1]) if tp_vals else 0.0
        add("响度", abs(lufs - th["lufs"]) <= th["lufs_tol"], f"实测 {lufs:.1f} LUFS（目标 {th['lufs']}±{th['lufs_tol']}）")
        add("真峰值", tp <= th["true_peak_max"], f"实测 {tp:.1f} dBTP（上限 {th['true_peak_max']}）")
        win = th["silence_window_sec"]
        r = _run([ffmpeg, "-hide_banner", "-i", str(path), "-af", f"silencedetect=n={th['silence_db']}dB:d={win}",
                  "-vn", "-f", "null", "-"])
        sil = re.findall(r"silence_duration:\s*([\d.]+)", r.stderr)
        add(f"无 ≥{win}s 的静默", not sil, f"检出 {len(sil)} 处" + (f"：{sil[:3]}" if sil else ""))

    fails = [c for c in checks if c["status"] == "FAIL"]
    warns = [c for c in checks if c["status"] == "WARN"]
    return {"ok": not fails, "file": str(path), "fail_count": len(fails), "warn_count": len(warns), "checks": checks}


def add_arguments(ap):
    ap.add_argument("video", help="待检视频 / video file")
    ap.add_argument("--orientation", choices=["vertical", "horizontal", "any"], default="vertical",
                    help="期望画幅；any = 不检查分辨率")
    ap.add_argument("--thresholds", help="JSON 文件，覆盖默认阈值（见 README）")
    ap.add_argument("--json", dest="json_out", help="把报告另存为 JSON 文件")


def run(args):
    th = json.load(open(args.thresholds, encoding="utf-8")) if args.thresholds else None
    res = check_video(args.video, args.orientation, th)
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.json_out:
        open(args.json_out, "w", encoding="utf-8").write(text)
    print(text)
    return 0 if res["ok"] else 1
