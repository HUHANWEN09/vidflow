#!/usr/bin/env python3
"""A stand-in for the `kaggle` command used by the tests: records the job and "runs" it instantly.
测试用的假 kaggle 命令：不联网，只回放接口行为（用来验证 cloud-voice 的编排逻辑，不验证真实 GPU）。"""
import json
import os
import sys
import wave
from pathlib import Path

import numpy as np

state = Path(os.environ["FAKE_KAGGLE_STATE"])
args = sys.argv[1:]
st = json.loads(state.read_text()) if state.exists() else {"calls": []}
st["calls"].append(args[:2])


def save():
    state.write_text(json.dumps(st))


def flag(name):
    return args[args.index(name) + 1]


if args[:2] in (["datasets", "create"], ["datasets", "version"]):
    st["run_id"] = json.loads((Path(flag("-p")) / "job.json").read_text())["run_id"]
    st["has_dataset"] = True
    print("Dataset uploaded")
elif args[:2] == ["datasets", "status"]:
    print("ready" if st.get("has_dataset") else "404 Not Found")
elif args[:2] == ["kernels", "push"]:
    st["pushed"] = True
    st["net_left"] = int(os.environ.get("FAKE_NET_ERRORS", "0"))
    st["queued_left"] = int(os.environ.get("FAKE_QUEUED", "0"))
    print("Kernel version 1 successfully pushed.")
elif args[:2] == ["kernels", "status"]:
    if not st.get("pushed"):
        print("404 Not Found")
    elif st["net_left"] > 0:
        st["net_left"] -= 1
        print("requests.exceptions.ProxyError: HTTPSConnectionPool(host='api.kaggle.com'): Max retries exceeded")
    elif st["queued_left"] > 0:
        st["queued_left"] -= 1
        print('user/vidflow-voice-run has status "KernelWorkerStatus.QUEUED"')
    else:
        print('user/vidflow-voice-run has status "KernelWorkerStatus.COMPLETE"')
elif args[:2] == ["kernels", "output"]:
    out = Path(flag("-p")) / "out"
    out.mkdir(parents=True, exist_ok=True)
    t = np.arange(48000) / 24000
    with wave.open(str(out / "result.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
        w.writeframes((0.2 * np.sin(2 * np.pi * 220 * t) * 32767).astype("<i2").tobytes())
    rid = "wrong" if os.environ.get("FAKE_BAD_RUN_ID") else st["run_id"]
    (out / "summary.json").write_text(json.dumps({"ok": True, "run_id": rid, "duration": 2.0}))
elif args[:2] in (["kernels", "delete"], ["datasets", "delete"]):
    if args[:2] == ["kernels", "delete"]:
        st["pushed"] = False
    print("deleted")
save()
