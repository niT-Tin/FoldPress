"""Command line interface. Launch with no arguments for the desktop app."""

import argparse
import json
import re
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from .core import (
    DOC_LEVELS,
    ENCODERS,
    LEVELS,
    Cancelled,
    Options,
    Runner,
    collect,
    compress,
    fmt,
    tool,
)


def size(text):
    m = re.fullmatch(r"(\d+(?:\.\d+)?)([kmg]?)(?:i?b)?", text.lower())
    if not m:
        raise argparse.ArgumentTypeError("请使用 150K、5MiB 或字节数")
    value = int(Decimal(m[1]) * 1024 ** ("", "k", "m", "g").index(m[2]))
    if value <= 0 or value > 2**53:
        raise argparse.ArgumentTypeError("目标大小无效")
    return value


def main():
    p = argparse.ArgumentParser(description="FoldPress · 本地批量压缩，默认保留原文件")
    p.add_argument("paths", nargs="*", help="文件或目录，可多选")
    p.add_argument("--gui", action="store_true", help="打开图形界面并载入指定文件")
    p.add_argument("--doctor", action="store_true", help="检查编码器")
    p.add_argument("-o", "--output", type=Path, help="输出目录，默认与源文件相邻")
    p.add_argument("-q", "--quality", choices=LEVELS, default="good")
    p.add_argument("--document", choices=DOC_LEVELS, default="balance")
    p.add_argument("--image", choices=["auto", "jpg", "webp", "png", "avif"], default="auto")
    p.add_argument("--video", choices=[*ENCODERS, "gif", "mp3"], default="h264")
    p.add_argument("-t", "--target", type=size, default=0, help="JPEG / 视频目标，如 500K、8M")
    p.add_argument("--edge", type=int, default=0, help="长边上限（像素）")
    p.add_argument("--fps", type=int, default=0, help="帧率上限")
    p.add_argument("--threads", type=int, default=4)
    p.add_argument("--mute", action="store_true", help="移除视频音轨")
    p.add_argument(
        "--gpu",
        "--hardware",
        dest="hardware",
        action="store_true",
        help="H.264 / H.265 优先用 VA-API 硬编，不可用时切换 CPU",
    )
    p.add_argument("--metadata", action="store_true", help="保留修改时间和视频容器元数据")
    p.add_argument("--keep-larger", action="store_true", help="即使未变小也输出")
    p.add_argument("--json", action="store_true", help="每个文件输出一行 JSON")
    args = p.parse_args()
    if args.doctor:
        from .codecs import encoders
        from .vaapi import HARDWARE, available

        for program in ("ffmpeg", "ffprobe", "pngquant", "gifski", "gs"):
            print(f"{program:10}", tool(program) or "未安装")
        for name in [*ENCODERS.values(), "libaom-av1", "libopus", "libmp3lame", "mjpeg", "aac"]:
            print(f"{name:14}", "可用" if name in encoders() else "缺失")
        for mode, name in HARDWARE.items():
            device = available(mode)
            print(
                f"{name:14}",
                f"{device.name} ({device.path})" if device else "未检测到可用的硬件编码器",
            )
        return 0 if tool("ffmpeg") and tool("ffprobe") else 1
    if args.gui or len(sys.argv) == 1:
        from .gui import launch

        return launch(args.paths)
    if not args.paths:
        p.error("请选择文件或文件夹")
    try:
        opts = Options(
            LEVELS.index(args.quality),
            DOC_LEVELS.index(args.document),
            args.image,
            args.video,
            args.target,
            args.edge,
            args.fps,
            args.mute,
            args.hardware,
            args.keep_larger,
            args.metadata,
            args.threads,
        )
    except ValueError as exc:
        p.error(str(exc))
    items, errors = collect(args.paths)
    if not items and not errors:
        errors.append("目录中没有支持的文件")

    def error(msg, source=None):
        if args.json:
            print(json.dumps({"error": msg, "source": source}, default=str, ensure_ascii=False))
        else:
            print(f"{source or ''} {msg}", file=sys.stderr)

    for msg in errors:
        error(msg)
    failed = bool(errors)
    for item in items:
        try:
            result = compress(item, opts, args.output, Runner())
            if args.json:
                print(json.dumps(asdict(result), ensure_ascii=False, default=str), flush=True)
            else:
                print(
                    f"{item.path.name}  {fmt(result.before)} → {fmt(result.after)}  "
                    f"{result.message}  {result.output or ''}",
                    flush=True,
                )
        except (Cancelled, KeyboardInterrupt):
            return 130
        except Exception as exc:  # noqa: BLE001 - isolate each job at the queue boundary
            failed = True
            error(str(exc), item.path)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
