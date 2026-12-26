"""Shared policy, cancellable process runner, input enumeration and safe output."""

from __future__ import annotations

import errno
import json
import os
import re
import selectors
import shutil
import signal
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from threading import Event

LEVELS = ("highest", "high", "good", "medium", "acceptable")
CRF = (10, 17, 23, 27, 30)
QP = (20, 26, 30, 33, 36)
JPEG = (2, 3, 8, 12, 20)
PNG = (90, 75, 60, 45, 30)
WEBP = (90, 80, 70, 60, 30)
AVIF = (18, 23, 27, 35, 50)
GIF = (90, 80, 70, 60, 50)
DOC_LEVELS = ("best", "high", "balance", "low")
PDF = ("prepress", "printer", "ebook", "screen")
EPUB_EDGE = (0, 2048, 1536, 1024)
EPUB_PNG = (90, 75, 60, 40)
EPUB_PHOTO = (85, 75, 65, 50)
ENCODERS = {"h264": "libx264", "h265": "libx265", "h266": "libvvenc", "vp9": "libvpx-vp9"}
TYPES = {
    "image": "jpeg jpg jpe png bmp tif tiff webp avif",
    "video": "mp4 mov m4v mkv webm avi mpg mpeg ts mts m2ts flv wmv",
    "gif": "gif",
    "pdf": "pdf",
    "epub": "epub",
}
EXTENSIONS = {"." + x: k for k, exts in TYPES.items() for x in exts.split()}
ROOT = Path(__file__).resolve().parent.parent
BINS = ROOT / ".tools/usr/bin"
GENERATED = re.compile(r"-compressed(?:-\d+)?$", re.IGNORECASE)


@dataclass(frozen=True)
class Options:
    level: int = 2
    document: int = 2
    image: str = "auto"
    video: str = "h264"
    target: int = 0
    edge: int = 0
    fps: int = 0
    mute: bool = False
    hardware: bool = False
    larger: bool = False
    metadata: bool = False
    threads: int = 4

    def __post_init__(self):
        if self.level not in range(5) or self.document not in range(4):
            raise ValueError("无效质量档位")
        if self.image not in ("auto", "jpg", "png", "webp", "avif"):
            raise ValueError("无效图片格式")
        if self.video not in (*ENCODERS, "gif", "mp3"):
            raise ValueError("无效视频格式")
        if self.edge == 1 or not 0 <= self.edge <= 32768 or not 0 <= self.fps <= 240:
            raise ValueError("长边范围为 2–32768，帧率范围为 1–240，0 表示自动")
        if not 1 <= self.threads <= 128 or self.target < 0:
            raise ValueError("线程数需在 1–128 之间，目标大小不能为负")


@dataclass(frozen=True)
class Item:
    path: Path
    relative: Path = Path()

    @property
    def kind(self):
        return EXTENSIONS.get(self.path.suffix.lower())


@dataclass(frozen=True)
class Result:
    source: Path
    output: Path | None
    before: int
    after: int
    message: str
    missed: bool = False


def collect(names):
    """Explicit paths and recursively selected folders, ignoring generated siblings."""
    seen = set()
    items, errors = [], []

    def add(p, rel=Path(), explicit=False):
        if not p.is_file() or p.suffix.lower() not in EXTENSIONS:
            if explicit:
                errors.append(f"文件不存在或不支持：{p}")
            return
        if p not in seen:
            items.append(Item(p, rel))
            seen.add(p)

    for name in names:
        p = Path(name).expanduser().resolve()
        if not p.is_dir():
            add(p, explicit=True)
            continue
        for current, dirs, files in os.walk(p, onerror=lambda e: errors.append(str(e))):
            here = Path(current)
            dirs[:] = sorted(
                d for d in dirs if not d.startswith(".") and not (here / d).is_symlink()
            )
            for filename in sorted(files):
                f = here / filename
                if filename.startswith(".") or f.is_symlink() or GENERATED.search(f.stem):
                    continue
                add(f, Path(p.name) / here.relative_to(p))
    return items, errors


def fmt(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or unit == "TiB":
            return f"{n:.0f} B" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def tool(name):
    local = BINS / name
    if name in ("pngquant", "gifski") and os.access(local, os.X_OK):
        return str(local)
    return shutil.which(name)


class Cancelled(Exception):
    pass


class CodecError(RuntimeError):
    pass


class Runner:
    def __init__(self, cancel: Event | None = None, progress: Callable | None = None):
        self.cancel = cancel or Event()
        self.progress = progress or (lambda fraction, label: None)
        self.commands = []

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def report(self, fraction, label):
        self.check()
        self.progress(max(0, min(1, fraction)), label)

    def run(self, name, args, *, duration=0, label="", allowed=()):
        self.check()
        binary = tool(name)
        if not binary:
            raise CodecError(f"找不到 {name}，请安装后重试")
        cmd = [binary, *map(str, args)]
        self.commands.append(cmd)
        env = dict(os.environ, OMP_NUM_THREADS="4", RAYON_NUM_THREADS="4")
        with (
            tempfile.TemporaryFile() as err,
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=err,
                start_new_session=True,
                env=env,
                bufsize=0,
            ) as proc,
            selectors.DefaultSelector() as sel,
        ):
            try:
                sel.register(proc.stdout, selectors.EVENT_READ)
                data = bytearray()
                while True:
                    self.check()
                    if not sel.select(0.15):
                        continue
                    chunk = os.read(proc.stdout.fileno(), 65536)
                    if not chunk:
                        break
                    data.extend(chunk)
                    if duration:
                        while b"\n" in data:
                            line, _, data = data.partition(b"\n")
                            if line.startswith(b"out_time_us=") and line[12:].isdigit():
                                self.report(
                                    0.05 + 0.91 * min(1, int(line[12:]) / 1e6 / duration), label
                                )
                    elif len(data) > 8_000_000:
                        raise CodecError(f"{name} 返回过多数据")
                while proc.poll() is None:
                    self.check()
                    self.cancel.wait(0.05)
            except BaseException:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                proc.wait()
                raise
            if proc.returncode and proc.returncode not in allowed:
                err.seek(max(0, err.tell() - 1500))
                msg = err.read().decode(errors="replace").strip()
                raise CodecError(f"{name} ({proc.returncode}) {msg[-700:]}")
            return bytes(data)

    def probe(self, path):
        payload = self.run(
            "ffprobe",
            [
                "-v",
                "error",
                "-protocol_whitelist",
                "file,pipe",
                "-show_entries",
                (
                    "format=duration:stream=index,codec_type,codec_name,width,height,avg_frame_rate,duration,bit_rate"
                    ":stream_disposition=attached_pic:stream_tags=NUMBER_OF_BYTES"
                ),
                "-of",
                "json",
                "-i",
                path,
            ],
        )
        return json.loads(payload)


def output_ext(item, opts):
    if item.kind == "image":
        original = item.path.suffix[1:].lower()
        return (
            opts.image
            if opts.image != "auto"
            else (original if original in ("jpg", "jpeg", "png", "webp", "avif") else "jpg")
        )
    if item.kind == "video":
        return {"vp9": "webm", "gif": "gif", "mp3": "mp3"}.get(opts.video, "mp4")
    return item.kind


def publish(candidate, directory, stem, ext):
    """Atomic no-clobber publication on Linux. Staging is on the target filesystem."""
    for i in range(1, 10001):
        number = "" if i == 1 else f"-{i}"
        p = directory / f"{stem}-compressed{number}.{ext}"
        try:
            os.link(candidate, p)
        except FileExistsError:
            continue
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.EOPNOTSUPP, errno.ENOSYS, errno.EXDEV):
                raise
            # Some external drives do not support links. Reserve the name exclusively.
            try:
                handle = p.open("xb")
            except FileExistsError:
                continue
            try:
                with handle, candidate.open("rb") as src:
                    shutil.copyfileobj(src, handle, 1024 * 1024)
            except BaseException:
                p.unlink(missing_ok=True)
                raise
        return p
    raise FileExistsError("同名文件过多，请换一个输出目录")


def compress(item, opts, directory=None, runner=None):
    from .codecs import encode

    runner = runner or Runner()
    runner.report(0, "读取文件")
    src = item.path
    if not item.kind or not src.is_file():
        raise ValueError(f"无法读取或不支持：{src}")
    before = src.stat()
    if not before.st_size:
        raise ValueError("不能处理空文件")
    ext = output_ext(item, opts)
    dest = Path(directory).expanduser().resolve() / item.relative if directory else src.parent
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest, prefix=".foldpress-") as tmp:
        candidate = Path(tmp) / ("out." + ext)
        note, transformed = encode(item, candidate, opts, runner)
        runner.check()
        size = candidate.stat().st_size
        if not size:
            raise CodecError("编码器未生成有效文件")
        now = src.stat()
        if (before.st_ino, before.st_mtime_ns, before.st_size) != (
            now.st_ino,
            now.st_mtime_ns,
            now.st_size,
        ):
            raise CodecError("压缩期间源文件发生变化，请稍后重试")
        supported = ext in ("jpg", "jpeg", "mp4", "webm")
        missed = bool(opts.target and supported and size > opts.target)
        if opts.target and not supported:
            note += " · 此格式按质量处理"
        if missed:
            note += " · 未达到目标大小"
        if size >= before.st_size and not transformed and not opts.larger:
            return Result(
                src, None, before.st_size, before.st_size, f"未变小，保留原文件 · {note}", missed
            )
        if opts.metadata:
            os.utime(candidate, ns=(before.st_atime_ns, before.st_mtime_ns))
        candidate.chmod(before.st_mode & 0o666 | 0o600)
        runner.check()
        output = publish(candidate, dest, src.stem, ext)
    runner.progress(1, note)
    return Result(src, output, before.st_size, size, note, missed)
