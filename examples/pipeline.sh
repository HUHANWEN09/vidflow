#!/usr/bin/env bash
# Chain the tools into one 10-second vertical film, using only synthetic inputs (no real voice, no third-party media).
# 用合成素材把工具串成一条 10 秒竖屏成片：配音切口 → 配乐 → 拟音 → 混音 → 合成 → 质检 → 清理。
# Needs: python3, numpy, ffmpeg/ffprobe. Output: examples/out/pipeline/final.clean.mp4
set -eu
cd "$(dirname "$0")"
export PYTHONPATH="$(cd .. && pwd)${PYTHONPATH:+:$PYTHONPATH}"
VF="python3 -m vidflow"
O=out/pipeline; rm -rf "$O"; mkdir -p "$O"
step() { printf '\n==== %s ====\n' "$1"; }

step "0. 合成素材：配音（合成嗡声，不是真人）+ 无声画面 / synthetic voice + silent picture"
python3 make_demo_data.py >/dev/null
cp out/voice.wav "$O/voice.wav"
ffmpeg -v error -y -f lavfi -i "testsrc2=s=1080x1920:r=30:d=10" -c:v libx264 -preset ultrafast -crf 28 -pix_fmt yuv420p "$O/picture.mp4"

step "1. voice-splice：在第一个停顿里插 0.4 秒、在第四个停顿里删 0.2 秒"
$VF voice-splice "$O/voice.wav" "$O/voice_gapped.wav" --edits voice_edits.json | python3 -c "import json,sys; r=json.load(sys.stdin); print('实际切点', [e['source_sec'] for e in r['edits']], '| loud_cut', [e['loud_cut'] for e in r['edits']])"

step "2. cutscan：处理后的配音 0 命中"
$VF cutscan "$O/voice_gapped.wav"

step "3. bgm：10 秒配乐铺底 + 拍点表"
$VF bgm --bpm 100 --dur 10 --style playful_marimba --key D_minor --out "$O/bgm.wav" --grid "$O/beat_grid.json"

step "4. foley：画面动作对应的拟音"
cat > "$O/foley_events.json" <<'J'
{"duration": 10, "events": [
  {"t": 1.00, "kind": "pop",   "gain": 0.8},
  {"t": 3.00, "kind": "click", "gain": 0.8, "pan": -0.3},
  {"t": 5.00, "kind": "ding",  "gain": 0.6},
  {"t": 7.50, "kind": "thud",  "gain": 0.8}
]}
J
$VF foley --events "$O/foley_events.json" --out "$O/foley.wav"

step "5. 混音：人声为主，配乐约低 14 dB，拟音约低 8 dB，整片调到约 -14 LUFS"
ffmpeg -v error -y -i "$O/voice_gapped.wav" -i "$O/bgm.wav" -i "$O/foley.wav" -filter_complex \
  "[0:a]adelay=1000|1000,apad=whole_dur=10,pan=stereo|c0=c0|c1=c0[v];\
   [1:a]volume=-14dB[m];[2:a]volume=-8dB[f];\
   [v][m][f]amix=inputs=3:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=7[a]" \
  -map "[a]" -ar 48000 -t 10 "$O/mix.wav"

step "6. 合成：画面 + 混音 → H.264/AAC"
ffmpeg -v error -y -i "$O/picture.mp4" -i "$O/mix.wav" -map 0:v -map 1:a -c:v copy -c:a aac -b:a 160k -shortest "$O/final.mp4"

step "7. qa：成片机检（应通过）"
$VF qa "$O/final.mp4" --orientation vertical | python3 -c "import json,sys; r=json.load(sys.stdin); print('ok =', r['ok'], '| FAIL', r['fail_count'], '| WARN', r['warn_count']); [print(' ', c['status'], c['name'], '-', c['detail']) for c in r['checks']]"

step "8. clean：清理元数据，输出新文件"
$VF clean "$O/final.mp4" -o "$O/final.clean.mp4" | python3 -c "import json,sys; r=json.loads(sys.stdin.readline()); print('ok =', r['ok'], '| removed', r['removed_container_tags'])"
printf '\n完成：%s\n' "$O/final.clean.mp4"
