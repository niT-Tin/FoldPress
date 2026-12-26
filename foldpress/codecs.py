"""Local encoders. All subprocess paths and options are separate arguments."""

from __future__ import annotations

import io
import math
import re
import shutil
import zipfile
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageOps

from . import vaapi
from .core import (
    AVIF,
    CRF,
    ENCODERS,
    EPUB_EDGE,
    EPUB_PHOTO,
    EPUB_PNG,
    GIF,
    JPEG,
    PDF,
    PNG,
    QP,
    WEBP,
    CodecError,
    Runner,
    tool,
)

FF = ["-hide_banner", "-loglevel", "error", "-nostdin", "-y"]
LOCAL = ["-protocol_whitelist", "file,pipe"]


@lru_cache(maxsize=1)
def encoders():
    if not tool("ffmpeg"):
        return set()
    text = Runner().run("ffmpeg", ["-hide_banner", "-encoders"]).decode(errors="replace")
    return set(re.findall(r"^\s*[VA]\S{5}\s+(\S+)", text, re.MULTILINE))


def video_budget(target, audio, seconds):
    if seconds <= 0 or not math.isfinite(seconds):
        raise ValueError("没有有效时长，无法计算目标码率")
    while audio > 0 and target - audio <= 2 * audio:
        audio //= 2
    v = int((target - audio) * 8 / 1024 / seconds)
    if v < 1:
        raise ValueError("目标体积过小，请增大目标或缩短视频")
    return v, int(audio * 8 / 1024 / seconds)


def _number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) and n > 0 else 0
    except (TypeError, ValueError):
        return 0


def _track(info, kind):
    return next(
        (
            s
            for s in info.get("streams", [])
            if s["codec_type"] == kind and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )


def _fps(stream):
    try:
        return float(Fraction(stream.get("avg_frame_rate", "0")))
    except (ValueError, ZeroDivisionError):
        return 0


def _gif(src, out, opts, run, video, seconds):
    rate = min(_fps(video) or 20, opts.fps or 20)
    w, h = video["width"], video["height"]
    scale = min(1, opts.edge / max(w, h)) if opts.edge else 1
    width = max(1, round(w * scale))
    quality = GIF[opts.level]
    label = f"gifski · Q{quality} · {rate:g} fps"
    run.report(0.08, label)
    if tool("gifski"):
        run.run(
            "gifski",
            [
                "--quiet",
                "--fps",
                f"{rate:g}",
                "--quality",
                quality,
                "--width",
                width,
                "-o",
                out,
                src,
            ],
        )
    else:
        label = f"FFmpeg 调色板 · {rate:g} fps（未安装 gifski）"
        filters = (
            f"fps={rate:g},scale={width}:-1:flags=lanczos,split[a][b];"
            f"[a]palettegen=max_colors={round(quality * 2.55)}[p];[b][p]paletteuse"
        )
        run.run(
            "ffmpeg",
            [
                *FF,
                *LOCAL,
                "-i",
                src,
                "-filter_complex",
                filters,
                "-progress",
                "pipe:1",
                "-loop",
                0,
                out,
            ],
            duration=seconds,
            label=label,
        )
    with Image.open(out) as img:
        if img.format != "GIF":
            raise CodecError("GIF 编码失败")
        if seconds > 1 and rate >= 2 and not img.is_animated:
            label += " · 仅一帧"
    return label, src.suffix.lower() != ".gif" or bool(opts.edge or opts.fps)


def video_file(src, out, opts, run):
    info = run.probe(src)
    video = _track(info, "video")
    audio = _track(info, "audio")
    if not video:
        raise CodecError("找不到视频轨")
    seconds = _number(info.get("format", {}).get("duration")) or _number(video.get("duration"))
    if out.suffix == ".gif":
        return _gif(src, out, opts, run, video, seconds)
    args = []
    filters = []
    software = []
    idx = opts.level
    mode = opts.video
    if mode == "mp3":
        if not audio:
            raise CodecError("源视频没有可提取的音轨")
        label = "MP3 · LAME Q0"
        args.extend(["-map", "0:a:0", "-vn", "-acodec", "libmp3lame", "-q:a", 0])
    else:
        encoder = ENCODERS[mode]
        args += ["-map", "0:V:0"]
        software = ["-c:v", encoder, "-threads", opts.threads]
        edge = opts.edge
        if edge or video.get("width", 0) % 2 or video.get("height", 0) % 2:
            # Use post-rotation dimensions and never upscale.
            if edge:
                filters.append(
                    f"scale='min({edge},iw)':'min({edge},ih)':"
                    "force_original_aspect_ratio=decrease:force_divisible_by=2"
                )
            else:
                filters.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
        if opts.fps and (not _fps(video) or _fps(video) > opts.fps):
            filters.append(f"fps={opts.fps}")
        if filters:
            software += ["-vf", ",".join(filters)]
        if mode == "h266":
            software += ["-pix_fmt", "yuv420p10le", "-preset", "fast"]
        else:
            software += ["-pix_fmt", "yuv420p"]
        if mode == "h265":
            args += ["-tag:v", "hvc1"]
            software += ["-x265-params", f"log-level=error:pools={opts.threads}"]
        if mode == "vp9":
            software += ["-row-mt", 1]
        use_audio = bool(audio and not opts.mute)
        a_rate = 160
        if opts.target and opts.target < src.stat().st_size:
            estimate = 0
            if use_audio:
                estimate = int(
                    _number(audio.get("tags", {}).get("NUMBER_OF_BYTES"))
                    or (_number(audio.get("bit_rate")) or 160000) * seconds / 8
                )
            v_rate, a_rate = video_budget(opts.target, estimate, seconds)
            label = f"{encoder} · {v_rate}k"
            software += ["-b:v", f"{v_rate}k"]
        elif mode == "h266":
            label = f"{encoder} · QP {QP[idx]}"
            software += ["-qp", QP[idx]]
        else:
            label = f"{encoder} · CRF {CRF[idx]}"
            software += ["-crf", CRF[idx]]
            if mode == "vp9":
                software += ["-b:v", "0"]
        if use_audio:
            ac = "libopus" if mode == "vp9" else "aac"
            args += ["-map", "0:a:0", "-c:a", ac, "-b:a", f"{max(8, min(320, a_rate))}k"]
        else:
            args += ["-an"]
        if out.suffix == ".mp4":
            args += ["-movflags", "+faststart"]
    if not opts.metadata:
        args += ["-map_metadata", "-1"]

    def transcode(init, encoding, description):
        run.report(0.04, description)
        run.run(
            "ffmpeg",
            [*FF, *init, *LOCAL, "-i", src, *args, *encoding, "-progress", "pipe:1", out],
            duration=seconds,
            label=description,
        )
        check = run.probe(out)
        if not _track(check, "audio" if mode == "mp3" else "video"):
            raise CodecError("输出缺少必要的媒体轨")
        if mode != "mp3" and audio and not opts.mute and not _track(check, "audio"):
            raise CodecError("输出音轨丢失")

    accelerated = False
    if opts.hardware and mode in vaapi.HARDWARE and not opts.target:
        run.report(0.02, "检测 GPU 编码器")
        device = vaapi.available(mode)
        if device:
            # A decoder can fail even if the GPU supports encoding this format.
            for direct in [False] if filters else [True, False]:
                init, encoding = vaapi.pipeline(device, mode, idx, filters, direct=direct)
                path = "GPU 解码与编码" if direct else "GPU 编码"
                desc = f"{path} · {device.name} · {vaapi.HARDWARE[mode]} · QP {vaapi.GPU_QP[idx]}"
                try:
                    transcode(init, encoding, desc)
                except CodecError:
                    run.check()
                    continue
                accelerated = True
                label = desc
                break
        if not accelerated:
            label = f"GPU {'编码失败' if device else '不可用'}，已切换 CPU · {label}"
    elif mode != "mp3":
        label = ("目标大小 · CPU" if opts.target else "CPU") + " · " + label
    if not accelerated:
        if mode != "mp3" and encoder not in encoders():
            raise CodecError(f"当前 FFmpeg 不支持 {encoder}，请选择其他编码器")
        transcode([], software, label)
    changed = (
        src.suffix.lower() != out.suffix
        or bool(filters)
        or opts.mute
        or video["codec_name"]
        != {"h264": "h264", "h265": "hevc", "h266": "vvc", "vp9": "vp9"}.get(mode)
    )
    return label, changed


def prepare(image, edge):
    if getattr(image, "is_animated", False) or getattr(image, "n_frames", 1) != 1:
        raise CodecError("多帧图片请以 GIF 导入，已跳过以免只保存第一帧")
    image = ImageOps.exif_transpose(image)
    has_alpha = "A" in image.getbands() or "transparency" in image.info
    image = image.convert("RGBA" if has_alpha else "RGB")
    if edge:
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    return image


def _png(im, out, quality, run, meta, skip=False):
    if tool("pngquant"):
        raw = out.with_suffix(".raw.png")
        im.save(raw, **meta)
        flags = ["--skip-if-larger"] if skip else []
        run.run(
            "pngquant",
            [raw, "--quality", f"0-{quality}", "--force", *flags, "-o", out],
            allowed=(98,) if skip else (),
        )
        if not out.exists() and skip:
            shutil.copyfile(raw, out)
        return f"pngquant · 0–{quality}"
    im.quantize(colors=max(8, round(quality * 2.55)), method=Image.Quantize.FASTOCTREE).save(
        out, optimize=True, **meta
    )
    return "Pillow 调色板（未安装 pngquant）"


def jpeg_search(target, attempt):
    lo, hi = 2, 31
    best = None
    while lo <= hi:
        q = (lo + hi) // 2
        if attempt(q) > target:
            lo = q + 1
        else:
            best = q
            hi = q - 1
    return best if best is not None else 31


def _jpeg(im, out, opts, run):
    if im.mode == "RGBA":
        matte = Image.new("RGB", im.size, "white")
        matte.paste(im, mask=im.getchannel("A"))
        im = matte
    raw = out.parent / "input.png"
    im.save(raw)
    tries = {}

    def attempt(q):
        if q not in tries:
            run.report(0.1 + len(tries) * 0.14, f"JPEG 试编码 · q={q}")
            candidate = out.parent / f"q{q}.jpg"
            run.run(
                "ffmpeg",
                [
                    *FF,
                    *LOCAL,
                    "-i",
                    raw,
                    "-frames:v",
                    1,
                    "-c:v",
                    "mjpeg",
                    "-threads",
                    1,
                    "-q:v",
                    q,
                    "-update",
                    1,
                    candidate,
                ],
            )
            tries[q] = candidate
        return tries[q].stat().st_size

    q = jpeg_search(opts.target, attempt) if opts.target else JPEG[opts.level]
    attempt(q)
    tries[q].replace(out)
    return f"JPEG · q={q}" + (f" · {len(tries)} 次试编码" if opts.target else "")


def _avif(im, out, opts, run):
    raw = out.parent / "source.png"
    im.save(raw)
    args = ["-map", "0:v:0"]
    if im.mode == "RGBA":
        args += ["-map", "0:v:0", "-filter:v:1", "alphaextract,setparams=colorspace=bt709"]
    crf = AVIF[opts.level]
    run.report(0.3, f"AVIF · CRF {crf}")
    run.run(
        "ffmpeg",
        [
            *FF,
            *LOCAL,
            "-i",
            raw,
            *args,
            "-c:v",
            "libaom-av1",
            "-threads",
            opts.threads,
            "-still-picture",
            1,
            "-crf",
            crf,
            "-frames:v",
            1,
            out,
        ],
    )
    return f"AVIF · CRF {crf}"


def image_file(src, out, opts, run):
    ext = out.suffix
    idx = opts.level
    with Image.open(src) as original:
        changed = original.format != {".jpg": "JPEG", ".jpeg": "JPEG"}.get(
            ext, ext[1:].upper()
        ) or bool(opts.edge and max(original.size) > opts.edge)
        im = prepare(original, opts.edge)
        meta = {}
        if original.info.get("icc_profile") and original.mode in ("RGB", "RGBA"):
            meta["icc_profile"] = original.info["icc_profile"]
    im.info.clear()
    run.report(0.08, "图片编码")
    if ext == ".png":
        if src.suffix.lower() == ".png":
            note = _png(im, out, PNG[idx], run, meta)
        else:
            im.save(out, compress_level=9, **meta)
            note = "PNG · 无损转换"
    elif ext == ".webp":
        im.save(out, quality=WEBP[idx], method=6, **meta)
        note = f"WebP · Q{WEBP[idx]}"
    elif ext == ".avif":
        note = _avif(im, out, opts, run)
    else:
        note = _jpeg(im, out, opts, run)
    with Image.open(out) as check:
        check.load()
        if check.size != im.size:
            raise CodecError("输出图片尺寸异常")
        if (
            im.mode == "RGBA"
            and ext in (".webp", ".png", ".avif")
            and im.getextrema()[3][0] < 255
            and check.convert("RGBA").getextrema()[3][0] == 255
        ):
            raise CodecError("输出丢失透明通道，已保留原图")
    return note, changed


def _book_image(raw, suffix, idx, folder, run):
    with Image.open(io.BytesIO(raw)) as original:
        if getattr(original, "is_animated", False):
            return raw
        im = prepare(original, EPUB_EDGE[idx])
        im.info.clear()
    out = folder / ("page" + suffix)
    out.unlink(missing_ok=True)
    if suffix == ".png":
        _png(im, out, EPUB_PNG[idx], run, {}, skip=True)
    else:
        if suffix != ".webp":
            im = im.convert("RGB")
        im.save(
            out,
            format="WEBP" if suffix == ".webp" else "JPEG",
            quality=EPUB_PHOTO[idx],
            optimize=True,
        )
    return out.read_bytes() if out.stat().st_size < len(raw) else raw


def epub(src, out, opts, run):
    # Don't unpack archive paths onto the filesystem, or fetch links in the book.
    with zipfile.ZipFile(src) as book:
        names = book.namelist()
        if len(names) > 50000 or len(set(names)) != len(names):
            raise CodecError("EPUB 目录重复或条目过多")
        if any(n.startswith("/") or ".." in n.split("/") or "\\" in n for n in names):
            raise CodecError("EPUB 内有不安全的路径")
        if any(
            i.flag_bits & 1 or i.filename.lower() == "meta-inf/encryption.xml"
            for i in book.infolist()
        ):
            raise CodecError("EPUB 有加密声明，跳过并保留原文件")
        if sum(i.file_size for i in book.infolist()) > 2 * 1024**3 or any(
            i.file_size > 128 * 1024**2 for i in book.infolist()
        ):
            raise CodecError("电子书解包体积超出限制")
        if (
            "mimetype" not in names
            or "META-INF/container.xml" not in names
            or book.read("mimetype").strip() != b"application/epub+zip"
        ):
            raise CodecError("缺少 EPUB 容器信息")
        changed = 0
        with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as target:
            target.writestr("mimetype", b"application/epub+zip", compress_type=zipfile.ZIP_STORED)
            for pos, member in enumerate(book.infolist()):
                run.report(pos / len(names), f"EPUB · {pos + 1}/{len(names)}")
                if member.filename == "mimetype" or member.is_dir():
                    continue
                raw = book.read(member)
                suffix = Path(member.filename).suffix.lower()
                if suffix in (".png", ".jpg", ".jpeg", ".jpe", ".webp"):
                    revised = _book_image(raw, suffix, opts.document, out.parent, run)
                    changed += len(revised) < len(raw)
                    raw = revised
                target.writestr(member.filename, raw)
    with zipfile.ZipFile(out) as check:
        if check.testzip():
            raise CodecError("EPUB 归档校验失败")
    return f"EPUB · 优化 {changed} 张插图", False


def pdf(src, out, opts, run):
    preset = PDF[opts.document]
    run.report(0.12, "Ghostscript · " + preset)
    run.run(
        "gs",
        [
            "-q",
            "-dSAFER",
            "-sDEVICE=pdfwrite",
            "-dCompatibilityLevel=1.7",
            f"-dPDFSETTINGS=/{preset}",
            "-dNOPAUSE",
            "-dBATCH",
            "-dAutoRotatePages=/None",
            "-dColorImageDownsampleType=/Bicubic",
            "-dGrayImageDownsampleType=/Bicubic",
            "-dNOTRANSPARENCY",
            "-sOutputFile=" + str(out).replace("%", "%%"),
            "-f",
            src,
        ],
    )
    with out.open("rb") as result:
        if result.read(5) != b"%PDF-":
            raise CodecError("PDF 文件头异常")
    return f"Ghostscript · {preset}", False


def encode(item, out, opts, run):
    handler = {
        "video": video_file,
        "gif": video_file,
        "image": image_file,
        "pdf": pdf,
        "epub": epub,
    }[item.kind]
    return handler(item.path, out, opts, run)
