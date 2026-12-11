"""Local driver of cloud-voice: consent file, text splitting, Kaggle upload / run / fetch.

流程：init（本人声明）→ run（分句 → 上传私密数据集 → 提交 GPU 脚本 → 等待 → 取回 → 核对运行编号 → 写出成品）。
只用你自己的一个 Kaggle 账号；不换号、不轮换、不开浏览器，全部通过官方 ``kaggle`` 命令行。
Kaggle 账号必须先在 Settings 完成手机验证，否则用不了 GPU，任务可能一直排队。首次使用请先用短文案试跑。
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .._audio import require

HERE = Path(__file__).resolve().parent
MODEL = "openbmb/VoxCPM2"
DATASET_SLUG = "vidflow-voice-job"
KERNEL_SLUG = "vidflow-voice-run"
CLOUD_CAP = 3600                      # hard limit passed to Kaggle (seconds)
CJK = re.compile(r"[㐀-鿿]")

CONSENT_STATEMENT_ZH = ("我声明：参考音频里的声音是我本人的声音，我本人同意把它用于克隆和生成配音；"
                        "我不会用本工具克隆、模仿任何其他人的声音，也不会用它冒充他人或制作欺骗性内容。")
CONSENT_STATEMENT_EN = ("I declare that the reference audio is my own voice, that I consent to cloning it and "
                        "generating voice-overs with it, and that I will not use this tool to clone or imitate "
                        "anyone else's voice or to impersonate or deceive anyone.")
CONSENT_PHRASE = "I AM THE SPEAKER AND I CONSENT"


def say(*a):
    print("[cloud-voice]", *a, file=sys.stderr, flush=True)


class Fail(Exception):
    pass


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ init (consent)
def cmd_init(args):
    ref = Path(args.ref).expanduser()
    if not ref.is_file():
        raise Fail(f"找不到参考音频 / reference audio not found: {ref}")
    out = Path(args.out)
    if out.exists():
        raise Fail(f"{out} 已存在，不覆盖 / exists, not overwriting")
    info = json.loads(subprocess.run([require("ffprobe"), "-v", "error", "-show_format", "-of", "json", str(ref)],
                                     capture_output=True, text=True, check=True).stdout)
    dur = float(info["format"].get("duration", 0))
    if not 3 <= dur <= 60:
        raise Fail(f"参考音频时长 {dur:.1f}s，建议 5–30 秒的干净人声（允许 3–60 秒）/ reference should be 3–60 s")
    print("=" * 70)
    print(CONSENT_STATEMENT_ZH)
    print(CONSENT_STATEMENT_EN)
    print("=" * 70)
    phrase = args.consent_phrase
    if phrase is None:
        if not sys.stdin.isatty():
            raise Fail("需要在终端里由你本人输入确认语句；AI 助手不应代替你声明 / "
                       "must be typed by the speaker in a terminal; an assistant must not do this for you")
        phrase = input(f'若以上属实，请由说话人本人输入  {CONSENT_PHRASE}  : ').strip()
    if phrase.strip() != CONSENT_PHRASE:
        raise Fail("确认语句不符，未创建档案 / confirmation phrase mismatch; profile not created")
    dst = out.parent / (out.stem + ".reference.wav")
    subprocess.run([require("ffmpeg"), "-v", "error", "-y", "-i", str(ref), "-vn", "-ac", "1", "-ar", "24000",
                    "-c:a", "pcm_s16le", str(dst)], check=True)
    profile = {"schema": 1, "reference_file": dst.name, "reference_sha256": sha256_file(dst),
               "reference_text": args.ref_text or None,
               "consent": {"speaker_is_user": True, "statement_zh": CONSENT_STATEMENT_ZH,
                           "statement_en": CONSENT_STATEMENT_EN,
                           "confirmed_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}}
    out.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"profile": str(out), "reference": str(dst), "sha256": profile["reference_sha256"]},
                     ensure_ascii=False, indent=2))
    return 0


def load_profile(path):
    path = Path(path)
    p = json.loads(path.read_text(encoding="utf-8"))
    c = p.get("consent") or {}
    if p.get("schema") != 1 or not c.get("speaker_is_user") or not c.get("confirmed_at_utc"):
        raise Fail("档案缺少本人声明，请先运行 `vidflow cloud-voice init` / consent missing; run init first")
    ref = path.parent / p["reference_file"]
    if not ref.is_file() or sha256_file(ref) != p["reference_sha256"]:
        raise Fail("参考音频与声明时不一致（缺失或被替换），请重新 init / reference audio changed since consent")
    return p, ref


# ------------------------------------------------------------------ text
def is_zh(text):
    return bool(CJK.search(text))


def check_text(text):
    if re.search(r"[\[\]<>]|https?://", text):
        raise Fail("文案里不能有方括号、尖括号或网址 / no [], <>, or URLs in the script")
    if is_zh(text) and re.search(r"[()（）]", text):
        raise Fail("中文文案里不要写括号（括号可能被模型当成语气指令读出来）/ no parentheses in Chinese text")


def split_text(text, max_units=120):
    """Sentence-level segments with pauses. Short fragments are merged into the previous sentence."""
    check_text(text)
    zh = is_zh(text)
    rows = []
    for para in re.split(r"\n\s*\n", text.strip()):
        para = " ".join(para.split())
        sents = [s for s in re.split(r"(?<=[。！？!?；;])" if zh else r"(?<=[.!?])\s+", para) if s.strip()]
        merged = []
        for s in sents:
            n = lambda t: len(CJK.findall(t)) + len(re.findall(r"[A-Za-z0-9]+", t)) if zh else len(t.split())
            if n(s) > max_units:
                raise Fail("有一句太长，请拆成几个短句 / a sentence is too long, split it")
            if merged and n(merged[-1]) < (6 if zh else 3):
                merged[-1] += ("" if zh else " ") + s.strip()
            else:
                merged.append(s.strip())
        for s in merged:
            rows.append({"text": s, "pause_ms": 260 if zh else 300})
        if rows:
            rows[-1]["pause_ms"] = 520 if zh else 600
    if not rows:
        raise Fail("文案为空 / empty script")
    rows[-1]["pause_ms"] = 0
    for i, r in enumerate(rows, 1):
        r["index"] = i
    if len(rows) > 48:
        raise Fail("一次最多 48 句，请分成多次 / at most 48 sentences per run")
    return rows


# ------------------------------------------------------------------ kaggle
def STATUS_LINE_MISSING(args, text):
    """`kaggle ... status` prints network errors but exits 0, so a missing status line also counts as a failure."""
    return args[:2] in (("kernels", "status"), ("datasets", "status")) and not (
        STATUS.search(text) or text.strip().splitlines()[-1:] == ["ready"] or "not found" in text.lower())


class Kaggle:
    def __init__(self, user):
        self.bin = os.environ.get("KAGGLE_BIN") or shutil.which("kaggle") or "kaggle"
        self.user = user
        self.retry_wait = float(os.environ.get("VIDFLOW_RETRY_WAIT", "10"))

    def __call__(self, *args, check=True):
        for attempt in range(6):          # transient proxy / network errors are retried, real errors are not
            r = subprocess.run([self.bin, *args], capture_output=True, text=True)
            text = r.stdout + r.stderr
            if not (r.returncode or STATUS_LINE_MISSING(args, text)) or not NET.search(text) or attempt == 5:
                break
            time.sleep(self.retry_wait)
        if check and r.returncode:
            raise Fail("kaggle " + " ".join(args[:2]) + " 失败 / failed: " + (r.stderr or r.stdout)[-600:])
        return (r.stdout + r.stderr).strip()


def kaggle_username(explicit):
    if explicit:
        return explicit
    if os.environ.get("KAGGLE_USERNAME"):
        return os.environ["KAGGLE_USERNAME"]
    cfg = Path.home() / ".kaggle" / "kaggle.json"
    if cfg.is_file():
        try:                                   # only the username field is read
            return json.loads(cfg.read_text(encoding="utf-8")).get("username")
        except (OSError, ValueError):
            return None
    return None


def build_workdir(work, user, profile, ref, rows, args):
    job = {"run_id": uuid.uuid4().hex, "model": MODEL, "reference_file": "reference.wav",
           "reference_text": profile.get("reference_text"), "cfg_value": args.cfg, "inference_timesteps": 10,
           "segments": rows}
    jdir, kdir = work / "job", work / "kernel"
    jdir.mkdir(parents=True)
    kdir.mkdir()
    shutil.copy(ref, jdir / "reference.wav")
    (jdir / "job.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
    (jdir / "dataset-metadata.json").write_text(json.dumps(
        {"title": DATASET_SLUG, "id": f"{user}/{DATASET_SLUG}", "licenses": [{"name": "other"}]}), encoding="utf-8")
    shutil.copy(HERE / "kernel_run.py", kdir / "run.py")
    (kdir / "kernel-metadata.json").write_text(json.dumps({
        "id": f"{user}/{KERNEL_SLUG}", "title": KERNEL_SLUG, "code_file": "run.py", "language": "python",
        "kernel_type": "script", "is_private": True, "enable_gpu": True, "enable_internet": True,
        "dataset_sources": [f"{user}/{DATASET_SLUG}"], "competition_sources": [], "kernel_sources": [],
        "model_sources": []}), encoding="utf-8")
    return job, jdir, kdir


def wait_dataset(kg, slug, tries=90):
    for _ in range(tries):
        if kg("datasets", "status", slug, check=False).splitlines()[-1:] == ["ready"]:
            return
        time.sleep(10)
    raise Fail("云端数据集 15 分钟未就绪 / dataset not ready after 15 min: " + slug)


STATUS = re.compile(r'has status "KernelWorkerStatus\.(\w+)"', re.I)
NET = re.compile(r"max retries|proxyerror|sslerror|connectionpool|timed out|connection (reset|refused|aborted)"
                 r"|temporary failure|name resolution|bad gateway|\b50[234]\b", re.I)


def wait_kernel(kg, kn, args):
    """Poll until COMPLETE. Network hiccups are retried; only a real ERROR/CANCEL state fails the run."""
    start, last, queued_since, net_since, unknown = time.time(), "", None, None, 0
    warned_q = 0
    while time.time() - start < CLOUD_CAP + args.max_queue_minutes * 60 + 600:
        time.sleep(args.poll_seconds)
        raw = kg("kernels", "status", kn, check=False)
        m = STATUS.search(raw)
        if not m:
            if not raw or NET.search(raw):
                net_since = net_since or time.time()
                if time.time() - net_since > 180 and int(time.time() - net_since) % 600 < args.poll_seconds + 1:
                    say("本机连不上 Kaggle（网络/代理问题），云端任务可能仍在进行，继续重试 / cannot reach Kaggle, still retrying")
            else:
                unknown += 1
                if unknown >= 10:
                    raise Fail("无法识别 kaggle 状态输出 / unrecognised status output: " + raw[-300:])
            continue
        net_since, unknown = None, 0
        state = m.group(1).upper()
        if state != last:
            say(f"{int(time.time() - start)} 秒：{state}")
            last = state
        if state == "COMPLETE":
            return
        if state == "ERROR" or state.startswith("CANCEL"):
            raise Fail("云端任务失败 / kernel failed: " + state)
        if state == "QUEUED":
            queued_since = queued_since or time.time()
            waited = (time.time() - queued_since) / 60
            if waited >= 10 * (warned_q + 1):
                warned_q += 1
                say(f"已在 Kaggle GPU 队列里排了 {waited:.0f} 分钟（不要重复提交、不要换号；请确认账号已做手机验证、本周还有 GPU 额度）")
            if waited > args.max_queue_minutes:
                raise Fail(f"排队超过 {args.max_queue_minutes} 分钟，已放弃（会删除排队中的云端任务）/ queue limit exceeded")
        else:
            queued_since = None
    raise Fail("云端任务超时 / timed out")


def abandon(kg, kn, ds, args):
    """After a failed or interrupted run: a still-queued kernel would hold a GPU slot, so remove it."""
    st = STATUS.search(kg("kernels", "status", kn, check=False))
    if st and st.group(1).upper() == "QUEUED":
        kg("kernels", "delete", kn, "-y", check=False)
        say("已删除仍在排队的云端任务，避免占着 GPU 名额 / removed the queued kernel")
    say(f"云端可能还留有你的私密数据集 {ds}（含参考音和文案）；需要时用 --cleanup 重跑，或 `kaggle datasets delete {ds}` 手动删除")


def cmd_run(args):
    profile, ref = load_profile(args.profile)
    text = Path(args.script).read_text(encoding="utf-8")
    rows = split_text(text)
    output = Path(args.output).expanduser().resolve()
    if output.suffix.lower() != ".wav":
        raise Fail("成品必须是 .wav")
    if output.exists():
        raise Fail(f"成品已存在，不覆盖：{output}")
    user = kaggle_username(args.kaggle_user)
    if not user and not args.dry_run:
        raise Fail("不知道你的 Kaggle 用户名：用 --kaggle-user，或设环境变量 KAGGLE_USERNAME / pass --kaggle-user")
    user = user or "<your-kaggle-username>"
    plan = {"model": MODEL, "kaggle_user": user, "segments": len(rows), "language": "zh" if is_zh(text) else "en",
            "output": str(output), "cloud_time_cap_seconds": CLOUD_CAP,
            "uses_reference_text": bool(profile.get("reference_text"))}

    keep = Path(args.workdir).resolve() if args.workdir else None
    tmp_ctx = None
    if keep:
        work = keep
        work.mkdir(parents=True, exist_ok=False)
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="vidflow-cv-")
        work = Path(tmp_ctx.name)
    try:
        job, jdir, kdir = build_workdir(work, user, profile, ref, rows, args)
        if args.dry_run:
            print(json.dumps({**plan, "status": "dry_run_ok_nothing_uploaded",
                              "would_run": ["kaggle datasets create/version (private)", "kaggle kernels push (GPU)",
                                            "kaggle kernels status (poll)", "kaggle kernels output"],
                              "workdir": str(work) if keep else "(temporary, removed on exit; use --workdir to keep)",
                              "segments_preview": [r["text"] for r in rows[:3]]}, ensure_ascii=False, indent=2))
            return 0
        got = run_cloud(Kaggle(user), user, job, jdir, kdir, work, args)
        shutil.copy(got / "out" / "result.wav", output)
        summary = json.loads((got / "out/summary.json").read_text(encoding="utf-8"))
        rec = {**plan, "status": "ok", "audio_sha256": sha256_file(output),
               "duration": summary.get("duration"), "gpu": summary.get("gpu"),
               "model_load_and_generate_seconds": summary.get("seconds"),
               "note": "没有自动识别比对：请自己完整听一遍，重点听多音字和数字 / not auto-verified: listen to it yourself"}
        output.with_suffix(".json").write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(rec, ensure_ascii=False, indent=2))
        return 0
    finally:
        if tmp_ctx:
            tmp_ctx.cleanup()


def run_cloud(kg, user, job, jdir, kdir, work, args):
    ds, kn = f"{user}/{DATASET_SLUG}", f"{user}/{KERNEL_SLUG}"
    lock = None
    try:
        import fcntl
        lockdir = Path.home() / ".cache" / "vidflow"
        lockdir.mkdir(parents=True, exist_ok=True)
        lock = open(lockdir / "cloud-voice.lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX)         # one run at a time on this machine
    except ImportError:
        pass
    old = STATUS.search(kg("kernels", "status", kn, check=False))
    if old and old.group(1).upper() == "QUEUED":     # we hold the local lock, so this is a leftover of an earlier run
        kg("kernels", "delete", kn, "-y", check=False)
        say("发现上次遗留、仍在排队的同名云端任务，已删除 / removed a leftover queued kernel from an earlier run")
        time.sleep(10)
    say("上传私密数据集（含你的参考音和文案）/ uploading private dataset")
    if "ready" in kg("datasets", "status", ds, check=False):
        kg("datasets", "version", "-p", str(jdir), "-m", time.strftime("%Y%m%d-%H%M%S"), "-d")
    else:
        kg("datasets", "create", "-p", str(jdir))
    time.sleep(args.poll_seconds)
    wait_dataset(kg, ds)
    push = ["kernels", "push", "-p", str(kdir), "-t", str(CLOUD_CAP)]
    if args.accelerator:
        push += ["--accelerator", args.accelerator]       # newer kaggle CLIs; pins the GPU type instead of "whatever is default"
    out = kg(*push, check=False)
    if args.accelerator and "unrecognized arguments" in out.lower():     # older kaggle CLI without --accelerator
        out = kg(*push[:-2], check=False)
    if "successfully pushed" not in out.lower():     # quota exhaustion etc. may still exit 0
        if "maximum batch gpu session count" in out.lower():
            raise Fail("你的 Kaggle 账号 GPU 名额被占满（可能有旧任务还在排队/运行）。先用 `kaggle kernels list --mine` "
                       "查看并停掉旧任务 / GPU session slots are full; stop old kernels first")
        raise Fail("云端任务没有启动 / kernel did not start: " + out[-400:])
    say("云端 GPU 任务已启动，等待完成（排队时间由 Kaggle 决定，可能很久）/ kernel started; queue time is up to Kaggle")
    try:
        wait_kernel(kg, kn, args)
    except BaseException:
        abandon(kg, kn, ds, args)
        raise
    got = work / "got"
    kg("kernels", "output", kn, "-p", str(got))
    sf = got / "out" / "summary.json"
    if not sf.exists():
        raise Fail("没有取回 summary.json / no summary.json in output")
    summary = json.loads(sf.read_text(encoding="utf-8"))
    if summary.get("run_id") != job["run_id"]:
        raise Fail("取回的不是本次任务的结果（运行编号不一致），已丢弃 / run_id mismatch; discarded")
    if not summary.get("ok"):
        raise Fail("云端生成失败 / generation failed: " + str(summary.get("error", ""))[-500:])
    if args.cleanup:
        kg("kernels", "delete", kn, "-y", check=False)
        kg("datasets", "delete", ds, "-y", check=False)
        say("已请求删除云端任务和数据集 / cleanup requested")
    return got


def add_arguments(ap):
    sub = ap.add_subparsers(dest="cv_cmd", required=True)
    i = sub.add_parser("init", help="用你本人的声音建档案并声明本人同意 / create a consent-bound voice profile")
    i.add_argument("--ref", required=True, help="你本人的参考音频（5–30 秒干净人声） / your own reference audio")
    i.add_argument("--ref-text", help="参考音里说的原话（可选，填了更像）")
    i.add_argument("--out", default="voice_profile.json")
    i.add_argument("--consent-phrase", help=argparse_suppress())
    r = sub.add_parser("run", help="云端生成配音 / generate voice-over on Kaggle")
    r.add_argument("--profile", required=True)
    r.add_argument("--script", required=True, help="文案 txt")
    r.add_argument("--output", required=True, help="输出 wav（不覆盖已有文件）")
    r.add_argument("--kaggle-user", help="你的 Kaggle 用户名（默认读 KAGGLE_USERNAME 或 ~/.kaggle/kaggle.json）")
    r.add_argument("--cfg", type=float, default=2.0, help="cfg_value，1.0–3.0")
    r.add_argument("--dry-run", action="store_true", help="只生成任务文件并打印计划，不联网、不上传")
    r.add_argument("--workdir", help="保留任务文件的目录（需不存在）")
    r.add_argument("--cleanup", action="store_true", help="成功后请求删除云端的任务和数据集")
    r.add_argument("--accelerator", default="NvidiaTeslaT4", help="GPU 类型（kaggle kernels push --accelerator），默认 NvidiaTeslaT4；填空字符串则交给 Kaggle 默认")
    r.add_argument("--max-queue-minutes", type=int, default=90, help="在 Kaggle GPU 队列里最多等多久，超过就放弃并删除排队任务（默认 90）")
    r.add_argument("--poll-seconds", type=int, default=20, help=argparse_suppress())


def argparse_suppress():
    import argparse
    return argparse.SUPPRESS


def run(args):
    try:
        return cmd_init(args) if args.cv_cmd == "init" else cmd_run(args)
    except Fail as e:
        print("[cloud-voice] 失败 / failed: " + str(e), file=sys.stderr)
        return 1
