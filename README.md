# Contribs script

Standalone build scripts for third party "contribs", usable alone or together:

> contribs_builder.py           (generic libraries builder)

> contribs_builder_qt.py        (Qt modules & plugins builder)

> contribs_builder_ffmpeg.py    (FFmpeg builder)

> contribs_builder_gstreamer.py (GStreamer installer)


> [!NOTE]
> Run them directly from an application contribs/ directory.

> [!NOTE]
> Or use them from a GitHub action, and collect the produced binaries to easily install them elsewere later.


## Targets

> https://doc.qt.io/qt-6.8/supported-platforms.html

- Linux (Ubuntu 22.04+)
- macOS 12+
- Windows 10+
- iOS 16+
- Android 9+ (API 28+)


## Builders

- Linux / Ubuntu 22.04 / GCC 10
- macOS 16 / Xcode 26 / llvm
- Windows server 2022 / MSVC 2022
- Windows 11 arm64 / MSVC 2026 (toolset 14.44 forced, to use MSVC 2022)


## Content

### contribs_builder_qt.py

- maplibre-plugin
- qtmqtt & qtconnectivity
- avif-plugin & heic-plugin & jpegxl-plugin

### contribs_builder.py

- mbedtls
- libusb & libmtp & librtlsdr
- libexif, taglib, minivideo
- libavif, libheif, libjxl

### contribs_builder_ffmpeg.py

- ffmpeg_lgpl or ffmpeg_gpl (one per run, same install prefix)


## Usage

> ./contribs_builder.py --targets linux,android_armv8 --softwares mbedtls --deploy

> ./contribs_builder_qt.py --targets linux --softwares qtmqtt --qt-version 6.10.3 --qt-directory ~/Qt --install

> ./contribs_builder_ffmpeg.py --targets linux,android_armv8 --softwares ffmpeg_lgpl --deploy

--targets       comma separated (default: auto-selected from the host)
--softwares     comma separated
-c, --clean     remove src/, build/ and env/, then exit
-r, --rebuild   rebuild even if already built
-i, --install   (Qt only) copy the built modules & plugins into the Qt kit
-d, --deploy    archive each target install prefix into deploy/
-j, --jobs      parallel build jobs (default: all cores)
--qt-version    Qt target version (ex: 6.8.3)
--qt-directory  or QT_DIRECTORY / QT_ROOT_DIR
--android-sdk   or ANDROID_SDK_ROOT
--android-ndk   or ANDROID_NDK_ROOT
--debug-symbols keep debug symbols (default: shared libraries installed stripped), archives named '-dbg'
--build-suffix  (FFmpeg only) library name suffix (ex: _ffmpeg8 gives libavcodec_ffmpeg8)

### LAYOUT

src/                              downloads
build/<os>_<arch>/                build trees
env/<os>_<arch>/usr/              generic & FFmpeg install prefix
env/qt/<qt version>/<qt kit>/     Qt install prefix (same shape as a Qt installation)
deploy/*.tar.xz                   archives (--deploy)

Archive paths start at the folder they're meant to be extracted into:
- generic:  tar -xJf mbedtls_linux_x86_64.tar.xz -C myapp/contribs/env/
- FFmpeg:   tar -xJf ffmpeg_lgpl_linux_x86_64.tar.xz -C myapp/contribs/env/
- Qt:       tar -xJf qtmqtt_linux_x86_64_qt6.10.3.tar.xz -C ~/Qt/
Archives of other targets or bundles merge into the same tree.


## License

The ContribsBuilder project is licensed under the [MIT license](LICENSE.md).

> Copyright (c) Emeric Grange <emeric.grange@gmail.com>
