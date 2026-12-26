# FoldPress

[简体中文](README.md) · [Desktop](#desktop) · [Command line](#command-line) · [Hardware acceleration](#hardware-acceleration) · [Install from source](#install-from-source) · [MIT license](LICENSE)

FoldPress compresses videos, images, GIFs, PDFs and EPUBs in batches on Linux. It works offline and keeps your originals.

## [Download FoldPress v1.1.0 AppImage](https://github.com/niT-Tin/FoldPress/releases/download/v1.1.0/FoldPress-1.1.0-x86_64.AppImage)

**Linux x86_64** (glibc, Wayland or X11) · 127.5 MiB · [SHA-256 checksum](https://github.com/niT-Tin/FoldPress/releases/download/v1.1.0/FoldPress-1.1.0-x86_64.AppImage.sha256) · [All releases](https://github.com/niT-Tin/FoldPress/releases)

The AppImage includes Python, Qt, FFmpeg and Ghostscript. In your file manager, open the downloaded file’s properties, allow execution and double-click the file to launch it. You can also run these commands in the download directory.

```bash
chmod +x FoldPress-1.1.0-x86_64.AppImage
./FoldPress-1.1.0-x86_64.AppImage
```

The app and CLI use Simplified Chinese. Make sure your system has a Chinese font installed.

Drag files or folders into the window, select **均衡** (Balanced) and click **开始压缩** (Start compression) or press `Ctrl+Enter`. FoldPress saves compressed copies next to the originals by default.

If FUSE is unavailable, run the `chmod` command above, then use this command to extract and launch the app.

```bash
./FoldPress-1.1.0-x86_64.AppImage --appimage-extract-and-run
```

<details>
<summary>Verify the download</summary>

Save the SHA-256 checksum file linked above next to the AppImage and run this command in the same directory.

```bash
sha256sum -c FoldPress-1.1.0-x86_64.AppImage.sha256
```

</details>

![FoldPress desktop with a file drop area, quality selector and GPU toggle](preview.png)

## Desktop

- Drag in files and folders, paste copied files with `Ctrl+V`, or select files with `Ctrl+O`. Use `Ctrl+Shift+O` for directories.
- Choose an output directory and quality in the bottom bar. Open settings with `Ctrl+,` for format, long edge, frame rate and target size.
- Start with `Ctrl+Enter`. In a batch, right-click selected items to pin the current settings. You can pause after the current file or cancel an active job.
- The app can restore unfinished jobs on launch. Processing resumes only when you start it.

Output goes next to the source unless you choose a destination. A file called `clip.mp4` produces `clip-compressed.mp4`, then `clip-compressed-1.mp4` on a name collision. Directory imports preserve the relative structure under a custom destination and skip hidden entries, symlinks and generated copies.

If a same-format encode without extra transformations saves no space, the original is kept alone. Format conversion, resizing and muting can produce larger outputs. Use `--keep-larger` to always save a copy.

## Command line

To use the AppImage, run the examples from the directory containing it and replace `foldpress` with `./FoldPress-1.1.0-x86_64.AppImage`.

Run `foldpress` without arguments to open the desktop app. Paths start compression immediately unless you include `--gui`.

```bash
foldpress --gui ./photos ./clip.mov
foldpress -q good -o ./out ./photos ./clip.mov ./book.epub
foldpress --gpu --video h265 --edge 1920 --fps 30 ./clip.mp4
foldpress --mute --target 8MiB ./clip.mp4
foldpress --video gif --edge 640 --fps 15 ./clip.mp4
foldpress --video mp3 ./clip.mp4
foldpress --image jpg --target 200KiB ./photo.png
foldpress --document balance --json ./manual.pdf ./book.epub
```

- Media quality presets from highest to smallest are `highest`, `high`, `good` (default), `medium` and `acceptable`. Document presets are `best`, `high`, `balance` (default) and `low`.
- `--target` takes bytes or binary units such as `KiB`, `MiB` and `GiB`. It applies per file. JPEG uses trial encodes. MP4 and WebM use an estimated bitrate budget. The result can exceed the requested size.
- `--json` emits one JSON object per item. The fields `before` and `after` are byte counts. A null `output` means no copy was saved. The `missed` flag indicates an unmet size target. Failed items include `error`. Other jobs continue and the process returns a nonzero exit code if an item failed.
- Run `foldpress --help` to see all options.

## Hardware acceleration

The desktop app prefers GPU encoding by default. The CLI defaults to the CPU. Pass `--gpu` or its alias `--hardware` for VA-API.

FoldPress tests accessible `/dev/dri/renderD*` devices with short trial encodes, trying devices that report more video memory first. H.264 uses `h264_vaapi` and H.265 uses `hevc_vaapi`. Resizing, frame-rate filtering or an unsupported hardware decoder can move decoding and filters to the CPU while the GPU still encodes. If hardware encoding fails, FoldPress retries in software. Job details identify the actual encoder.

Video size targets use software bitrate control. For ordinary quality presets, GPU encoding uses CQP and CPU encoding uses CRF. File size, speed and visual quality can vary by device and content.

## Format limits and privacy

- Video export uses the first non-cover video stream and the first audio stream. Subtitles and extra audio tracks are omitted. H.266 requires `libvvenc`.
- JPEG, PNG, WebP, AVIF, BMP and single-page TIFF are supported. Transparent images are flattened onto white for JPEG. Animated WebP, APNG and multipage TIFF are rejected. GIF output defaults to at most 20 fps.
- Rewriting PDFs can affect forms, transparency, annotations and digital signatures. Check the output before sharing. EPUB processing replaces images only when smaller and rejects encryption declarations.
- Preferences, the destination and pending paths are stored locally in Qt settings, typically `~/.config/FoldPress/FoldPress.conf`. Clear the queue to remove pending paths. Review diagnostic output for private paths and device names before sharing it.

## Install from source

Install Python 3.11 or newer with virtual environment support, plus FFmpeg with both `ffmpeg` and `ffprobe`. The Qt desktop app needs a working graphical session. Run these commands from the root of a clone or extracted source archive.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
foldpress --doctor
foldpress
```

Run `./install-user` from the project root if you want a launcher in your desktop menu and a command in `~/.local/bin`. The installer stops if either entry already exists. Use an ASCII directory path without spaces and keep the checkout and its virtual environment in place.

| Feature | Optional dependency | Fallback |
| --- | --- | --- |
| H.264 and H.265 hardware encoding | VA-API driver and compatible FFmpeg build | CPU encoding |
| PDF compression | Ghostscript (`gs`) | The task reports an error and the queue continues |
| PNG quantization | `pngquant` | Pillow palette |
| GIF encoding | `gifski` | FFmpeg palette filters |

Use `foldpress --doctor` to inspect available programs, software encoders and hardware encoding probes. A missing optional encoder only affects the features that depend on it.

## Development

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
```

Tests generate temporary fixtures and run Qt offscreen. See [core.py](foldpress/core.py) for file handling, [codecs.py](foldpress/codecs.py) for encoding and [vaapi.py](foldpress/vaapi.py) for device selection.

## License

FoldPress source code is available under the [MIT license](LICENSE). External tools and libraries retain their own licenses.
