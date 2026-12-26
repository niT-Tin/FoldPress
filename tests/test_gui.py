import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PIL import Image
from PySide6.QtCore import QSettings

from foldpress.gui import Window, application


class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name)
        for name in ["a.png", "b.png"]:
            Image.new("RGBA", (80, 50), (7, 180, 45, 200)).save(self.p / name)
        settings = QSettings(str(self.p / "test.ini"), QSettings.Format.IniFormat)
        patcher = patch("foldpress.gui.QSettings", return_value=settings)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.window = Window()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        self.window.close()
        self.wait(lambda: not self.window.task)

    def wait(self, predicate):
        deadline = time.monotonic() + 15
        while not predicate():
            self.app.processEvents()
            time.sleep(0.01)
            if time.monotonic() > deadline:
                self.fail("GUI timed out")
        self.app.processEvents()

    def test_quality_per_file_pause_resume_and_restore(self):
        w = self.window
        w.add_paths([self.p])
        self.wait(lambda: not w.task)
        self.assertEqual(len(w.rows), 2)
        w.rows[0].widget.setSelected(True)
        w.grades.button(1).click()
        w.image.setCurrentIndex(w.image.findData("webp"))
        w.pin(True)
        w.grades.button(3).click()
        w.image.setCurrentIndex(w.image.findData("jpg"))
        w.limit.setChecked(True)
        w.unit.setCurrentIndex(1)
        w.target.setValue(10)
        w.destination = self.p / "dest"
        w.close()
        w = self.window = Window()
        w.show()
        self.app.processEvents()
        self.assertEqual(w.rows[0].override.level, 1)
        self.assertEqual(w.options().target, 10240)
        self.assertLessEqual(w.unit.geometry().right(), w.controls.width())
        w.start_btn.click()
        w.start_btn.click()
        self.wait(lambda: not w.active)
        self.assertTrue(w.paused)
        self.assertTrue(w.rows[0].result.output.is_file())
        self.assertEqual(w.rows[0].result.output.suffix, ".webp")
        self.assertIn("Q80", w.rows[0].result.message)
        w.start_btn.click()
        self.wait(lambda: not w.running)
        self.assertEqual(w.rows[1].result.output.suffix, ".jpg")
        self.assertEqual(w.progress.value(), 1000)
        w.clear()
        self.assertEqual(w.tree.topLevelItemCount(), 0)
        self.assertFalse(w.start_btn.isEnabled())

    def test_stop_and_retry(self):
        w = self.window
        w.add_paths([self.p])
        self.wait(lambda: not w.task)
        w.start_btn.click()
        w.stop_btn.click()
        self.wait(lambda: not w.task)
        self.assertFalse(w.running)
        self.assertEqual(w.rows[1].state, "pending")
        w.start_btn.click()
        self.wait(lambda: not w.running)
        self.assertTrue(all(r.state in ("done", "skip") for r in w.rows))

    def test_compact_window_context_and_gpu_switch(self):
        from foldpress.vaapi import Device

        w = self.window
        w.resize(680, 480)
        self.wait(lambda: not w.detecting)
        w.gpu_ready({"h264": Device(Path("/dev/dri/renderD128"), "Test GPU", 1024)})
        self.assertFalse(w.sheet.isVisible())
        self.assertTrue(w.pick.isVisible())
        self.assertTrue(w.hw.isChecked())
        self.assertIn("Test GPU", w.hw.toolTip())
        w.resize(613, 661)
        w.destination = self.p / "very-long-folder-name"
        w.refresh()
        self.app.processEvents()
        self.assertLessEqual(w.minimumSizeHint().width(), w.width())
        self.assertLess(w.quality.geometry().right(), w.hw.geometry().left())
        w.hw.click()
        self.assertFalse(w.options().hardware)
        self.assertEqual(w.hw.text(), "CPU 编码")
        w.hw.click()
        w.limit.setChecked(True)
        self.assertFalse(w.hw.isEnabled())
        w.limit.setChecked(False)
        self.assertTrue(w.hw.isEnabled())
        w.add_paths([self.p / "a.png"])
        self.wait(lambda: not w.task and w.rows[0].preview)
        self.assertEqual(w.stack.currentWidget(), w.focused)
        self.assertFalse(w.hw.isVisible())
        self.assertTrue(w.start_btn.isVisible())
        w.open_settings()
        self.app.processEvents()
        self.assertFalse(w.video.isVisible())
        self.assertTrue(w.image.isVisible())
        self.assertFalse(w.document.isVisible())
        w.sheet.accept()
        w.add_paths([self.p / "b.png"])
        self.wait(lambda: not w.task)
        self.assertTrue(w.tree.isVisible())
        w.clear()
        self.assertTrue(w.pick.isVisible())

    def test_software_choice_survives_restart(self):
        w = self.window
        w.hw.setChecked(False)
        w.close()
        self.window = Window()
        self.assertFalse(self.window.options().hardware)
