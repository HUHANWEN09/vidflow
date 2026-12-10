#!/usr/bin/env bash
# Run every tool once on synthetic data. Needs: python3, numpy, ffmpeg/ffprobe on PATH.
# 每个工具跑一遍最小示例（全部用合成数据，几秒内完成）。不需要先 pip install；装过也行。
set -u
cd "$(dirname "$0")"
export PYTHONPATH="$(cd .. && pwd)${PYTHONPATH:+:$PYTHONPATH}"
VF="python3 -m vidflow"
step() { printf '\n==== %s ====\n' "$1"; }

step "0. 生成合成演示数据 / make synthetic demo data"
python3 make_demo_data.py || exit 1

step "1. cutscan：硬切的配音应报警（退出码 1）/ hard-cut voice should be flagged"
$VF cutscan out/voice_hardcut.wav; printf "exit=%s\n" "$?"

step "2. voice-splice：在静处插 0.4 秒停顿、删 0.2 秒 / insert and delete pauses"
$VF voice-splice out/voice.wav out/voice_spliced.wav --edits voice_edits.json; printf "exit=%s\n" "$?"

step "3. cutscan：处理后的配音应通过（退出码 0）/ spliced voice should pass"
$VF cutscan out/voice_spliced.wav; printf "exit=%s\n" "$?"

step "4. foley：5 个拟音事件 → 立体声 wav / foley events to wav"
$VF foley --events foley_events.json --out out/foley.wav

step "5. bgm：8 秒配乐 + 拍点表 / 8 s background music with beat grid"
$VF bgm --bpm 110 --dur 8 --style apple_pulse --key A_minor --out out/bgm.wav --grid out/beat_grid.json

step "6. qa：good.mp4 应通过（退出码 0）/ should pass"
$VF qa out/good.mp4 | python3 -c "import json,sys; r=json.load(sys.stdin); print('ok =', r['ok'], '| FAIL', r['fail_count'], '| WARN', r['warn_count']); [print(' ', c['status'], c['name'], '-', c['detail']) for c in r['checks']]"
printf "exit=%s\n" "${PIPESTATUS[0]}"

step "7. qa：bad.mp4 应失败（退出码 1）/ should fail"
$VF qa out/bad.mp4 | python3 -c "import json,sys; r=json.load(sys.stdin); print('ok =', r['ok'], '| FAIL', r['fail_count'], '| WARN', r['warn_count']); [print(' ', c['status'], c['name'], '-', c['detail']) for c in r['checks']]"
printf "exit=%s\n" "${PIPESTATUS[0]}"

step "8. clean：清理 tagged.mp4 的元数据（输出新文件）/ metadata cleanup"
printf -- "-- before:\n"; ffprobe -v error -show_entries format_tags -of default=nw=1 out/tagged.mp4
$VF clean out/tagged.mp4 -o out/tagged.clean.mp4; printf "exit=%s\n" "$?"
printf -- "-- after:\n"; ffprobe -v error -show_entries format_tags -of default=nw=1 out/tagged.clean.mp4

step "9. cloud-voice：只做 dry-run（不联网、不上传、不跑 GPU）/ dry-run only"
python3 - <<'PY'
import numpy as np, wave
sr = 24000; t = np.arange(sr * 6) / sr
x = 0.2 * np.sin(2 * np.pi * 180 * t) * (1 + 0.3 * np.sin(2 * np.pi * 3 * t))   # synthetic tone, NOT a voice
w = wave.open("out/not_a_voice.wav", "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
w.writeframes((x * 32767).astype("<i2").tobytes()); w.close()
PY
printf '大家好，这是一段测试文案。我们只做预演，不会上传任何东西。\n' > out/script.txt
$VF cloud-voice init --ref out/not_a_voice.wav --out out/voice_profile.json --consent-phrase "I AM THE SPEAKER AND I CONSENT" >/dev/null \
  && printf "%s\n" "(演示用合成音，仅为走通流程；真实使用必须是你本人的声音，由你本人在终端输入确认语句)"
$VF cloud-voice run --profile out/voice_profile.json --script out/script.txt --output out/voice_cloud.wav --dry-run
