# Runs on Kaggle (GPU notebook, internet enabled). Uploaded and started by `vidflow cloud-voice run`.
# 在 Kaggle 云端运行；不要在本机运行。
# Inputs : /kaggle/input/**/job.json and the reference audio next to it
# Outputs: /kaggle/working/out/result.wav and /kaggle/working/out/summary.json
import glob
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

OUT = Path("/kaggle/working/out")
OUT.mkdir(parents=True, exist_ok=True)
summary = {"ok": False, "run_id": None}


def find(name):
    hits = glob.glob("/kaggle/input/**/" + name, recursive=True)
    if not hits:
        raise FileNotFoundError("missing input: " + name)
    return Path(hits[0])


try:
    job_file = find("job.json")
    job = json.loads(job_file.read_text(encoding="utf-8"))
    summary["run_id"] = job["run_id"]
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "voxcpm", "soundfile"], check=True)

    import numpy as np
    import soundfile as sf
    from voxcpm import VoxCPM

    import torch
    summary["gpu"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else None
    print("gpu:", summary["gpu"], flush=True)
    t0 = time.time()
    model = VoxCPM.from_pretrained(job["model"], load_denoiser=False, optimize=False)
    rate = model.tts_model.sample_rate
    ref = str(job_file.parent / job["reference_file"])
    kw = {"reference_wav_path": ref, "cfg_value": job.get("cfg_value", 2.0),
          "inference_timesteps": job.get("inference_timesteps", 10)}
    if job.get("reference_text"):      # optional: what the reference clip says → closer imitation of rhythm
        kw.update(prompt_wav_path=ref, prompt_text=job["reference_text"])

    parts, rows, cursor = [], [], 0.0
    for seg in job["segments"]:
        wav = np.asarray(model.generate(text=seg["text"], **kw), dtype="float64").reshape(-1)
        dur = len(wav) / rate
        if not np.isfinite(wav).all() or dur < 0.3:
            raise ValueError(f"segment {seg['index']} produced bad audio ({dur:.2f}s)")
        pause = np.zeros(int(rate * seg.get("pause_ms", 0) / 1000))
        rows.append({"index": seg["index"], "text": seg["text"], "start": round(cursor, 3),
                     "end": round(cursor + dur, 3)})
        cursor += dur + len(pause) / rate
        parts += [wav, pause]
        print(f"segment {seg['index']}/{len(job['segments'])} ok {dur:.1f}s", flush=True)
    program = np.concatenate(parts)
    peak = float(np.max(np.abs(program))) or 1.0
    program = program / peak * 0.89          # simple peak normalisation; loudness is set in the mix stage
    sf.write(OUT / "result.wav", program, rate, subtype="PCM_24")
    summary.update(ok=True, rate=rate, duration=round(len(program) / rate, 2), segments=rows,
                   seconds=round(time.time() - t0, 1))
except Exception:
    summary["error"] = traceback.format_exc()[-2000:]
    print(summary["error"], flush=True)
(OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
