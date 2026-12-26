import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

from foldpress import vaapi
from foldpress.codecs import video_file
from foldpress.core import Cancelled, CodecError, Options, Runner

CARD = vaapi.Device(Path("/dev/dri/renderD128"), "Test GPU", 4096)
CLIP = {
    "format": {"duration": "12"},
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "h264",
            "width": 3840,
            "height": 2160,
            "avg_frame_rate": "24/1",
        },
        {"codec_type": "audio", "codec_name": "aac"},
    ],
}


class FakeRunner(Runner):
    def __init__(self, failures=0):
        super().__init__()
        self.failures = failures

    def probe(self, path):
        return CLIP

    def run(self, name, args, **kwargs):
        self.commands.append(args)
        if self.failures > 0:
            self.failures -= 1
            raise CodecError("unsupported VA-API pipeline")


class Acceleration(unittest.TestCase):
    def encode(self, run, **kwargs):
        with (
            patch("foldpress.vaapi.available", return_value=CARD),
            patch("foldpress.codecs.encoders", return_value={"libx264", "libx265"}),
        ):
            return video_file(
                Path("in.mp4"), Path("out.mp4"), Options(hardware=True, **kwargs), run
            )[0]

    def test_direct(self):
        run = FakeRunner()
        desc = self.encode(run)
        self.assertIn("h264_vaapi · QP 20", desc)
        self.assertIn("vaapi=gpu:/dev/dri/renderD128", run.commands[0])
        self.assertIn("-hwaccel", run.commands[0])
        self.assertNotIn("-crf", run.commands[0])
        self.assertIn("aac", run.commands[0])

    def test_filtered_hevc(self):
        run = FakeRunner()
        self.assertIn("hevc_vaapi", self.encode(run, video="h265", edge=1920, fps=15, mute=True))
        cmd = run.commands[0]
        self.assertNotIn("-hwaccel", cmd)
        self.assertIn("hvc1", cmd)
        self.assertIn("-an", cmd)
        self.assertTrue(cmd[cmd.index("-vf") + 1].endswith("fps=15,format=nv12,hwupload"))

    def test_decode_fallback_preserves_hardware_encoder(self):
        run = FakeRunner(1)
        self.assertIn("h264_vaapi", self.encode(run))
        self.assertNotIn("-hwaccel", run.commands[1])
        self.assertIn("format=nv12,hwupload", run.commands[1])

    def test_encode_fallback_reports_cpu(self):
        run = FakeRunner(2)
        self.assertIn("切换 CPU", self.encode(run))
        self.assertEqual(len(run.commands), 3)
        self.assertIn("libx264", run.commands[-1])
        self.assertNotIn("h264_vaapi", run.commands[-1])

    def test_cancel_does_not_retry(self):
        run = FakeRunner()
        with patch.object(run, "run", side_effect=Cancelled) as invoke:
            with self.assertRaises(Cancelled):
                self.encode(run)
            invoke.assert_called_once()

    def test_unusable_device_skipped(self):
        second = vaapi.Device(Path("/dev/dri/renderD129"), "second", 512)
        vaapi.available.cache_clear()
        self.addCleanup(vaapi.available.cache_clear)
        with (
            patch("foldpress.vaapi.devices", return_value=[CARD, second]),
            patch("foldpress.vaapi.tool", return_value="ffmpeg"),
            patch(
                "foldpress.vaapi.subprocess.run",
                side_effect=[
                    subprocess.TimeoutExpired("ffmpeg", 4),
                    subprocess.CompletedProcess([], 0),
                ],
            ) as probe,
        ):
            self.assertEqual(vaapi.available("h264"), second)
            self.assertEqual(vaapi.available("h264"), second)
            self.assertEqual(probe.call_count, 2)
