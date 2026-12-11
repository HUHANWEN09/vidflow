# vidflow

做短视频用的一组小工具，**只依赖 numpy 和 ffmpeg**，命令行一个入口：`vidflow <工具>`。
版本 v0.1.4 · MIT 许可证 · [English summary below](#english-summary)

| 工具 | 干什么 | 本机能跑 |
|---|---|---|
| `voice-splice` | 给配音插停顿 / 删停顿：切点自动找到附近最安静处，两侧淡入淡出，插入的停顿用这条配音自己的底噪填充（不用数字静音），返回实际切点 | ✅ 秒级 |
| `cutscan` | 检查配音里「切口有声」：数字静音两侧电平过高，说明在说话中间硬切了，会听到咔哒或卡顿 | ✅ 秒级 |
| `qa` | 成片机检：分辨率/帧率/编码、首帧不黑、黑帧、画面静止、镜头过短、响度与真峰值、长静默 | ✅ 秒级 |
| `foley` | 代码合成拟音（22 种物理动作声：纸撕、落地、咔哒、叮、碎裂…），固定种子，同一事件表永远出同一段声音，无任何外部采样 | ✅ 秒级 |
| `bgm` | 代码生成配乐铺底（3 种风格、5 个调），全程铺底不断档，同时输出精确到毫秒的拍点表 | ✅ 秒级 |
| `clean` | 无损清理 MP4/MOV/M4V 里**可写的**容器和轨道标签，核对媒体流未变、可完整解码后才输出 | ✅ 秒级 |
| `cloud-voice` | 用**你本人的声音**、在**你自己的 Kaggle 账号**的 GPU 上生成配音 | ⚠️ 需自备已完成手机验证的 Kaggle，见下 |

## 安装

需要 Python ≥ 3.9 和 `ffmpeg`/`ffprobe`（在 PATH 里）。

```bash
git clone https://github.com/HUHANWEN09/vidflow.git && cd vidflow
python3 -m venv .venv && . .venv/bin/activate
pip install -e .            # 装好后直接用 `vidflow ...`
pip install -e ".[cloud]"   # 如果要用 cloud-voice：同时装官方 kaggle 命令行（及它漏声明的依赖 six）
# 或者不安装：在仓库根目录用 `python3 -m vidflow ...`（需要已装 numpy）
```

跑一遍所有示例（全部用合成数据，不含任何真实录音或他人素材，几秒内完成）：

```bash
bash examples/run_examples.sh      # 每个工具跑一遍
bash examples/pipeline.sh          # 串成一条 10 秒合成成片：切口 → 配乐 → 拟音 → 混音 → qa → clean
python3 -m unittest discover -s tests -v
```

## 用法

### voice-splice：配音插/删停顿
```bash
# 在 1.35 秒附近插入 0.4 秒停顿，在 3.7 秒附近删掉 0.2 秒
vidflow voice-splice voice.wav out.wav --edit 1.35:-0.4 --edit 3.7:0.2
# 或把编辑表放进 JSON：[[1.35, -0.4], [3.7, 0.2]]
vidflow voice-splice voice.wav out.wav --edits edits.json
```
长度为负＝插入，为正＝删除。输出是单声道 48 kHz 16 bit WAV；报告里的 `source_sec` 是**实际**切点（和你给的位置有几十毫秒差别），做字幕/画面对齐时用它，代码里的 `voice_splice.time_map()` 可把源时间换算成成品时间。
报告里 `loud_cut: true`（命令退出码 1）表示切口两侧电平高于 -35 dB，说明这个位置不够静，换个位置或自己听一遍。
建议：句中不要插停顿；交付前再用 `cutscan` 过一遍。

### cutscan
```bash
vidflow cutscan voice.wav [--min-ms 50] [--loud-db -35] [--json]
```
有「切口有声」命中时退出码为 1。

### qa
```bash
vidflow qa final.mp4 --orientation vertical        # vertical | horizontal | any
vidflow qa final.mp4 --thresholds my_thresholds.json --json report.json
```
所有阈值都能覆盖（把要改的键写进 JSON 即可）：

```json
{"fps": 25, "codec": null, "lufs": -16, "freeze_max_sec": 2.0, "orientation_size": {"vertical": [720, 1280]}}
```
`fps` / `codec` 设为 `null` 跳过该项。默认值（1080×1920、30 fps、-14±1 LUFS、真峰值 ≤ -1 dBTP、首帧亮度 ≥ 20、静止 ≤ 1.5 s、镜头 ≥ 1 s、静默 < 3 s）只是经验起点，不是任何平台的官方要求，请按你自己的发布渠道调整。
退出码：0 无 FAIL（可有 WARN）；1 有 FAIL。

### foley
```bash
vidflow foley --list
vidflow foley --events events.json --out foley.wav
```
```json
{"duration": 4, "events": [{"t": 0.2, "kind": "tok", "gain": 0.9}, {"t": 1.4, "kind": "ding", "pitch": 1.0}]}
```
输出 48 kHz 立体声，峰值留余量，不做响度归一化，由你的混音步骤定电平。

### bgm
```bash
vidflow bgm --bpm 110 --dur 20 --style apple_pulse --key A_minor --out bgm.wav --grid beat_grid.json
```
风格 `playful_marimba | apple_pulse | dark_cinema`；`--mute-ranges "11.6-12.1"` 留真静音，`--dropouts` 留自然空拍，`--no-pad` 关掉全程铺底。

### clean
```bash
vidflow clean in.mp4 -o out.mp4        # 默认写新文件，不动原文件
vidflow clean in.mp4 --in-place        # 全部核对通过后才原子覆盖
```
**范围**：只清除容器和媒体轨里可写的标签（title、comment、encoder、章节等）。不处理画面上的可见水印，不声称清除画面/音频里的隐形标记或编码流中的特征，不会伪造拍摄设备信息，也不保证任何平台如何识别你的文件。任何一步核对不过都会保留原文件并报错。

### cloud-voice：用你自己的声音和你自己的 Kaggle 账号配音

> **先说清楚：**
> 1. 参考音必须是**你本人**的声音，且由你本人同意。不要克隆、模仿别人的声音，不要用它冒充他人或做欺骗性内容。工具会要求你在终端里**亲自**输入确认语句才会建档案；AI 助手不应替你声明。本仓库不带任何预置声音。
> 2. Kaggle 是第三方服务：你需要**自己**注册账号、自己完成验证、**自己阅读并同意** Kaggle 的服务条款和使用规则；免费额度、GPU 类型、是否需要手机验证等都由 Kaggle 决定，可能随时变化。本工具只用你自己的**一个**账号，不提供也不支持换号或多账号轮换。
> 3. **Kaggle 账号必须先在 Settings 里完成手机验证**，否则用不了 GPU 和联网，任务可能一直停在 `QUEUED`。开跑前也先确认本周还有 GPU 额度。第一次请用一两句话的短文案试跑，并先 `--dry-run`。
> 4. 模型是公开的 [VoxCPM](https://github.com/OpenBMB/VoxCPM)（`openbmb/VoxCPM2`，代码许可证 Apache-2.0），它的模型权重许可、使用限制请你自己到官方页面确认。

准备：

```bash
pip install ".[cloud]"              # 官方 kaggle 命令行；若报 "No module named six"，再 pip install six
# 在你自己的 Kaggle 账号设置里创建 API 令牌（Settings → API），然后二选一：
#   export KAGGLE_API_TOKEN=<令牌>        # 只对当前终端有效
#   或把令牌存进 ~/.kaggle/access_token（权限 600）
# 用户名通过 --kaggle-user、环境变量 KAGGLE_USERNAME 或 ~/.kaggle/kaggle.json 提供
# 令牌等同密码：不要贴进聊天、日志、代码或提交
```

使用：

```bash
# 1) 建档案（一次）：给一段你本人 5–30 秒的干净人声；终端里会让你输入确认语句
vidflow cloud-voice init --ref my_voice.wav --ref-text "参考音里说的原话（可选，填了更像）" --out voice_profile.json

# 2) 预演（不联网、不上传）
vidflow cloud-voice run --profile voice_profile.json --script script.txt --output voice.wav --dry-run

# 3) 正式生成（上传到你自己 Kaggle 账号下的私密数据集，提交 GPU 脚本，取回后写出 voice.wav）
vidflow cloud-voice run --profile voice_profile.json --script script.txt --output voice.wav --kaggle-user 你的用户名
```
- 文案按句拆开，一次最多 48 句；中文里不要写括号、方括号、网址。
- 云端运行设了 1 小时的硬上限；`--cleanup` 会在成功后请求删除云端的任务和数据集。
- **排队时间由 Kaggle 决定**，可能几分钟，也可能很久（实测见下）。默认最多排 90 分钟（`--max-queue-minutes`），超时会放弃并删除排队中的任务，不会占着你的 GPU 名额；排队期间不要重复提交，也不要换账号。
- 本机网络或代理偶尔断线只会提示并继续重试，不会被当成云端失败。
- 成品不会覆盖已有文件；取回结果要核对运行编号，对不上就丢弃。
- **没有自动识别比对**：请自己完整听一遍，重点听多音字（重、还、长、行、发、数、得、了……）和数字；有歧义就换个说法重配，不要靠后期补单句。
- 参考音档案和声明文件（`voice_profile.json`、`*.reference.wav`）已在 `.gitignore` 里，不要提交到公开仓库。

### 实测记录（cloud-voice，2026-12-11）
在全新的 Python 3.15 虚拟环境里，用一个已完成手机验证、有 GPU 周额度的账号真实跑通：

| 任务 | GPU | 排队 | 云端运行 | 其中装模型 + 生成 | 端到端 | 成品 |
|---|---|---|---|---|---|---|
| 中文 3 句 | Kaggle T4（见下） | 不到 22 秒 | 约 2.7 分钟 | 88.5 秒 | 249 秒 | 6.28 秒，48 kHz 单声道 |
| 英文 2 句 | Tesla T4 | 约 12 分钟 | 约 2.7 分钟 | 89.8 秒 | 971 秒 | 6.06 秒，48 kHz 单声道 |

- 中文那次的脚本版本还没记录 GPU 型号（两次都指定 `NvidiaTeslaT4`）；现在成品旁的 `.json` 会写 `gpu` 和耗时。
- 脚本跑完任务状态变为 `COMPLETE`，批处理会话随即结束、不空转；`--cleanup` 之后账号里没有残留的任务和数据集。
- 识别比对（另外用云端 faster-whisper small 单独做的，**不是** vidflow 自带功能）：中文按无声调拼音比 27 字差 0，英文 16 词差 0。声调和听感机器查不出来（识别结果里「要」写成了同音的「腰」），仍要自己听。样本很短，长文案没有实测。
- **排队时间由 Kaggle 决定**：此前一天在另一个账号上 3 次提交（分两个时段）都排队 90 分钟以上没开跑，原因没查清。任务一直 `QUEUED` 时，先检查自己账号的手机验证和 GPU 周额度、换个时段再试；不要重复提交，也不要靠换号来绕。

## 目录结构
```
vidflow/            工具源码（cli.py 是统一入口；cloud_voice/ 含本机驱动和云端脚本）
examples/           合成数据生成器、事件表示例、run_examples.sh、pipeline.sh（把各工具串成一条 10 秒成片）
tests/              冒烟测试（含假 kaggle 命令）
```

## 已知限制
- `voice-splice` 输出固定为单声道 48 kHz；`clean` 不接受带封面/字幕/数据轨的文件（避免静默丢内容）；`qa` 的镜头检测基于场景变化阈值，渐变转场可能漏检。
- 这些工具给出的是机检结果，不替代你自己看片、听片。

---

## English summary

**vidflow** is a small toolbox for short-video production. It needs only Python ≥ 3.9, numpy and ffmpeg/ffprobe. One entry point: `vidflow <tool>` (or `python3 -m vidflow <tool>`).

- `voice-splice` – insert/delete pauses in a voice-over; cuts snap to the quietest spot nearby, get 8 ms fades, and inserted pauses are filled with the recording's own room tone (no digital silence). Returns the actual cut points.
- `cutscan` – flags cuts made in the middle of speech (loud level on either side of a digital-silence run).
- `qa` – automatic checks on a finished video: size/fps/codec, non-black first frame, black frames, frozen picture, too-short shots, loudness / true peak, long silences. All thresholds are overridable; the defaults are only a starting point.
- `foley` – 22 code-synthesised sound effects, deterministic, no samples.
- `bgm` – deterministic code-generated background music with a continuous pad and a beat grid JSON.
- `clean` – lossless removal of writable container/track metadata tags from MP4/MOV/M4V, verified (streams identical, full decode) before output. It does not touch visible watermarks and makes no claim about invisible markers or how any platform identifies a file.
- `cloud-voice` – voice-over in **your own voice** on **your own Kaggle account's** GPU. You must register with Kaggle yourself and accept its terms; the reference audio must be your own voice and you must personally confirm consent in the terminal. One account only, no rotation. The cloud script was verified on a real Kaggle Tesla T4 on 2026-12-11 (short Chinese and English scripts, about 3 minutes of cloud run time each; queueing took from seconds to 12 minutes). Your Kaggle account must be phone-verified (Settings), otherwise GPU jobs may stay queued – start with a one-sentence script and `--dry-run`. There is no automatic transcript check; listen to the result yourself.

```bash
pip install -e .
bash examples/run_examples.sh      # runs every tool on synthetic data
python3 -m unittest discover -s tests -v
```

Licence: MIT. Third-party components used by `cloud-voice` (VoxCPM, Kaggle CLI, their models/terms) are governed by their own licences and terms.
