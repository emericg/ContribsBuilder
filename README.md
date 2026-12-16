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

- mbedtls3 or mbedtls4 (one per run, same install prefix)
- libusb & libmtp & librtlsdr
- libexif, taglib, minivideo
- libavif, libheif, libjxl

### contribs_builder_ffmpeg.py

- ffmpeg8_lgpl, ffmpeg8_gpl, ffmpeg9_lgpl or ffmpeg9_gpl (one per run, same install prefix)


## Usage

> ./contribs_builder.py --targets linux,android_armv8 --softwares mbedtls3 --deploy

> ./contribs_builder_qt.py --targets linux --softwares qtmqtt --qt-version 6.10.3 --qt-directory ~/Qt --install

> ./contribs_builder_ffmpeg.py --targets linux,android_armv8 --softwares ffmpeg9_lgpl --deploy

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
- generic:  tar -xJf mbedtls3_linux_x86_64.tar.xz -C myapp/contribs/env/
- FFmpeg:   tar -xJf ffmpeg9_lgpl_linux_x86_64.tar.xz -C myapp/contribs/env/
- Qt:       tar -xJf qtmqtt_linux_x86_64_qt6.10.3.tar.xz -C ~/Qt/

### FFmpeg features

| Feature               | Linux              | Windows                 | macOS                   | iOS                  | Android                    |
|-----------------------|--------------------|-------------------------|-------------------------|----------------------|----------------------------|
| Libraries             | shared             | shared                  | shared                  | static               | shared                     |
| Hardware acceleration | VAAPI, libdrm      | D3D11VA, D3D12VA, DXVA2 | VideoToolbox            | VideoToolbox         | MediaCodec, JNI            |
| NVIDIA, AMD           | NVENC, NVDEC, CUDA | NVENC, NVDEC, CUDA, AMF | —                       | —                    | —                          |
| System codecs         | —                  | MediaFoundation         | AudioToolbox            | AudioToolbox         | —                          |
| Capture, filters      | —                  | —                       | AVFoundation, CoreImage | —                    | —                          |
| TLS (https)           | OpenSSL 3 (system) | Schannel                | SecureTransport         | SecureTransport      | OpenSSL 3 (KDAB, deployed) |
| dav1d (AV1 decoder)   | static             | static                  | static                  | libdav1d.a, deployed | static                     |
| SVT-AV1 (AV1 encoder) | static             | static, x86_64 only     | static                  | static, deployed     | static, armv8 & x86_64     |
| Opus (audio encoder)  | static             | static                  | static                  | static, deployed     | static                     |
| libvpx (VP8/VP9)      | static             | static                  | static                  | static, deployed     | static                     |
| x264 (gpl bundles)    | static             | static                  | static                  | static, deployed     | static                     |
| x265 (gpl bundles)    | static, 8+10-bit   | static, 8+10-bit        | static, 8+10-bit        | 8+10-bit, deployed   | static, 8+10-bit (64-bit)  |
| zlib                  | system             | static (built)          | system                  | system               | NDK                        |
| bzip2                 | system             | —                       | system                  | system               | —                          |
| lzma                  | system             | —                       | —                       | —                    | —                          |
| iconv                 | system             | —                       | system                  | system               | —                          |
| Assembly              | yes                | yes (armasm64 on arm64) | yes                     | yes                  | yes, not on x86            |
| gpl bundles license   | GPL v3             | GPL v2+                 | GPL v2+                 | GPL v2+              | GPL v3                     |


## License

The ContribsBuilder project is licensed under the [MIT license](LICENSE.md).

> Copyright (c) Emeric Grange <emeric.grange@gmail.com>
