# FoldPress

[English](README.en.md) · [桌面使用](#桌面使用) · [命令行](#命令行) · [GPU 加速](#gpu-加速) · [从源码安装](#从源码安装) · [MIT 许可证](LICENSE)

FoldPress 在 Linux 上批量压缩视频、图片、GIF、PDF 和 EPUB。所有文件都在本机处理，保留原件，无需联网或上传。

## [下载 FoldPress v1.1.0 AppImage](https://github.com/niT-Tin/FoldPress/releases/download/v1.1.0/FoldPress-1.1.0-x86_64.AppImage)

**Linux x86_64**（glibc，Wayland 或 X11） · 127.5 MiB · [SHA-256 校验文件](https://github.com/niT-Tin/FoldPress/releases/download/v1.1.0/FoldPress-1.1.0-x86_64.AppImage.sha256) · [所有版本](https://github.com/niT-Tin/FoldPress/releases)

AppImage 已包含 Python、Qt、FFmpeg 和 Ghostscript。下载后，在文件属性中勾选「允许作为程序执行」，然后双击启动。也可以在文件所在目录打开终端，运行以下命令。

```bash
chmod +x FoldPress-1.1.0-x86_64.AppImage
./FoldPress-1.1.0-x86_64.AppImage
```

将文件或文件夹拖进窗口，画质选「均衡」，点击「开始压缩」或按 `Ctrl+Enter`。压缩后的副本默认保存在原文件旁。

如果系统不支持 FUSE，设置好执行权限后，可用以下命令临时解包运行。

```bash
./FoldPress-1.1.0-x86_64.AppImage --appimage-extract-and-run
```

<details>
<summary>如何校验下载的文件？</summary>

将上方的 SHA-256 校验文件和 AppImage 放在同一目录，在该目录运行以下命令。

```bash
sha256sum -c FoldPress-1.1.0-x86_64.AppImage.sha256
```

</details>

![FoldPress 桌面窗口，可拖入文件、选择画质并切换 GPU 加速](preview.png)

## 桌面使用

1. 拖入文件或文件夹，也可以用 `Ctrl+O` 选择文件、`Ctrl+Shift+O` 选择目录，或从文件管理器复制后按 `Ctrl+V`。
2. 在底部选择保存目录和画质。首次使用建议保留「均衡」。右上角的设置可调整格式、长边、帧率和目标大小。
3. 点击「开始压缩」或按 `Ctrl+Enter`。单文件会显示预览和结果，批量模式可以在当前文件完成后暂停。
4. 单文件点「更多」，批量时右键选中项，即可查看任务详情、复制输出文件或固定当前设置。双击列表项可打开所在目录。

输出默认放在原文件旁。处理 `clip.mp4` 会生成 `clip-compressed.mp4`，重名时依次追加 `-1`、`-2`。扫描目录时跳过隐藏项、符号链接和已生成的副本。指定输出目录后会保留导入文件夹的相对层级。

同格式、同编码且没有额外变换时，如果文件没有变小，默认只保留原件。转格式、缩放或静音等操作可能保留更大的结果。需要始终输出副本时可启用 `--keep-larger`。

## 命令行

使用 AppImage 时，请在文件所在目录运行命令，并将下例中的 `foldpress` 换成 `./FoldPress-1.1.0-x86_64.AppImage`。

不带参数启动桌面版。传入路径会直接压缩，添加 `--gui` 可先在窗口中查看待处理队列。

```bash
# 把文件夹和视频加入窗口
foldpress --gui ./photos ./clip.mov

# 递归压缩，将结果写入单独的目录
foldpress -q good -o ./out ./photos ./clip.mov ./book.epub

# 优先用 GPU 编码 H.265，长边最多 1920 像素，帧率最高 30 fps
foldpress --gpu --video h265 --edge 1920 --fps 30 ./clip.mp4

# 移除音轨，尝试把视频控制在 8 MiB 以内
foldpress --mute --target 8MiB ./clip.mp4

# 导出 GIF 或提取 MP3
foldpress --video gif --edge 640 --fps 15 ./clip.mp4
foldpress --video mp3 ./clip.mp4

# 把图片转为 JPEG 并尝试满足体积上限
foldpress --image jpg --target 200KiB ./photo.png

# 批量处理文档，每个文件输出一行 JSON
foldpress --document balance --json ./manual.pdf ./book.epub
```

- **画质** `-q` 从高到低为 `highest`、`high`、`good`（默认）、`medium`、`acceptable`。文档使用独立的 `--document` 档位，包括 `best`、`high`、`balance`（默认）和 `low`。
- **目标大小** `--target` 接受字节数或 `KiB`、`MiB`、`GiB`，对每个文件单独生效。JPEG 会尝试多个质量值，MP4 和 WebM 根据时长和音轨估算码率。实际结果可能超过目标。
- **脚本集成** `--json` 输出 JSON Lines。`before` 和 `after` 以字节计，`output` 为 `null` 表示未另存副本，`missed` 表示未达到目标大小。失败项包含 `error`。部分失败时其余任务继续，命令最终返回非零退出码。
- 完整参数见 `foldpress --help`。

## GPU 加速

桌面版默认优先使用 GPU，点击底部的「GPU 加速」可切回 CPU。命令行默认使用 CPU，通过 `--gpu` 启用硬件编码，兼容别名为 `--hardware`。

FoldPress 会对可访问的 `/dev/dri/renderD*` 设备逐一试编码，优先尝试报告显存较大的设备。H.264 使用 `h264_vaapi`，H.265 使用 `hevc_vaapi`。需要缩放、限帧或硬件解码失败时，程序先用 CPU 解码和处理，再交给显卡编码。硬件编码失败时自动重试软件编码。任务详情会标明实际使用的编码器。

指定视频目标大小时使用 CPU 码率控制。普通画质模式下，GPU 使用 CQP，CPU 使用 CRF。同一档位的速度、体积和画质会随素材与设备变化。

| 视频参数 | 最高 | 高 | 均衡 | 中 | 小体积 |
| --- | ---: | ---: | ---: | ---: | ---: |
| H.264 / H.265 · CPU CRF | 10 | 17 | 23 | 27 | 30 |
| H.264 / H.265 · GPU QP | 10 | 15 | 20 | 24 | 28 |

## 格式与限制

| 类型 | 支持范围与注意事项 |
| --- | --- |
| 视频 | 默认 MP4 / H.264。可选 H.265、H.266（需要 `libvvenc`）、WebM / VP9、GIF 和 MP3。仅处理首条非封面视频轨和首条音轨，不保留字幕和其他音轨。 |
| 静态图片 | JPEG、PNG、WebP、AVIF、BMP 和单页 TIFF。默认优先保留格式，BMP 和 TIFF 转为 JPEG。透明图片转 JPEG 时使用白色背景。多帧 WebP、APNG 和多页 TIFF 不会被压成单帧。 |
| GIF | 支持动图压缩及视频转 GIF。默认帧率上限为 20 fps，重采样可能改变逐帧延时。 |
| PDF | 通过 Ghostscript 重写文档。透明效果、表单、批注和数字签名可能发生变化，请核对结果。 |
| EPUB | 只替换体积变小的插图。带加密声明的书籍不处理。每本最多 5 万条目，单项解压上限为 128 MiB，总解压上限为 2 GiB。 |

## 本地数据

桌面版使用 Qt 设置保存偏好、输出目录和未完成任务的文件路径，通常位于 `~/.config/FoldPress/FoldPress.conf`。恢复队列后需手动开始。清空队列会移除保存的待处理列表。

`--metadata` 尝试保留修改时间和视频容器元数据。图片 EXIF 不保证保留。分享诊断信息前，请检查文件名、目录、工具路径和设备名称。

## 从源码安装

需要 Linux、Python 3.11 或更高版本，以及提供 `ffmpeg` 和 `ffprobe` 的 FFmpeg。桌面界面使用 Qt 6，界面和命令行提示为简体中文。

在克隆或解压后的项目根目录运行以下命令。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
foldpress --doctor
foldpress
```

如果系统没有 `venv` 模块，请先安装发行版提供的 Python 虚拟环境包。要从文件管理器或应用菜单启动，可在项目根目录执行 `./install-user`。脚本只为当前用户创建启动链接和桌面菜单项，发现已有入口会停止。安装目录需使用无空格的英文路径，安装后请保留项目目录和 `.venv`。

### 按需安装的工具

| 功能 | 所需工具 | 缺少时的行为 |
| --- | --- | --- |
| H.264 / H.265 硬件编码 | 支持 VA-API 的 FFmpeg、显卡及驱动 | 尝试软件编码 |
| PDF 压缩 | Ghostscript 的 `gs` | 此项报错，其余文件继续处理 |
| PNG 调色板压缩 | `pngquant` | 使用 Pillow 调色板 |
| GIF 编码 | `gifski` | 使用 FFmpeg 调色板 |

外部工具通过系统路径查找。运行 `foldpress --doctor` 可查看工具路径、可用编码器及显卡试编码结果。某个可选编码器缺失时，其他格式仍然可用。

## 开发与测试

在已安装依赖的虚拟环境中运行以下命令。测试会在临时目录创建素材，Qt 界面测试使用离屏模式。

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

[桌面窗口](foldpress/gui.py) 和 [命令行](foldpress/__main__.py) 共用 [任务与输出管理](foldpress/core.py)、[格式处理](foldpress/codecs.py) 和 [VA-API 探测](foldpress/vaapi.py)。欢迎提交问题和改进，复现问题时请尽量使用可公开的最小样例。

## 许可证

FoldPress 源码使用 [MIT 许可证](LICENSE)。外部编码器和依赖库遵循各自的许可证。
