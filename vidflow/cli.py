"""Unified command line: ``vidflow <tool> ...``  /  统一命令行入口。"""
import argparse
import importlib
import sys

from . import __version__

TOOLS = [
    ("voice-splice", "voice_splice", "配音插/删停顿，切在静处、淡变、底噪填充 / pause editing without clicks"),
    ("cutscan", "cutscan", "查配音里「切口有声」/ find audible bad cuts"),
    ("qa", "qa", "成片机检：黑帧、静止、短镜头、响度、静默 / automatic video QA"),
    ("foley", "foley", "代码合成拟音 / code-synthesised foley sounds"),
    ("bgm", "bgm", "代码生成配乐铺底 / code-generated background music"),
    ("clean", "clean", "无损清理容器与轨道元数据 / lossless metadata cleanup"),
    ("cloud-voice", "cloud_voice.driver", "用自己的声音和 Kaggle 账号云端配音 / voice-over on your own Kaggle GPU"),
]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="vidflow", description="短视频制作小工具集 / small tools for making short videos")
    ap.add_argument("--version", action="version", version=f"vidflow {__version__}")
    sub = ap.add_subparsers(dest="tool", metavar="<tool>")
    mods = {}
    for name, mod, desc in TOOLS:
        p = sub.add_parser(name, help=desc, description=desc)
        m = importlib.import_module(f"vidflow.{mod}")
        m.add_arguments(p)
        mods[name] = m
    args = ap.parse_args(argv)
    if not args.tool:
        ap.print_help()
        return 2
    try:
        return int(mods[args.tool].run(args) or 0)
    except (RuntimeError, ValueError, FileNotFoundError) as e:
        print(f"vidflow {args.tool}: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
