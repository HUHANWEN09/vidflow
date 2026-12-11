# Changelog

## v0.1.4 (2026-12-11)
- cloud-voice verified end to end on a real Kaggle GPU (Tesla T4): short Chinese and English scripts, about 3 minutes of cloud run time each; an external transcript check found 0 differences.
- The result's `.json` now records `gpu` and the model-load + generation seconds.
- Docs and queue message: your Kaggle account must be phone-verified (Settings) and have GPU quota, otherwise jobs may stay queued.

## v0.1.3 (2026-12-10)
- Docs only: record the real-GPU attempts honestly (3 submissions in 2 time slots, all stayed QUEUED 90+ minutes; cloud script still unverified on a real GPU). No code changes.

## v0.1.2 (2026-12-10)
Found by running v0.1.1 from a clean environment.
- cloud-voice: transient network/proxy errors are retried instead of being treated as a failed run (also for upload calls); strict parsing of kernel status; clear message when GPU session slots are full; a queued kernel is deleted when a run is abandoned or exceeds `--max-queue-minutes` (default 90); a leftover queued kernel from an earlier run is removed before submitting; GPU type defaults to `NvidiaTeslaT4` (`--accelerator`).
- Packaging: `pip install ".[cloud]"` installs the kaggle CLI plus `six` (the kaggle package imports it but does not always declare it).
- Docs: how to configure the Kaggle token (`KAGGLE_API_TOKEN` or `~/.kaggle/access_token`); measured queue times; honest GPU-verification status.
- Examples: `examples/pipeline.sh` chains every tool into one 10-second synthetic film; tests 13 → 15.

## v0.1.1 (2026-12-10)
- README: real repository address in the install instructions. No code changes.

## v0.1.0 (2026-12-10)
First local release.
- Tools: voice-splice, cutscan, qa, foley, bgm, clean, cloud-voice.
- Unified CLI `vidflow`, synthetic examples, 13 smoke tests.
- cloud-voice: consent-bound voice profile, single user-owned Kaggle account; cloud script not yet verified on a real GPU.
