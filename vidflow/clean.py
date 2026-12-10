"""clean: lossless removal of writable container / track metadata tags from MP4 / MOV / M4V.

无损清理视频文件里**可写的**容器标签和媒体轨标签（title、comment、encoder、创建工具、章节等）：
  1. ffmpeg 流复制重封装（不重新编码），丢弃全局/轨道元数据与章节；
  2. 逐项核对：各媒体流的哈希、分辨率/色彩/方向等属性、时长是否与原文件一致；
  3. 完整解码一遍确认可播放，并确认是 faststart 结构；
  4. 默认写到新文件；只有加 ``--in-place`` 才会（在全部核对通过后）原子覆盖原文件。
任何一步不过：保留原文件、报告原因、退出码 1。

范围声明：只处理容器/轨道里可写的标签。**不**处理画面上的可见水印，也**不**声称能清除画面/音频里
的隐形标记或编码流里的特征，更不会伪造拍摄设备信息。
"""
import hashlib
import json
import os
import struct
import subprocess
import tempfile
from pathlib import Path

from ._audio import require

ALLOWED_FORMAT_TAGS = {"major_brand", "minor_version", "compatible_brands"}
ALLOWED_STREAM_TAGS = {"language", "handler_name", "vendor_id"}
SIG_KEYS = ("codec_type", "codec_name", "profile", "width", "height", "pix_fmt", "sample_aspect_ratio",
            "sample_rate", "channels", "channel_layout", "color_range", "color_space", "color_transfer",
            "color_primaries", "extradata_hash", "nb_frames", "r_frame_rate")


def _run(args):
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def probe(path):
    return json.loads(_run([require("ffprobe"), "-v", "error", "-show_streams", "-show_format",
                            "-show_chapters", "-show_data_hash", "sha256", "-of", "json", str(path)]))


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def payload_hash(path):
    """Hash of every stream's compressed packets, independent of container metadata."""
    return _run([require("ffmpeg"), "-v", "error", "-i", str(path), "-map", "0", "-c", "copy",
                 "-f", "streamhash", "-hash", "sha256", "-"])


def signature(info):
    rows = []
    for s in info["streams"]:
        row = {k: s.get(k) for k in SIG_KEYS}
        row["side_data"] = [{k: v for k, v in d.items() if k != "side_data_size"} for d in s.get("side_data_list", [])]
        rows.append(row)
    return rows


def has_faststart(path):
    atoms, total = [], Path(path).stat().st_size
    with Path(path).open("rb") as f:
        while f.tell() + 8 <= total:
            start = f.tell()
            size, kind = struct.unpack(">I4s", f.read(8))
            if size == 1:
                size = struct.unpack(">Q", f.read(8))[0]
            if size == 0:
                size = total - start
            if size < 8 or start + size > total:
                raise RuntimeError("MP4 容器结构无效 / invalid MP4 structure")
            atoms.append(kind)
            f.seek(start + size)
    return b"moov" in atoms and b"mdat" in atoms and atoms.index(b"moov") < atoms.index(b"mdat")


def clean(src, dst=None, in_place=False):
    src = Path(src)
    if src.is_symlink():
        raise RuntimeError("请传入真实文件，不接受符号链接 / symlinks not accepted")
    src = src.resolve(strict=True)
    if src.suffix.lower() not in (".mp4", ".mov", ".m4v"):
        raise RuntimeError("只支持 MP4 / MOV / M4V / only MP4, MOV, M4V")
    if in_place and dst:
        raise RuntimeError("--in-place 和输出路径不能同时给 / use either --in-place or an output path")
    if not in_place:
        dst = Path(dst) if dst else src.with_name(src.stem + ".clean" + src.suffix)
        if dst.exists():
            raise RuntimeError(f"输出文件已存在，不覆盖：{dst}")
    before = probe(src)
    if not any(s.get("codec_type") == "video" for s in before["streams"]):
        raise RuntimeError("文件中没有视频流")
    if any(s.get("codec_type") not in ("video", "audio") or s.get("disposition", {}).get("attached_pic")
           for s in before["streams"]):
        raise RuntimeError("存在字幕/数据/封面等附加轨，请先人工审查，避免静默丢失内容")
    old_hash, old_payload = sha256(src), payload_hash(src)

    target_dir = src.parent if in_place else Path(dst).resolve().parent
    fd, tmp_name = tempfile.mkstemp(prefix=".vidflow-clean-", suffix=src.suffix, dir=target_dir)
    os.close(fd)
    cand = Path(tmp_name)
    try:
        _run([require("ffmpeg"), "-v", "error", "-y", "-i", str(src), "-map", "0",
              "-map_metadata", "-1", "-map_metadata:s", "-1", "-map_chapters", "-1", "-c", "copy",
              "-metadata", "encoder=", "-metadata:s", "encoder=",
              "-fflags", "+bitexact", "-flags:v", "+bitexact", "-flags:a", "+bitexact",
              "-movflags", "+faststart", "-write_tmcd", "0", "-strict", "unofficial", str(cand)])
        after = probe(cand)
        if payload_hash(cand) != old_payload or signature(before) != signature(after):
            raise RuntimeError("媒体流或其属性发生变化，保留原文件 / streams changed")
        if abs(float(before["format"]["duration"]) - float(after["format"]["duration"])) > 0.05:
            raise RuntimeError("时长发生变化，保留原文件 / duration changed")
        if set(after["format"].get("tags", {})) - ALLOWED_FORMAT_TAGS or after.get("chapters"):
            raise RuntimeError("容器仍有未清除的标签或章节 / container tags remain")
        for s in after["streams"]:
            tags = s.get("tags", {})
            if set(tags) - ALLOWED_STREAM_TAGS or tags.get("handler_name", "") not in ("", "VideoHandler", "SoundHandler"):
                raise RuntimeError("媒体轨仍有未清除的标签 / stream tags remain")
        if not has_faststart(cand):
            raise RuntimeError("faststart 结构未通过 / faststart check failed")
        _run([require("ffmpeg"), "-v", "error", "-xerror", "-i", str(cand), "-f", "null", "-"])   # full decode
        os.chmod(cand, src.stat().st_mode & 0o777)
        if in_place:
            if sha256(src) != old_hash:
                raise RuntimeError("源文件在处理期间被修改，取消覆盖 / source changed during processing")
            os.replace(cand, src)
            out = src
        else:
            os.replace(cand, dst)
            out = Path(dst)
        return {"input": str(src), "output": str(out), "ok": True, "in_place": in_place, "bytes": out.stat().st_size,
                "sha256": sha256(out), "original_sha256": old_hash,
                "removed_container_tags": sorted(set(before["format"].get("tags", {})) - ALLOWED_FORMAT_TAGS),
                "streams_identical": True, "decode_check": "passed",
                "scope": "只清除容器与媒体轨里可写的标签；不处理可见水印，不声称清除隐形标记"}
    finally:
        cand.unlink(missing_ok=True)


def add_arguments(ap):
    ap.add_argument("input", nargs="+", help="MP4/MOV/M4V 文件；多个文件时只能用 --in-place 或默认命名")
    ap.add_argument("-o", "--output", help="输出路径（只处理 1 个文件时）；默认 <名>.clean.<扩展名>")
    ap.add_argument("--in-place", action="store_true", help="核对全部通过后原子覆盖原文件（默认不覆盖）")


def run(args):
    if args.output and len(args.input) > 1:
        print("多个输入文件时不能指定 -o", file=__import__("sys").stderr)
        return 2
    failed = False
    for p in args.input:
        try:
            rep = clean(p, args.output, args.in_place)
        except Exception as e:  # report and keep going
            rep = {"input": str(p), "ok": False, "error": str(e)}
            failed = True
        print(json.dumps(rep, ensure_ascii=False))
    return 1 if failed else 0
