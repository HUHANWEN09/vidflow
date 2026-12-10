"""Smoke tests: run with  python3 -m unittest discover -s tests -v   (needs numpy + ffmpeg)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vidflow import bgm, clean, cutscan, foley, qa, voice_splice  # noqa: E402
from vidflow._audio import read_mono  # noqa: E402
from vidflow.cli import main as cli_main  # noqa: E402

HAVE_FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def make_demo(tmp):
    subprocess.run([sys.executable, str(ROOT / "examples" / "make_demo_data.py")], check=True, capture_output=True,
                   env={**os.environ, "PYTHONPATH": str(ROOT)})
    return ROOT / "examples" / "out"


def dur(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                str(path)], capture_output=True, text=True).stdout)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg/ffprobe required")
class Tools(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="vidflow-test-"))
        cls.demo = make_demo(cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_cutscan_flags_hard_cut_only(self):
        r = cutscan.scan(self.demo / "voice_hardcut.wav")
        self.assertEqual(len(r["silent_runs"]), 2)
        self.assertEqual(r["hits"], 1)
        self.assertEqual(cutscan.scan(self.demo / "voice.wav")["hits"], 0)

    def test_voice_splice_length_and_no_digital_silence(self):
        out = self.tmp / "spliced.wav"
        used, report, extra = voice_splice.splice(self.demo / "voice.wav", [(1.35, -0.4), (3.7, 0.2)], out)
        self.assertAlmostEqual(dur(out), dur(self.demo / "voice.wav") + 0.4 - 0.2, delta=0.01)
        self.assertFalse(any(r["loud_cut"] for r in report))
        self.assertLess(extra["room_tone_db"], -50)           # filler is room tone, not a vowel
        self.assertEqual(cutscan.scan(out)["silent_runs"], [])
        f = voice_splice.time_map(used)
        self.assertAlmostEqual(f(used[0][0] + 1e-3), used[0][0] + 0.4, delta=0.01)

    def test_voice_splice_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            voice_splice.splice(self.demo / "voice.wav", [(99.0, -0.4)], self.tmp / "x.wav")
        with self.assertRaises(ValueError):
            voice_splice.splice(self.demo / "voice.wav", [(2.0, 0.5), (2.2, 0.5)], self.tmp / "x.wav")

    def test_foley_deterministic(self):
        ev = json.loads((ROOT / "examples" / "foley_events.json").read_text())["events"]
        a = foley.render(ev, 4)
        b = foley.render(ev, 4)
        self.assertTrue(np.array_equal(a, b))
        self.assertEqual(a.shape, (4 * 48000, 2))
        self.assertGreater(float(np.max(np.abs(a))), 0.1)

    def test_foley_unknown_kind_is_error(self):
        p = self.tmp / "ev.json"
        p.write_text(json.dumps({"events": [{"t": 0, "kind": "nope"}]}))
        self.assertEqual(cli_main(["foley", "--events", str(p), "--out", str(self.tmp / "o.wav")]), 2)

    def test_bgm_deterministic_and_grid(self):
        a, g = bgm.build_bgm(120, 4, "playful_marimba", "D_minor", [], [])
        b, _ = bgm.build_bgm(120, 4, "playful_marimba", "D_minor", [], [])
        self.assertTrue(np.array_equal(a, b))
        self.assertEqual(len(a), 4 * 48000)
        self.assertEqual(g["beats"][:3], [0.0, 0.5, 1.0])
        self.assertLess(float(np.max(np.abs(a))), 0.55)       # about -6 dBFS peak
        # background music never goes silent in the middle
        mid = a[48000:3 * 48000]
        for i in range(0, len(mid) - 4800, 4800):
            self.assertGreater(float(np.sqrt(np.mean(mid[i:i + 4800] ** 2))), 1e-4)

    def test_qa_pass_and_fail(self):
        good = qa.check_video(str(self.demo / "good.mp4"))
        self.assertTrue(good["ok"], good)
        bad = qa.check_video(str(self.demo / "bad.mp4"))
        self.assertFalse(bad["ok"])
        failed = {c["name"] for c in bad["checks"] if c["status"] == "FAIL"}
        self.assertTrue({"首帧不黑", "无黑帧段", "响度"} <= failed, failed)
        self.assertFalse(qa.check_video(str(self.demo / "good.mp4"), "horizontal")["ok"])
        self.assertTrue(qa.check_video(str(self.demo / "good.mp4"), "any")["ok"])

    def test_clean_strips_tags_keeps_streams_and_never_overwrites(self):
        src = self.demo / "tagged.mp4"
        dst = self.tmp / "c.mp4"
        r = clean.clean(src, dst)
        self.assertTrue(r["ok"])
        self.assertEqual(set(r["removed_container_tags"]), {"comment", "encoder", "title"})
        self.assertEqual(clean.payload_hash(src), clean.payload_hash(dst))
        with self.assertRaises(RuntimeError):
            clean.clean(src, dst)                              # existing output is never overwritten
        self.assertEqual(r["original_sha256"], clean.sha256(src))   # source untouched
        # in-place mode on a copy
        cp = self.tmp / "inplace.mp4"
        shutil.copy(src, cp)
        clean.clean(cp, in_place=True)
        self.assertNotIn("title", clean.probe(cp)["format"].get("tags", {}))

    def test_clean_refuses_non_video(self):
        self.assertEqual(cli_main(["clean", str(self.demo / "voice.wav")]), 1)


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg/ffprobe required")
class CloudVoice(unittest.TestCase):
    os.environ["VIDFLOW_RETRY_WAIT"] = "0"
    PHRASE = "I AM THE SPEAKER AND I CONSENT"

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="vidflow-cv-test-"))
        t = np.arange(24000 * 6) / 24000
        with wave.open(str(cls.tmp / "tone.wav"), "wb") as w:      # a synthetic tone, not a voice
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)
            w.writeframes((0.2 * np.sin(2 * np.pi * 180 * t) * 32767).astype("<i2").tobytes())
        (cls.tmp / "script.txt").write_text("This is a short test script. It has two sentences.\n", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def init(self, name, phrase=None):
        argv = ["cloud-voice", "init", "--ref", str(self.tmp / "tone.wav"), "--out", str(self.tmp / name)]
        if phrase is not None:
            argv += ["--consent-phrase", phrase]
        return cli_main(argv)

    def test_init_requires_exact_consent(self):
        self.assertEqual(self.init("p_wrong.json", "yes"), 1)
        self.assertFalse((self.tmp / "p_wrong.json").exists())
        self.assertEqual(self.init("p_ok.json", self.PHRASE), 0)
        p = json.loads((self.tmp / "p_ok.json").read_text())
        self.assertTrue(p["consent"]["speaker_is_user"])

    def test_run_refuses_without_consent_or_with_swapped_reference(self):
        run = ["cloud-voice", "run", "--script", str(self.tmp / "script.txt"), "--dry-run", "--kaggle-user", "someone",
               "--output", str(self.tmp / "o.wav")]
        (self.tmp / "nocons.json").write_text(json.dumps({"schema": 1, "reference_file": "tone.wav",
                                                          "reference_sha256": "0"}))
        self.assertEqual(cli_main([*run[:2], "--profile", str(self.tmp / "nocons.json"), *run[2:]]), 1)
        self.assertEqual(self.init("p_swap.json", self.PHRASE), 0)
        with open(self.tmp / "p_swap.reference.wav", "ab") as f:
            f.write(b"x")                                      # reference changed after consent
        self.assertEqual(cli_main([*run[:2], "--profile", str(self.tmp / "p_swap.json"), *run[2:]]), 1)

    def test_dry_run_and_fake_kaggle_roundtrip(self):
        self.assertEqual(self.init("p_run.json", self.PHRASE), 0)
        base = ["cloud-voice", "run", "--profile", str(self.tmp / "p_run.json"), "--script", str(self.tmp / "script.txt"),
                "--kaggle-user", "someone", "--poll-seconds", "0"]
        self.assertEqual(cli_main([*base, "--output", str(self.tmp / "dry.wav"), "--dry-run"]), 0)
        self.assertFalse((self.tmp / "dry.wav").exists())
        fake = self.tmp / "kaggle"
        fake.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT / "tests" / "fake_kaggle.py"}" "$@"\n')
        fake.chmod(0o755)
        env = {"KAGGLE_BIN": str(fake), "FAKE_KAGGLE_STATE": str(self.tmp / "state.json")}
        os.environ.update(env)
        try:
            out = self.tmp / "result.wav"
            self.assertEqual(cli_main([*base, "--output", str(out), "--cleanup"]), 0)
            self.assertTrue(out.exists() and out.with_suffix(".json").exists())
            calls = json.loads((self.tmp / "state.json").read_text())["calls"]
            self.assertIn(["kernels", "push"], calls)
            self.assertIn(["kernels", "delete"], calls)
            self.assertEqual(cli_main([*base, "--output", str(out)]), 1)       # never overwrite a result
            os.environ["FAKE_BAD_RUN_ID"] = "1"
            self.assertEqual(cli_main([*base, "--output", str(self.tmp / "stale.wav")]), 1)   # stale result discarded
            self.assertFalse((self.tmp / "stale.wav").exists())
        finally:
            for k in (*env, "FAKE_BAD_RUN_ID"):
                os.environ.pop(k, None)

    def _fake_env(self):
        fake = self.tmp / "kaggle"
        fake.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT / "tests" / "fake_kaggle.py"}" "$@"\n')
        fake.chmod(0o755)
        (self.tmp / "state2.json").unlink(missing_ok=True)
        return {"KAGGLE_BIN": str(fake), "FAKE_KAGGLE_STATE": str(self.tmp / "state2.json")}

    def test_network_errors_and_queue_are_not_failures(self):
        self.assertEqual(self.init("p_net.json", self.PHRASE), 0)
        env = {**self._fake_env(), "FAKE_NET_ERRORS": "3", "FAKE_QUEUED": "2"}
        os.environ.update(env)
        try:
            out = self.tmp / "net.wav"
            rc = cli_main(["cloud-voice", "run", "--profile", str(self.tmp / "p_net.json"), "--script",
                           str(self.tmp / "script.txt"), "--kaggle-user", "someone", "--poll-seconds", "0",
                           "--output", str(out)])
            self.assertEqual(rc, 0)
            self.assertTrue(out.exists())
        finally:
            for k in env:
                os.environ.pop(k, None)

    def test_queue_limit_removes_queued_kernel(self):
        self.assertEqual(self.init("p_q.json", self.PHRASE), 0)
        env = {**self._fake_env(), "FAKE_QUEUED": "9999"}
        os.environ.update(env)
        try:
            rc = cli_main(["cloud-voice", "run", "--profile", str(self.tmp / "p_q.json"), "--script",
                           str(self.tmp / "script.txt"), "--kaggle-user", "someone", "--poll-seconds", "0",
                           "--max-queue-minutes", "0", "--output", str(self.tmp / "q.wav")])
            self.assertEqual(rc, 1)
            self.assertFalse((self.tmp / "q.wav").exists())
            calls = json.loads((self.tmp / "state2.json").read_text())["calls"]
            self.assertIn(["kernels", "delete"], calls)          # the queued kernel was removed
        finally:
            for k in env:
                os.environ.pop(k, None)

    def test_text_rules(self):
        from vidflow.cloud_voice import driver
        for bad in ("see http://x.y", "a [b] c", "中文（括号）不行"):
            with self.assertRaises(driver.Fail):
                driver.split_text(bad)
        rows = driver.split_text("第一句话比较长一点。第二句。\n\n第三句话也要比较长一点哦。")
        self.assertEqual(rows[-1]["pause_ms"], 0)


if __name__ == "__main__":
    unittest.main()
