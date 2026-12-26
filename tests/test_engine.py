import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from foldpress.__main__ import size
from foldpress.codecs import jpeg_search, video_budget
from foldpress.core import (
    AVIF,
    CRF,
    GIF,
    JPEG,
    PNG,
    QP,
    WEBP,
    Cancelled,
    CodecError,
    Item,
    Options,
    Runner,
    collect,
    compress,
    tool,
)


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", *map(str, args)], check=True)


class Policies(unittest.TestCase):
    def test_tables(self):
        self.assertEqual(CRF, (10, 17, 23, 27, 30))
        self.assertEqual(QP, (20, 26, 30, 33, 36))
        self.assertEqual(AVIF, (18, 23, 27, 35, 50))
        self.assertEqual(JPEG, (2, 3, 8, 12, 20))
        self.assertEqual(WEBP, (90, 80, 70, 60, 30))
        self.assertEqual(PNG, (90, 75, 60, 45, 30))
        self.assertEqual(GIF, (90, 80, 70, 60, 50))

    def test_budget(self):
        self.assertEqual(video_budget(size("256K"), 0, 6), (341, 0))
        self.assertEqual(video_budget(size("10MiB"), size("4M"), 60), (1092, 273))
        self.assertEqual(size("0.5M"), 524288)
        with self.assertRaises(ValueError):
            video_budget(1000, 0, 0)
        with self.assertRaises(ValueError):
            video_budget(100, 0, 1000)

    def test_jpeg_search(self):
        values = {16: 8236, 8: 12239, 12: 9803, 10: 10970, 11: 10380}
        seen = []
        self.assertEqual(jpeg_search(10240, lambda q: seen.append(q) or values[q]), 12)
        self.assertEqual(seen, list(values))
        self.assertEqual(jpeg_search(1, lambda q: 2), 31)
        self.assertEqual(jpeg_search(1, lambda q: 1), 2)

    def test_cancel_subprocess(self):
        r = Runner()
        timer = threading.Timer(0.1, r.cancel.set)
        timer.start()
        start = time.monotonic()
        with self.assertRaises(Cancelled):
            r.run(sys.executable, ["-c", "import time; time.sleep(15)"])
        timer.join()
        self.assertLess(time.monotonic() - start, 4)


class Codecs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.root = p = Path(cls.scratch.name)
        cls.sound = p / "sample & 音频.mp4"
        cls.source = p / "source.mkv"
        cls.photo = p / "alpha.png"
        cls.jpg = p / "photo.jpg"
        ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=24:duration=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=700:duration=2",
            "-c:a",
            "aac",
            "-c:v",
            "libx264",
            "-crf",
            10,
            "-threads",
            2,
            cls.sound,
        )
        ff(
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=640x360:rate=24:duration=6",
            "-c:v",
            "ffv1",
            "-threads",
            3,
            cls.source,
        )
        ff("-i", cls.source, "-frames:v", 1, "-q:v", 1, cls.jpg)
        ff("-f", "lavfi", "-i", "color=red@0.4:size=250x201,format=rgba", "-frames:v", 1, cls.photo)

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def setUp(self):
        self.out = self.root / self._testMethodName
        self.out.mkdir()

    def run_file(self, src, **kwargs):
        return compress(Item(src), Options(larger=True, **kwargs), self.out)

    def test_video_reproduction(self):
        sizes = []
        for i in range(5):
            r = self.run_file(self.source, level=i)
            sizes.append(r.after)
            self.assertIn("CRF " + str(CRF[i]), r.message)
        self.assertEqual(sorted(sizes, reverse=True), sizes)
        target = self.run_file(self.source, target=262144)
        self.assertIn("341k", target.message)
        self.assertLess(abs(target.after - 262144), 262144 * 0.25)

    def test_gpu_unavailable_and_target_fallback(self):
        with patch("foldpress.vaapi.available", return_value=None) as probe:
            result = self.run_file(self.sound, hardware=True)
            self.assertIn("切换 CPU", result.message)
            self.assertIn("libx264", result.message)
            self.assertTrue(result.output.exists())
            probe.assert_called_once_with("h264")
            probe.reset_mock()
            result = self.run_file(self.source, hardware=True, target=262144)
            probe.assert_not_called()
            self.assertIn("341k", result.message)

    def test_formats_and_mute(self):
        for mode, codec in [("h264", "h264"), ("h265", "hevc"), ("vp9", "vp9"), ("mp3", "mp3")]:
            with self.subTest(mode=mode):
                r = self.run_file(self.sound, video=mode, edge=144, fps=15)
                info = Runner().probe(r.output)
                streams = info["streams"]
                self.assertEqual(streams[0]["codec_name"], codec)
                if mode != "mp3":
                    self.assertEqual(streams[0]["width"], 144)
                    self.assertEqual(streams[0]["avg_frame_rate"], "15/1")
                    self.assertEqual(streams[1]["codec_name"], "opus" if mode == "vp9" else "aac")
        r = self.run_file(self.sound, mute=True)
        self.assertEqual(len(Runner().probe(r.output)["streams"]), 1)
        with self.assertRaises(CodecError):
            self.run_file(self.source, video="mp3")

    def test_gif_both_ways(self):
        r = self.run_file(self.sound, video="gif", fps=10, edge=160)
        for k in range(2):
            with Image.open(r.output) as im:
                self.assertTrue(im.is_animated)
                self.assertLessEqual(im.width, 160)
            if k == 0:
                r = self.run_file(r.output, fps=10)

    def test_picture_modes(self):
        for fmt in ("webp", "png", "avif", "jpg"):
            with self.subTest(fmt=fmt):
                r = self.run_file(self.photo, image=fmt, edge=100)
                with Image.open(r.output) as im:
                    self.assertEqual(max(im.size), 100)
                    if fmt != "jpg":
                        self.assertLess(im.convert("RGBA").getpixel((10, 10))[3], 255)
        r = self.run_file(self.jpg, image="png")
        with Image.open(r.output) as im:
            self.assertEqual(im.format, "PNG")

    def test_target_success_and_miss(self):
        r = self.run_file(self.jpg, target=10240)
        self.assertFalse(r.missed)
        self.assertLessEqual(r.after, 10240)
        r = self.run_file(self.jpg, target=10)
        self.assertTrue(r.missed)
        self.assertIn("q=31", r.message)

    def test_epub_and_encryption(self):
        p = self.root / "e.epub"

        def book(extra):
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("mimetype", b"application/epub+zip")
                z.writestr("META-INF/container.xml", b"<container/>")
                z.writestr("OEBPS/01.xhtml", b"<p>test</p>")
                z.write(self.photo, "OEBPS/test.png")
                z.write(self.jpg, "OEBPS/photo.jpg")
                if extra:
                    z.writestr(extra, b"test")

        book(None)
        r = self.run_file(p)
        with zipfile.ZipFile(r.output) as z:
            self.assertEqual(z.namelist()[0], "mimetype")
            self.assertEqual(z.infolist()[0].compress_type, zipfile.ZIP_STORED)
            self.assertEqual(z.read("OEBPS/01.xhtml"), b"<p>test</p>")
            self.assertLessEqual(len(z.read("OEBPS/photo.jpg")), self.jpg.stat().st_size)
        for extra in ["META-INF/encryption.xml", "../escape.png"]:
            book(extra)
            with self.assertRaises(CodecError):
                self.run_file(p)
        self.assertFalse((self.out / "escape.png").exists())
        self.assertEqual(len(list(self.out.iterdir())), 1)

    @unittest.skipUnless(tool("gs"), "Ghostscript unavailable")
    def test_pdf(self):
        p = self.root / "我的文档.pdf"
        subprocess.run(
            [
                "gs",
                "-q",
                "-dSAFER",
                "-dBATCH",
                "-dNOPAUSE",
                "-sDEVICE=pdfwrite",
                "-sOutputFile=" + str(p),
                "-",
            ],
            input=b"%!PS\n72 72 moveto 0 70 rlineto stroke showpage\n",
            check=True,
        )
        for i in range(4):
            r = self.run_file(p, document=i)
            self.assertTrue(r.output.read_bytes().startswith(b"%PDF-"))

    def test_paths_and_no_overwrite(self):
        folder = self.root / "输入目录"
        nested = folder / "nested"
        nested.mkdir(parents=True)
        p = nested / "-A [1].jpg"
        p.write_bytes(self.jpg.read_bytes())
        initial = p.read_bytes()
        (nested / "-A [1]-compressed.jpg").write_bytes(b"unrelated")
        items, errs = collect([folder, p])
        self.assertFalse(errs)
        self.assertEqual(len(items), 1)
        first = compress(items[0], Options(larger=True), self.out)
        second = compress(items[0], Options(larger=True), self.out)
        self.assertEqual(first.output, self.out / folder.name / "nested" / "-A [1]-compressed.jpg")
        self.assertNotEqual(first.output, second.output)
        self.assertEqual(p.read_bytes(), initial)
        self.assertEqual((nested / "-A [1]-compressed.jpg").read_bytes(), b"unrelated")

    def test_no_larger_output_and_cleanup(self):
        original = self.jpg.read_bytes()

        def fake(src, out, opts, r):
            out.write_bytes(original * 2)
            return "larger", False

        with patch("foldpress.codecs.encode", fake):
            r = compress(Item(self.jpg), Options(), self.out)
            self.assertIsNone(r.output)
        bad = self.root / "broken.jpg"
        bad.write_bytes(b"broken")
        with self.assertRaises(OSError):
            self.run_file(bad)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(original, self.jpg.read_bytes())
