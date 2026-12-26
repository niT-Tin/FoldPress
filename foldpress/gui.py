"""Qt desktop front end. One active job per window, UI updates via queued signals."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from dataclasses import asdict, dataclass
from pathlib import Path

from PySide6.QtCore import (
    QMimeData,
    QSettings,
    QSize,
    Qt,
    QThread,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QIcon,
    QKeySequence,
    QPalette,
    QShortcut,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import vaapi
from .art import LOGO, icon, thumbnail, tray
from .codecs import encoders
from .core import (
    AVIF,
    CRF,
    EXTENSIONS,
    GIF,
    JPEG,
    PNG,
    QP,
    WEBP,
    Cancelled,
    Item,
    Options,
    Result,
    Runner,
    collect,
    compress,
    fmt,
    tool,
)

ALIGN = Qt.AlignmentFlag.AlignCenter
TINT = {
    "image": ("#0e8065", "#e1f4eb"),
    "gif": ("#9d5e19", "#ffecd8"),
    "pdf": ("#bd453c", "#fde7e3"),
    "epub": ("#8850a5", "#f2e8fb"),
    "video": ("#396dae", "#e4efff"),
}


def box(layout, margin=0, spacing=8):
    layout.setContentsMargins(margin, margin, margin, margin)
    layout.setSpacing(spacing)
    return layout


def frame(name):
    w = QFrame()
    w.setObjectName(name)
    return w


def label(text, name="muted"):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(name)
    return w


def button(text, callback, glyph=None, name=""):
    w = QPushButton(text)
    w.setObjectName(name)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if glyph:
        w.setIcon(icon(glyph, {"primary": "#ffffff", "danger": "#ae4238"}.get(name, "#315950")))
        w.setIconSize(QSize(17, 17))
    w.clicked.connect(callback)
    return w


def combo(choices):
    w = QComboBox()
    for title, data in choices:
        w.addItem(title, data)
    w.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return w


def open_path(path):
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class Task(QThread):
    progress = Signal(float, str)
    result = Signal(object)

    def __init__(self, method):
        super().__init__()
        self.method = method
        self.cancel = threading.Event()

    def run(self):
        try:
            self.result.emit(self.method(Runner(self.cancel, self.progress.emit)))
        except Exception as exc:  # noqa: BLE001 - isolate each job at the queue boundary
            self.result.emit(exc)


@dataclass
class Row:
    item: Item
    widget: QTreeWidgetItem
    size: int
    state: str = "pending"
    result: Result | None = None
    override: Options | None = None
    preview: bytes = b""
    media_info: str = ""


class Window(QMainWindow):
    detected = Signal(object)
    preview_ready = Signal(object, object)

    def __init__(self, paths=()):
        super().__init__()
        self.setWindowTitle("FoldPress  ·  1.1")
        self.setWindowIcon(QIcon(LOGO))
        self.setAcceptDrops(True)
        self.setMinimumSize(560, 460)
        self.resize(820, 580)
        self.settings = QSettings("FoldPress", "FoldPress")
        self.rows = []
        self.task = None
        self.active = None
        self.running = self.paused = self.stopping = self.quitting = False
        self.destination = None
        self.opts = Options()
        self.devices = {}
        self.detecting = bool(vaapi.devices())
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(2)
        self.detected.connect(self.gpu_ready)
        self.preview_ready.connect(self.set_preview)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        layout = box(QVBoxLayout(root), spacing=0)
        header = frame("header")
        bar = box(QHBoxLayout(header), spacing=6)
        bar.setContentsMargins(20, 12, 16, 10)
        mark = QLabel()
        mark.setPixmap(QIcon(LOGO).pixmap(29, 29))
        bar.addWidget(mark)
        bar.addWidget(label("FoldPress", "brand"))
        self.count = label("")
        bar.addSpacing(5)
        bar.addWidget(self.count)
        bar.addStretch()
        self.add_btn = button("添加", self.choose, "add", "flat")
        self.folder_btn = button("", self.choose_folder, "folder", "flat")
        self.clear_btn = button("", self.clear, "clean", "flat")
        self.settings_btn = button("", self.open_settings, "tune", "flat")
        details = button("", self.health, "info", "flat")
        for control, title in [
            (self.add_btn, "添加文件  Ctrl+O"),
            (self.folder_btn, "添加文件夹  Ctrl+Shift+O"),
            (self.clear_btn, "清空队列"),
            (self.settings_btn, "压缩设置  Ctrl+,"),
            (details, "工具与显卡状态"),
        ]:
            control.setToolTip(title)
            control.setAccessibleName(title.split("  ")[0])
            if not control.text():
                control.setFixedSize(34, 34)
                control.setIconSize(QSize(20, 20))
            bar.addWidget(control)
        layout.addWidget(header)
        layout.addWidget(self.queue(), 1)
        layout.addWidget(self.footer())
        self.sheet = self.panel()
        self.restore()
        self.refresh()
        self.pick.setFocus()
        if self.detecting:
            self.pool.start(self.detect_devices)
        for key, method in [
            ("Ctrl+,", self.open_settings),
            ("Ctrl+O", self.choose),
            ("Ctrl+Shift+O", self.choose_folder),
            ("Ctrl+V", self.paste),
            ("Delete", self.remove),
            ("Ctrl+Return", self.begin),
        ]:
            QShortcut(QKeySequence(key), self, activated=method)
        if paths:
            QTimer.singleShot(0, lambda: self.add_paths(paths))

    def queue(self):
        card = frame("queue")
        body = box(QVBoxLayout(card), 0, 0)
        self.stack = QStackedWidget()
        self.empty = frame("empty")
        center = box(QVBoxLayout(self.empty), 8, 7)
        center.addStretch(5)
        art = QLabel()
        art.setPixmap(tray())
        center.addWidget(art, 0, ALIGN)
        center.addSpacing(2)
        self.headline = label("拖入文件或文件夹", "hero")
        center.addWidget(self.headline, 0, ALIGN)
        center.addWidget(label("支持视频、图片、GIF、PDF 和 EPUB"), 0, ALIGN)
        center.addSpacing(15)
        actions = box(QHBoxLayout(), spacing=8)
        self.pick = button("选择文件", self.choose, "add", "primary")
        self.pick.setToolTip("选择文件  Ctrl+O")
        self.pick.setFixedSize(137, 42)
        actions.addStretch()
        actions.addWidget(self.pick)
        self.pick_dir = button("", self.choose_folder, "folder")
        self.pick_dir.setToolTip("选择文件夹  Ctrl+Shift+O")
        self.pick_dir.setAccessibleName("选择文件夹")
        self.pick_dir.setFixedSize(44, 42)
        self.pick_dir.setIconSize(QSize(20, 20))
        actions.addWidget(self.pick_dir)
        actions.addStretch()
        center.addLayout(actions)
        center.addSpacing(5)
        center.addWidget(label("或按 Ctrl + V 粘贴", "note"), 0, ALIGN)
        center.addStretch(6)
        self.stack.addWidget(self.empty)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["文件名", "原大小", "输出大小", "状态"])
        self.tree.setIconSize(QSize(60, 40))
        self.tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for j, width in ((1, 105), (2, 105), (3, 108)):
            self.tree.setColumnWidth(j, width)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.menu)
        self.tree.itemDoubleClicked.connect(self.reveal)
        listing = QWidget()
        files = box(QVBoxLayout(listing), 0, 0)
        files.setContentsMargins(20, 5, 20, 0)
        files.addWidget(self.tree)
        self.stack.addWidget(listing)
        self.focused = QWidget()
        single = box(QVBoxLayout(self.focused), 0, 7)
        single.addStretch()
        self.poster = QLabel()
        self.poster.setAlignment(ALIGN)
        single.addWidget(self.poster, 0, ALIGN)
        single.addSpacing(8)
        self.filename = label("", "title")
        single.addWidget(self.filename, 0, ALIGN)
        self.summary = label("")
        single.addWidget(self.summary, 0, ALIGN)
        actions = box(QHBoxLayout(), spacing=8)
        actions.addStretch()
        self.reveal_btn = button(
            "所在文件夹", lambda: self.reveal(self.rows[0].widget), "folder", "flat"
        )
        self.more_btn = button("更多", self.more, "more", "flat")
        actions.addWidget(self.reveal_btn)
        actions.addWidget(self.more_btn)
        actions.addStretch()
        single.addLayout(actions)
        single.addStretch()
        self.focused.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.focused.customContextMenuRequested.connect(
            lambda pos: self.more(at=self.focused.mapToGlobal(pos))
        )
        self.stack.addWidget(self.focused)
        self.stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        body.addWidget(self.stack, 1)
        self.status = label("", "state")
        self.status.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        body.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1000)
        body.addWidget(self.progress)
        return card

    def panel(self):
        sheet = QDialog(self)
        sheet.setWindowTitle("FoldPress · 压缩设置")
        sheet.setObjectName("sheet")
        sheet.setFixedWidth(408)
        body = box(QVBoxLayout(sheet), 0, 0)
        top = box(QHBoxLayout())
        top.setContentsMargins(23, 12, 17, 7)
        top.addWidget(label("压缩设置", "title"))
        top.addStretch()
        top.addWidget(
            button("恢复默认", lambda: self.apply(Options(hardware=True)), "reset", "flat")
        )
        body.addLayout(top)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        inner.setObjectName("settings")
        scroll.setWidget(inner)
        self.controls = inner
        body.addWidget(scroll)
        col = box(QVBoxLayout(inner), 0, 12)
        col.setContentsMargins(23, 5, 23, 9)
        self.quality_box = QWidget()
        quality = box(QVBoxLayout(self.quality_box), 0, 8)
        levels = box(QHBoxLayout(), spacing=3)
        self.grades = QButtonGroup(self)
        for i in range(self.quality.count()):
            grade = button(self.quality.itemText(i), self.hint, name="grade")
            grade.setCheckable(True)
            self.grades.addButton(grade, i)
            levels.addWidget(grade, 1)
        quality.addLayout(levels)
        self.explain = label("", "note")
        self.explain.setWordWrap(True)
        quality.addWidget(self.explain)
        col.addWidget(self.quality_box)
        self.video = combo(
            [
                ("MP4  ·  H.264", "h264"),
                ("MP4  ·  H.265", "h265"),
                ("MP4  ·  H.266", "h266"),
                ("WebM  ·  VP9", "vp9"),
                ("GIF 动图", "gif"),
                ("提取 MP3", "mp3"),
            ]
        )
        if "libvvenc" not in encoders():
            self.video.setItemText(2, "H.266（不可用）")
            self.video.model().item(2).setEnabled(False)
        self.image = combo(
            [
                ("原格式优先", "auto"),
                ("JPEG", "jpg"),
                ("PNG", "png"),
                ("WebP", "webp"),
                ("AVIF", "avif"),
            ]
        )
        self.document = combo(
            [
                ("最佳  ·  prepress", 0),
                ("高  ·  printer", 1),
                ("均衡  ·  ebook", 2),
                ("小体积  ·  screen", 3),
            ]
        )
        self.edge = QSpinBox()
        self.edge.setRange(0, 32768)
        self.edge.setSingleStep(100)
        self.edge.setSpecialValueText("保持原尺寸")
        self.edge.setSuffix(" px")
        self.fps = QSpinBox()
        self.fps.setRange(0, 240)
        self.fps.setSpecialValueText("自动")
        self.fps.setSuffix(" fps")
        grid = box(QGridLayout(), spacing=10)
        self.fields = {}
        grid.setColumnStretch(1, 1)
        for i, (caption, control) in enumerate(
            [
                ("视频格式", self.video),
                ("图片格式", self.image),
                ("PDF / EPUB", self.document),
                ("长边上限", self.edge),
                ("帧率上限", self.fps),
            ]
        ):
            self.fields[control] = label(caption, "sub")
            grid.addWidget(self.fields[control], i, 0)
            grid.addWidget(control, i, 1)
        col.addLayout(grid)
        col.addWidget(frame("separator"))
        self.limit = QCheckBox("目标大小")
        self.target = QDoubleSpinBox()
        self.target.setDecimals(2)
        self.target.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.target.setMinimumWidth(84)
        self.target.setRange(0.01, 99999)
        self.target.setValue(5)
        self.unit = combo([("MiB", 1048576), ("KiB", 1024)])
        self.unit.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.unit.setFixedWidth(81)
        self.target_box = QWidget()
        target_col = box(QVBoxLayout(self.target_box), 0, 4)
        target_row = box(QHBoxLayout(), spacing=7)
        target_row.addWidget(self.limit)
        target_row.addWidget(self.target, 1)
        target_row.addWidget(self.unit)
        target_col.addLayout(target_row)
        self.target_info = label("", "note")
        target_col.addWidget(self.target_info)
        col.addWidget(self.target_box)
        self.mute = QCheckBox("移除视频声音")
        self.meta = QCheckBox("保留修改时间与视频元数据")
        self.larger = QCheckBox("体积未减小时也保存副本")
        self.larger.setToolTip("改变格式、编码器或指定视频变换时始终输出")
        col.addWidget(self.mute)
        col.addWidget(self.meta)
        col.addWidget(self.larger)
        col.addStretch()
        buttons = box(QHBoxLayout())
        buttons.setContentsMargins(20, 10, 20, 16)
        buttons.addStretch()
        done = button("完成", sheet.accept, name="primary")
        done.setDefault(True)
        done.setFixedWidth(94)
        buttons.addWidget(done)
        body.addLayout(buttons)
        sheet.finished.connect(lambda _: self.save())
        self.limit.toggled.connect(self.hint)
        self.video.currentIndexChanged.connect(self.hint)
        self.image.currentIndexChanged.connect(self.hint)
        self.document.currentIndexChanged.connect(self.hint)
        inner.resize(sheet.width(), inner.sizeHint().height())
        col.activate()
        target_col.activate()
        return sheet

    def open_settings(self):
        if self.task or self.running:
            return
        self.hint()
        self.controls.layout().activate()
        height = self.controls.sizeHint().height() + 137
        self.sheet.resize(408, min(height, self.screen().availableGeometry().height() - 70))
        self.sheet.open()

    def footer(self):
        foot = frame("footer")
        row = box(QHBoxLayout(foot), spacing=10)
        row.setContentsMargins(17, 14, 20, 14)
        self.browse = button("原文件夹", self.set_folder, "folder", "flat")
        self.browse.setMaximumWidth(154)
        row.addWidget(self.browse)
        self.reset_folder = button("", self.same_folder, "reset", "flat")
        self.reset_folder.setToolTip("恢复为源文件所在目录")
        self.reset_folder.setAccessibleName("恢复默认保存位置")
        row.addWidget(self.reset_folder)
        row.addStretch()
        self.quality_title = label("画质")
        row.addWidget(self.quality_title)
        self.quality = combo([(x, i) for i, x in enumerate(["最高", "高", "均衡", "中", "小体积"])])
        self.quality.setFixedSize(100, 38)
        self.quality.setToolTip("图片、视频和 GIF 画质")
        self.quality.activated.connect(lambda i: self.grades.button(i).click())
        self.quality.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row.addWidget(self.quality)
        self.doc_quality = combo([(x, i) for i, x in enumerate(["最佳", "高", "均衡", "小体积"])])
        self.doc_quality.setFixedSize(100, 38)
        self.doc_quality.activated.connect(lambda i: self.document.setCurrentIndex(i))
        self.doc_quality.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row.addWidget(self.doc_quality)
        self.hw = button("GPU 加速", self.hint, "bolt", "gpu")
        self.hw.setCheckable(True)
        self.hw.setFixedSize(110, 38)
        row.addWidget(self.hw)
        self.stop_btn = button("取消", self.stop, "stop", "danger")
        self.start_btn = button("开始压缩", self.begin, "compress", "primary")
        self.start_btn.setFixedSize(144, 40)
        row.addWidget(self.stop_btn)
        row.addWidget(self.start_btn)
        return foot

    def detect_devices(self):
        self.detected.emit({mode: vaapi.available(mode) for mode in vaapi.HARDWARE})

    def gpu_ready(self, devices):
        self.devices = devices
        self.detecting = False
        self.hint()

    def hint(self):
        i = max(0, self.grades.checkedId())
        self.quality.setCurrentIndex(i)
        self.doc_quality.setCurrentIndex(self.document.currentIndex())
        limited = self.limit.isChecked()
        self.target.setEnabled(limited)
        self.unit.setEnabled(limited)
        v = self.video.currentData()
        self.mute.setEnabled(v not in ("gif", "mp3"))
        kinds = {r.item.kind for r in self.rows} or {"video", "image", "gif", "pdf", "epub"}
        video, picture = "video" in kinds, "image" in kinds
        docs = bool(kinds & {"pdf", "epub"})
        media = video or picture or "gif" in kinds
        is_video = video and v not in ("gif", "mp3")
        for field, show in [
            (self.video, video),
            (self.image, picture),
            (self.document, docs),
            (self.edge, media and (not video or v != "mp3" or picture or "gif" in kinds)),
            (self.fps, (video and v != "mp3") or "gif" in kinds),
        ]:
            field.setVisible(show)
            self.fields[field].setVisible(show)
        self.mute.setVisible(is_video)
        self.target_box.setVisible(is_video or picture)
        self.target_info.setText(
            "视频按码率估算大小，启用后使用 CPU 编码" if is_video else "目标大小仅适用于 JPEG"
        )
        self.quality_title.setText("画质" if media else "文档质量")
        self.quality_box.setVisible(media)
        self.quality.setVisible(media and not self.running)
        self.doc_quality.setVisible(not media and not self.running)
        device = self.devices.get(v)
        self.hw.setVisible(is_video and not self.running)
        usable = bool(device and not limited)
        self.hw.setEnabled(usable and not self.running and not self.task)
        gpu = usable and self.hw.isChecked()
        self.hw.setText("GPU 加速" if gpu else "检测中" if self.detecting else "CPU 编码")
        self.hw.setIcon(icon("bolt" if gpu else "chip", "#08745c" if gpu else "#61706e"))
        if limited:
            tip = "目标大小模式使用 CPU 编码"
        elif v not in vaapi.HARDWARE:
            tip = "仅 H.264 和 H.265 支持 GPU 加速"
        elif device:
            tip = device.name + (
                " · 已启用硬件编码，点击切换为 CPU" if gpu else " · 点击启用 GPU 加速"
            )
        else:
            tip = "正在检测显卡" if self.detecting else "未检测到可用的 VA-API 硬件编码器"
        self.hw.setToolTip(tip)
        vtext = {"gif": f"GIF Q{GIF[i]}", "mp3": "MP3 Q0"}.get(
            v, "目标码率" if limited else (f"QP {QP[i]}" if v == "h266" else f"CRF {CRF[i]}")
        )
        itext = {
            "png": f"PNG 0–{PNG[i]}",
            "webp": f"WebP Q{WEBP[i]}",
            "avif": f"AVIF CRF {AVIF[i]}",
        }.get(self.image.currentData(), "JPEG 二分试算" if limited else f"JPEG q={JPEG[i]}")
        bits = []
        if video:
            bits.append(f"GPU · QP {vaapi.GPU_QP[i]}" if gpu else vtext)
        if picture:
            bits.append(itext)
        if "gif" in kinds and v != "gif":
            bits.append(f"GIF Q{GIF[i]}")
        self.explain.setText("    ·    ".join(bits))
        self.quality.setToolTip(self.explain.text())

    def apply(self, opts):
        self.grades.button(opts.level).setChecked(True)
        self.video.setCurrentIndex(self.video.findData(opts.video))
        self.image.setCurrentIndex(self.image.findData(opts.image))
        self.document.setCurrentIndex(opts.document)
        self.edge.setValue(opts.edge)
        self.fps.setValue(opts.fps)
        self.limit.setChecked(bool(opts.target))
        self.unit.setCurrentIndex(1 if opts.target and opts.target < 1048576 else 0)
        self.target.setValue(opts.target / self.unit.currentData() if opts.target else 5)
        for field, val in [
            (self.mute, opts.mute),
            (self.hw, opts.hardware),
            (self.meta, opts.metadata),
            (self.larger, opts.larger),
        ]:
            field.setChecked(val)
        self.hint()

    def options(self):
        return Options(
            level=self.grades.checkedId(),
            document=self.document.currentIndex(),
            image=self.image.currentData(),
            video=self.video.currentData(),
            target=round(self.target.value() * self.unit.currentData())
            if self.limit.isChecked()
            else 0,
            edge=self.edge.value(),
            fps=self.fps.value(),
            mute=self.mute.isChecked(),
            hardware=self.hw.isChecked(),
            metadata=self.meta.isChecked(),
            larger=self.larger.isChecked(),
        )

    def restore(self):
        self.apply(Options(hardware=True))
        try:
            data = json.loads(self.settings.value("state", "{}"))
            stored = data.get("options", {})
            # Versions before 1.1 only stored a decode preference.
            if not data.get("gpu_setting") and not data.get("pending"):
                stored["hardware"] = True
            self.apply(Options(**stored))
            if data.get("directory"):
                self.destination = Path(data["directory"])
            for path, rel, *saved in data.get("pending", []):
                source, rel = Path(path), Path(rel)
                if (
                    source.is_absolute()
                    and source.is_file()
                    and source.suffix.lower() in EXTENSIONS
                    and not rel.is_absolute()
                    and ".." not in rel.parts
                ):
                    self.append(Item(source, rel))
                    if saved and saved[0]:
                        self.override_row(self.rows[-1], Options(**saved[0]))
            if self.rows:
                self.status.setText(f"已恢复 {len(self.rows)} 个未完成任务")
        except (ValueError, TypeError, OSError, AttributeError):
            self.apply(Options(hardware=True))

    def save(self):
        try:
            opts = self.options()
        except ValueError:
            opts = self.opts
        data = {
            "gpu_setting": True,
            "options": asdict(opts),
            "directory": str(self.destination or ""),
            "pending": [
                [str(r.item.path), str(r.item.relative), asdict(r.override) if r.override else None]
                for r in self.rows
                if r.state in ("pending", "working", "error", "cancelled")
            ],
        }
        self.settings.setValue("state", json.dumps(data, ensure_ascii=False))
        self.settings.sync()

    def choose(self):
        if self.running or self.task:
            return
        pattern = " ".join("*" + ext for ext in EXTENSIONS)
        files, _ = QFileDialog.getOpenFileNames(
            self, "添加文件", "", f"支持的文件 ({pattern});;所有文件 (*)"
        )
        self.add_paths(files)

    def choose_folder(self):
        if not self.running and not self.task:
            path = QFileDialog.getExistingDirectory(self, "添加文件夹")
            if path:
                self.add_paths([path])

    def set_folder(self):
        path = QFileDialog.getExistingDirectory(self, "选择输出目录", str(self.destination or ""))
        if path:
            self.destination = Path(path)
            self.refresh()

    def same_folder(self):
        self.destination = None
        self.refresh()

    def paste(self):
        data = QApplication.clipboard().mimeData()
        if data and data.hasUrls():
            self.add_paths([u.toLocalFile() for u in data.urls() if u.isLocalFile()])
        elif not self.running:
            self.status.setText("请先在文件管理器中复制文件或目录")
            self.status.show()

    def dragEnterEvent(self, event):
        if (
            not self.running
            and not self.task
            and any(u.isLocalFile() for u in event.mimeData().urls())
        ):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.drag_feedback(True)

    def drag_feedback(self, active):
        self.headline.setText("松开即可添加" if active else "拖入文件或文件夹")
        self.stack.setObjectName("dragging" if active else "")
        self.stack.style().unpolish(self.stack)
        self.stack.style().polish(self.stack)

    def dragLeaveEvent(self, event):
        self.drag_feedback(False)
        event.accept()

    def dropEvent(self, event):
        self.drag_feedback(False)
        self.add_paths([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def add_paths(self, paths):
        if not paths or self.running or self.task:
            return
        self.status.setText("正在收集文件…")
        self.launch_task(lambda run: collect(paths), self.added)
        self.refresh()

    def launch_task(self, method, callback):
        self.response = None
        task = self.task = Task(method)
        task.progress.connect(self.show_progress)
        task.result.connect(self.receive)
        self.callback = callback
        task.finished.connect(self.task_finished)
        task.start()

    def receive(self, value):
        self.response = value

    def task_finished(self):
        self.task.deleteLater()
        self.task = None
        self.callback(self.response)
        if self.quitting:
            self.close()

    def added(self, response):
        if isinstance(response, Exception):
            self.status.setText(str(response))
        else:
            items, errors = response
            seen = {row.item.path for row in self.rows}
            added = 0
            self.tree.setUpdatesEnabled(False)
            for item in items:
                if item.path not in seen:
                    try:
                        self.append(item)
                        added += 1
                    except OSError as exc:
                        errors.append(str(exc))
            self.tree.setUpdatesEnabled(True)
            self.status.setText(
                (f"已添加 {added} 个文件" if errors else "")
                if added
                else ("没有可添加的新文件" if items else "未找到支持的文件")
            )
            if errors:
                self.status.setText(self.status.text() + f"  ·  已跳过 {len(errors)} 项")
            self.status.setToolTip("\n".join(errors[:10]))
        self.save()
        self.refresh()

    def append(self, item):
        size = item.path.stat().st_size
        view = QTreeWidgetItem([item.path.name, fmt(size), "—", "待处理"])
        view.setIcon(0, icon(item.kind, *TINT[item.kind]))
        view.setToolTip(0, str(item.path))
        self.tree.addTopLevelItem(view)
        row = Row(item, view, size)
        self.rows.append(row)
        if len(self.rows) <= 30 and item.kind in ("video", "image", "gif") and tool("ffmpeg"):
            self.pool.start(lambda: self.load_preview(row))

    def load_preview(self, row):
        if self.quitting:
            return
        try:
            seek = []
            description = ""
            if row.item.kind == "video" and tool("ffprobe"):
                probe = subprocess.run(
                    [
                        tool("ffprobe"),
                        "-v",
                        "error",
                        "-protocol_whitelist",
                        "file,pipe",
                        "-select_streams",
                        "V:0",
                        "-show_entries",
                        "format=duration:stream=width,height",
                        "-of",
                        "json",
                        "-i",
                        str(row.item.path),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    timeout=4,
                    check=False,
                )
                if probe.returncode == 0:
                    info = json.loads(probe.stdout)
                    if info.get("streams"):
                        stream = info["streams"][0]
                        description = f"{stream['width']} × {stream['height']}"
                    length = float(info.get("format", {}).get("duration", 0))
                    if 1 < length < 604800:
                        seek = ["-ss", str(min(length * 0.2, 30))]
                        minutes, seconds = divmod(round(length), 60)
                        description += f"   ·   {minutes}:{seconds:02d}"
            frame = subprocess.run(
                [
                    tool("ffmpeg"),
                    "-v",
                    "error",
                    "-nostdin",
                    "-protocol_whitelist",
                    "file,pipe",
                    "-threads",
                    "1",
                    *seek,
                    "-i",
                    str(row.item.path),
                    "-map",
                    "0:V:0",
                    "-frames:v",
                    "1",
                    "-vf",
                    "scale=840:480:force_original_aspect_ratio=decrease",
                    "-threads",
                    "1",
                    "-c:v",
                    "png",
                    "-f",
                    "image2pipe",
                    "-",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=5,
            )
            if frame.returncode == 0 and frame.stdout:
                self.preview_ready.emit(row, (frame.stdout, description))
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            pass

    def set_preview(self, row, data):
        if any(row is entry for entry in self.rows):
            row.preview, row.media_info = data
            row.widget.setIcon(0, QIcon(thumbnail(row.preview, compact=True)))
            if len(self.rows) == 1:
                self.update_single()

    def update_single(self):
        row = self.rows[0]
        view = row.widget
        original = row.item.path
        if row.preview:
            height = min(240, max(140, self.height() - 340))
            self.poster.setPixmap(thumbnail(row.preview, height=height))
        else:
            self.poster.setPixmap(icon(row.item.kind, *TINT[row.item.kind]).pixmap(76, 76))
        self.filename.setText(
            self.filename.fontMetrics().elidedText(
                view.text(0), Qt.TextElideMode.ElideMiddle, self.width() - 100
            )
        )
        self.filename.setToolTip(view.toolTip(0))
        output = row.result and row.result.output
        self.reveal_btn.setText("查看输出目录" if output else "所在文件夹")
        if output:
            bits = [fmt(row.size) + "   →   " + fmt(row.result.after), view.text(3)]
            if row.item.kind == "video":
                bits.append(
                    "GPU 编码"
                    if row.result.message.startswith("GPU ")
                    and "切换 CPU" not in row.result.message
                    else "CPU 编码"
                )
        else:
            bits = [original.suffix.upper()[1:], row.media_info, fmt(row.size)]
            if row.state not in ("pending", "working"):
                bits.append(view.text(3))
        self.summary.setText("   ·   ".join(filter(None, bits)))
        self.summary.setToolTip(view.toolTip(3))

    def more(self, checked=False, at=None):
        if len(self.rows) == 1:
            view = self.rows[0].widget
            view.setSelected(True)
            self.context_menu(
                view, at or self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft())
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "browse"):
            self.fit_width()
        if hasattr(self, "stack") and self.stack.currentIndex() == 2 and len(self.rows) == 1:
            self.update_single()

    def fit_width(self):
        self.count.setVisible(len(self.rows) > 1 and self.width() >= 590)
        self.quality_title.setVisible(not self.running and self.width() >= 600)
        name = self.destination.name or "/" if self.destination else "原文件夹"
        available = max(0, min(102, self.width() - 551))
        self.browse.setAccessibleName("保存到 " + name)
        self.browse.setText(
            self.browse.fontMetrics().elidedText(name, Qt.TextElideMode.ElideMiddle, available)
            if available >= 38
            else ""
        )
        self.browse.setToolTip("更改保存位置 · " + str(self.destination or "原文件所在目录"))

    def clear(self):
        if self.running or self.task:
            return
        self.rows.clear()
        self.poster.clear()
        self.tree.clear()
        self.status.setText("")
        self.status.setToolTip("")
        self.progress.setValue(0)
        self.save()
        self.refresh()

    def remove(self):
        if self.running or self.task:
            return
        for w in self.tree.selectedItems():
            index = self.tree.indexOfTopLevelItem(w)
            self.tree.takeTopLevelItem(index)
            self.rows.pop(index)
        if not self.rows:
            self.clear()
        else:
            self.status.setText("已从队列移除所选文件")
            self.save()
            self.refresh()

    def reveal(self, w, column=0):
        r = self.rows[self.tree.indexOfTopLevelItem(w)]
        path = r.result.output if r.result and r.result.output else r.item.path
        open_path(path.parent)

    def override_row(self, row, opts):
        row.override = opts
        row.state, row.result = "pending", None
        w = row.widget
        w.setText(0, ("◆  " if opts else "") + row.item.path.name)
        w.setText(2, "—")
        w.setText(3, "单独设置" if opts else "待处理")
        w.setForeground(3, QColor("#276d94" if opts else "#567069"))
        info = "使用全局设置"
        if opts:
            grade = self.grades.button(opts.level).text()
            info = (
                f"固定设置 · {grade} · {opts.video.upper()} · 图片 {opts.image.upper()} · "
                f"文档 {self.document.itemText(opts.document)}"
            )
            if opts.target:
                info += " · 目标 " + fmt(opts.target)
            if opts.edge:
                info += f" · 长边 {opts.edge}px"
            if opts.fps:
                info += f" · {opts.fps}fps"
            if opts.hardware and opts.video in vaapi.HARDWARE and not opts.target:
                info += " · 优先 GPU"
            if opts.mute:
                info += " · 静音"
        w.setToolTip(0, str(row.item.path) + "\n" + info)
        w.setToolTip(3, info)

    def selected_rows(self):
        return [self.rows[self.tree.indexOfTopLevelItem(w)] for w in self.tree.selectedItems()]

    def pin(self, fixed):
        try:
            options = self.options() if fixed else None
        except ValueError as exc:
            QMessageBox.warning(self, "设置错误", str(exc))
            return
        selected = self.selected_rows()
        for row in selected:
            self.override_row(row, options)
        self.status.setText(
            f"已为 {len(selected)} 个文件" + ("固定当前压缩设置" if fixed else "恢复全局设置")
        )
        self.save()
        self.refresh()

    def copy_results(self):
        urls = [
            QUrl.fromLocalFile(str(r.result.output))
            for r in self.selected_rows()
            if r.result and r.result.output and r.result.output.exists()
        ]
        if urls:
            data = QMimeData()
            data.setUrls(urls)
            QApplication.clipboard().setMimeData(data)
            self.status.setText(f"已复制 {len(urls)} 个输出文件")
            self.status.show()

    def menu(self, pos):
        w = self.tree.itemAt(pos)
        if w is None:
            return
        self.context_menu(w, self.tree.viewport().mapToGlobal(pos))

    def context_menu(self, w, at):
        m = QMenu(self)
        m.addAction("打开所在目录", lambda: self.reveal(w))
        m.addAction(
            "查看详情", lambda: QMessageBox.information(self, "任务详情", w.toolTip(3) or w.text(3))
        )
        if not self.running and not self.task:
            if any(r.result and r.result.output for r in self.selected_rows()):
                m.addAction("复制输出文件", self.copy_results)
            m.addSeparator()
            m.addAction("将当前设置固定到所选文件", lambda: self.pin(True))
            selected = self.rows[self.tree.indexOfTopLevelItem(w)]
            if selected.override:
                m.addAction("载入此项设置", lambda: self.apply(selected.override))
            if any(r.override for r in self.selected_rows()):
                m.addAction("恢复使用全局设置", lambda: self.pin(False))
            m.addSeparator()
            m.addAction("移出队列", self.remove)
        m.exec(at)
        m.deleteLater()

    def refresh(self):
        busy = self.running or bool(self.task)
        present = bool(self.rows)
        single = len(self.rows) == 1
        self.stack.setCurrentIndex(2 if single else 1 if present else 0)
        if single:
            self.update_single()
        total = sum(r.size for r in self.rows)
        self.count.setText(f"{len(self.rows)} 个文件  ·  {fmt(total)}" if present else "")
        self.status.setVisible(bool(self.status.text()))
        self.progress.setVisible(self.running)
        for widget in (self.add_btn, self.folder_btn, self.clear_btn, self.start_btn):
            widget.setVisible(present)
        self.fit_width()
        for w in [
            self.controls,
            self.pick,
            self.pick_dir,
            self.quality,
            self.doc_quality,
            self.settings_btn,
            self.add_btn,
            self.folder_btn,
            self.reset_folder,
            self.browse,
        ]:
            w.setEnabled(not busy)
        self.browse.setVisible(not self.running)
        self.reset_folder.setVisible(not self.running and bool(self.destination))
        self.clear_btn.setEnabled(bool(self.rows) and not busy)
        self.stop_btn.setVisible(self.running)
        self.start_btn.setVisible(present and (not self.running or not single))
        self.stop_btn.setEnabled(not self.stopping)
        self.start_btn.setEnabled(
            bool(self.rows) and not self.stopping and (self.running or not busy)
        )
        if self.running:
            text, glyph = (
                ("继续队列" if not self.active else "取消暂停请求", "play")
                if self.paused
                else ("本项后暂停", "pause")
            )
        else:
            complete = self.rows and all(r.state in ("done", "skip") for r in self.rows)
            text, glyph = ("重新压缩" if complete else "开始压缩", "compress")
        self.start_btn.setText(text)
        self.start_btn.setIcon(icon(glyph, "#ffffff"))
        self.hint()

    def begin(self):
        if self.stopping:
            return
        if self.running:
            if len(self.rows) == 1:
                return
            self.paused = not self.paused
            self.refresh()
            if not self.paused and not self.active:
                self.advance()
            return
        if self.task or not self.rows:
            return
        try:
            self.opts = self.options()
        except ValueError as exc:
            QMessageBox.warning(self, "设置错误", str(exc))
            return
        self.running = True
        self.paused = False
        self.stopping = False
        rerun = all(r.state in ("done", "skip") for r in self.rows)
        for r in self.rows:
            if rerun or r.state not in ("done", "skip"):
                r.state, r.result = "pending", None
                r.widget.setText(2, "—")
                r.widget.setText(3, "待处理")
                r.widget.setForeground(3, QColor("#567069"))
                r.widget.setToolTip(3, "")
        self.save()
        self.advance()

    def advance(self):
        pending = next((r for r in self.rows if r.state == "pending"), None)
        if self.stopping or not pending:
            self.running = False
            saved = sum(r.result.before - r.result.after for r in self.rows if r.result)
            done = sum(r.state == "done" for r in self.rows)
            kept = sum(r.state == "skip" for r in self.rows)
            failed = sum(r.state == "error" for r in self.rows)
            text = "已取消" if self.stopping else "已完成"
            delta = "节省 " + fmt(saved) if saved >= 0 else "增加 " + fmt(-saved)
            self.status.setText(
                "   ·   ".join(
                    filter(
                        None,
                        [
                            text,
                            f"输出 {done}" if done else "",
                            f"保留 {kept}" if kept else "",
                            f"失败 {failed}" if failed else "",
                            delta if saved else "",
                        ],
                    )
                )
            )
            if not self.stopping:
                self.progress.setValue(1000)
            self.stopping = self.paused = False
            self.save()
            self.refresh()
            return
        if self.paused:
            self.status.setText("队列已暂停")
            self.refresh()
            return
        self.active = pending
        self.active.state = "working"
        self.tree.scrollToItem(pending.widget)
        self.show_progress(0, "准备压缩")
        self.launch_task(
            lambda run: compress(
                pending.item, pending.override or self.opts, self.destination, run
            ),
            self.completed,
        )
        self.refresh()

    def show_progress(self, fraction, text):
        if self.active:
            idx = self.tree.indexOfTopLevelItem(self.active.widget)
            self.active.widget.setText(3, f"{fraction:.0%}")
            self.status.setText(f"{idx + 1}/{len(self.rows)}    ·    {text}    ·    {fraction:.0%}")
            self.status.setToolTip(self.active.item.path.name)
            self.progress.setValue(round(1000 * (idx + fraction) / len(self.rows)))

    def completed(self, response):
        row, self.active = self.active, None
        if isinstance(response, Result):
            row.result = response
            row.state = "done" if response.output else "skip"
            status = ("未达标" if response.missed else "已完成") if response.output else "保留原件"
            if response.output and not response.missed and response.after < response.before:
                status = f"节省 {1 - response.after / response.before:.1%}"
            color = "#a65c18" if response.missed else "#087457"
            row.widget.setText(2, fmt(response.after) if response.output else "—")
            detail = f"{response.message}\n{response.output or response.source}"
        elif isinstance(response, Cancelled):
            status, color, row.state, detail = "已取消", "#725534", "cancelled", "已清理临时文件"
        else:
            status, color, row.state, detail = "失败", "#b64435", "error", str(response)
        row.widget.setText(3, status)
        row.widget.setForeground(3, QColor(color))
        row.widget.setToolTip(3, detail)
        row.widget.setToolTip(0, str(row.item.path) + "\n" + detail)
        self.save()
        self.advance()

    def stop(self):
        self.stopping = True
        if self.task:
            self.task.cancel.set()
            self.status.setText("正在停止…")
            self.refresh()
        else:
            self.advance()

    def closeEvent(self, event):
        self.quitting = True
        self.pool.clear()
        if self.task:
            self.stop()
            event.ignore()
            return
        self.save()
        event.accept()

    def health(self):
        lines = ["视频硬件编码"]
        for mode, encoder in vaapi.HARDWARE.items():
            device = self.devices.get(mode)
            desc = (
                f"{device.name} ({device.path})"
                if device
                else "检测中"
                if self.detecting
                else "不可用"
            )
            lines.append(f"{encoder}   {desc}")
        lines.append("\n本机工具路径")
        for n in ("ffmpeg", "ffprobe", "gifski", "pngquant", "gs"):
            lines.append(f"{n}   {tool(n) or '未找到'}")
        lines.append("\n视频与图片编码器")
        for n in ("libx264", "libx265", "libvvenc", "libvpx-vp9", "libaom-av1", "libmp3lame"):
            lines.append(f"{n}    {'可用' if n in encoders() else '当前 FFmpeg 不支持'}")
        QMessageBox.information(self, "FoldPress  ·  工具状态", "\n".join(lines))


def application():
    app = QApplication([sys.argv[0]])
    app.setApplicationName("FoldPress")
    app.setDesktopFileName("foldpress")
    app.setStyle("Fusion")
    palette = app.style().standardPalette()
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#0c775f"))
    palette.setColor(QPalette.ColorRole.Base, QColor("white"))
    app.setPalette(palette)
    app.setFont(QFont("Noto Sans CJK SC", 10))
    app.setStyleSheet(
        Path(__file__)
        .with_name("style.qss")
        .read_text()
        .replace("@ART@", str(Path(__file__).parent))
    )
    return app


def launch(paths):
    app = application()
    window = Window(paths)
    window.show()
    return app.exec()
