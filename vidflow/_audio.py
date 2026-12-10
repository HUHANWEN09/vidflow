"""Shared audio helpers (decode through ffmpeg, write 16-bit PCM WAV)."""
import shutil
import subprocess
import wave

import numpy as np

SR = 48000


def require(binary):
    """Return the path of an external program or raise a readable error."""
    path = shutil.which(binary)
    if not path:
        raise RuntimeError(f"找不到 {binary}，请先安装 ffmpeg（含 ffprobe）并加入 PATH / "
                           f"{binary} not found; install ffmpeg and put it on PATH")
    return path


def read_mono(path, sr=SR):
    """Decode any ffmpeg-readable file to mono float64 in [-1, 1] at ``sr``."""
    raw = subprocess.run([require("ffmpeg"), "-v", "error", "-i", str(path), "-vn", "-ac", "1",
                          "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    if raw.returncode != 0:
        raise RuntimeError("ffmpeg 解码失败 / decode failed: " + raw.stderr.decode(errors="replace")[-300:])
    return np.frombuffer(raw.stdout, np.float32).astype(np.float64)


def write_wav(path, x, sr=SR):
    """Write mono (n,) or stereo (n, 2) float array as 16-bit PCM WAV."""
    x = np.asarray(x)
    channels = 1 if x.ndim == 1 else x.shape[1]
    data = (np.clip(x, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data.tobytes())


def db(a):
    """RMS level in dBFS (-120 for empty input)."""
    return 20 * np.log10(np.sqrt(np.mean(a ** 2)) + 1e-12) if len(a) else -120.0
