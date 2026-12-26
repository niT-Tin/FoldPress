"""Probe real Linux VA-API render nodes and build FFmpeg hardware pipelines."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .core import tool

HARDWARE = {"h264": "h264_vaapi", "h265": "hevc_vaapi"}
# Constant P-frame quantizers. VA-API CQP and software CRF are different scales.
GPU_QP = (10, 15, 20, 24, 28)


@dataclass(frozen=True)
class Device:
    path: Path
    name: str
    vram: int


def _number(folder, key):
    try:
        return int((folder / key).read_text().strip(), 0)
    except (OSError, ValueError):
        return 0


def _name(node, folder):
    vendor = _number(folder, "vendor")
    if vendor == 0x1002:
        wanted = (_number(folder, "device"), _number(folder, "revision"))
        try:
            with Path("/usr/share/libdrm/amdgpu.ids").open() as ids:
                for line in ids:
                    fields = line.strip().split(",", 2)
                    if len(fields) != 3 or line.startswith("#"):
                        continue
                    if (int(fields[0], 16), int(fields[1], 16)) == wanted:
                        return fields[2].strip()
        except (OSError, ValueError):
            pass
    brand = {0x1002: "AMD", 0x8086: "Intel", 0x10DE: "NVIDIA"}.get(vendor, "VA-API")
    return f"{brand} · {node.name}"


def devices():
    found = []
    for node in sorted(Path("/dev/dri").glob("renderD[0-9]*")):
        if os.access(node, os.R_OK | os.W_OK):
            folder = Path("/sys/class/drm") / node.name / "device"
            found.append(Device(node, _name(node, folder), _number(folder, "mem_info_vram_total")))
    return sorted(found, key=lambda d: d.vram, reverse=True)


def pipeline(device, mode, level, filters=(), *, direct=True):
    """Decode on-device when possible. Software filters run before the upload."""
    init = ["-init_hw_device", f"vaapi=gpu:{device.path}", "-filter_hw_device", "gpu"]
    if direct:
        init += ["-hwaccel", "vaapi", "-hwaccel_device", "gpu", "-hwaccel_output_format", "vaapi"]
        chain = "scale_vaapi=format=nv12"
    else:
        chain = ",".join([*filters, "format=nv12", "hwupload"])
    output = ["-vf", chain, "-c:v", HARDWARE[mode], "-rc_mode", "CQP", "-qp", str(GPU_QP[level])]
    return init, output


@lru_cache(maxsize=2)
def available(mode):
    """Listing the encoder alone does not prove that the driver can open it."""
    ffmpeg = tool("ffmpeg")
    if mode not in HARDWARE or not ffmpeg:
        return None
    for device in devices():
        init, output = pipeline(device, mode, 2, direct=False)
        try:
            proc = subprocess.run(
                [
                    ffmpeg,
                    "-nostdin",
                    "-v",
                    "error",
                    *init,
                    "-f",
                    "lavfi",
                    "-i",
                    "color=size=320x240:rate=24",
                    "-frames:v",
                    "2",
                    *output,
                    "-f",
                    "null",
                    "-",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=4,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            return device
    return None
