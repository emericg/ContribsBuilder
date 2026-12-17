# Contribs script

Standalone build scripts for third party "contribs", usable alone or together:

> contribs_builder.py           (generic libraries builder)

> contribs_builder_qt.py        (Qt modules & plugins builder)

> contribs_builder_ffmpeg.py    (FFmpeg builder)

> contribs_builder_gstreamer.py (GStreamer installer)


> [!NOTE]
> Either run them directly from an application contribs/ directory.

> [!NOTE]
> Or use them from a GitHub action runner, and collect the produced binaries to easily deploy them anywhere later.


## Build targets

> https://doc.qt.io/qt-6.8/supported-platforms.html

- Linux (Ubuntu 22.04+)
- macOS 12+
- Windows 10+
- iOS 16+
- Android 9+ (API 28+)


## Build environments

- Linux / Ubuntu 22.04 / GCC 10
- macOS 26 / Xcode 26 / Apple Clang 17
- Windows server 2022 / MSVC 2022
- Windows 11 arm64 / MSVC 2026 (MSVC 2022 compiler forced)


## Content

### Generic builder (contribs_builder.py)

- mbedtls3 or mbedtls4 (one per run, same install prefix)
- libusb & libmtp & librtlsdr
- libexif, taglib, minivideo
- libavif, libheif, libjxl

| Software                              | Version                               |
|---------------------------------------|---------------------------------------|
| mbedTLS 3                             | 3.6.8                                 |
| mbedTLS 4                             | 4.3.0                                 |
| libusb                                | 1.0.30                                |
| libmtp                                | 1.1.23                                |
| rtl-sdr                               | 2.0.3                                 |
| libexif                               | git (master)                          |
| taglib                                | 2.3.2                                 |
| minivideo                             | git (master)                          |
| libavif                               | 1.4.2                                 |
| libheif                               | 1.23.7                                |
| libde265 (libheif)                    | 1.1.3                                 |
| libjxl                                | 0.13.0                                |
| brotli (libjxl)                       | 1.2.1                                 |
| highway (libjxl)                      | 1.2.0                                 |
| skcms (libjxl)                        | git (2025-09-16)                      |

### Qt builder (contribs_builder_qt.py)

- maplibre-plugin
- qtmqtt & qtconnectivity
- avif-plugin & heic-plugin & jpegxl-plugin

| Software                              | Version                               |
|---------------------------------------|---------------------------------------|
| Qt MQTT                               | Qt version (6.10.3 by default)        |
| Qt Connectivity                       | Qt version, with BLE scan patches     |
| MapLibre Native Qt bindings           | git (default branch)                  |
| qt-avif-image-plugin                  | git (master)                          |
| qt-heic-image-plugin                  | git (main)                            |
| qt-jpegxl-image-plugin                | git (main)                            |

### FFmpeg builder (contribs_builder_ffmpeg.py)

- ffmpeg8_lgpl, ffmpeg8_gpl, ffmpeg9_lgpl, ffmpeg9_gpl (one per run, same install prefix)

| Software                              | Version                               |
|---------------------------------------|---------------------------------------|
| FFmpeg 8                              | 8.1.4                                 |
| FFmpeg 9                              | 9.1                                   |
| dav1d                                 | 1.5.5                                 |
| SVT-AV1                               | 4.3.0                                 |
| Opus                                  | 1.6.1                                 |
| libvpx                                | 1.17.0                                |
| x264 (gpl bundles)                    | git (b35605ac)                        |
| x265 (gpl bundles)                    | 4.2                                   |
| nv-codec-headers (Windows x86_64)     | 12.1.14.1                             |
| AMF headers (Windows x86_64)          | 1.5.3                                 |
| zlib (Windows)                        | 1.4                                   |
| gas-preprocessor (tool)               | git (ac183630)                        |

| Features                  | Linux                     | Windows                   | macOS                     | iOS                       | Android                   |
|---------------------------|---------------------------|---------------------------|---------------------------|---------------------------|---------------------------|
| Libraries                 | shared                    | shared                    | shared                    | static                    | shared                    |
| Hardware acceleration     | VAAPI, libdrm             | D3D11VA, D3D12VA, DXVA2   | VideoToolbox              | VideoToolbox              | MediaCodec, JNI           |
| NVIDIA, AMD               | NVENC, NVDEC, CUDA        | NVENC, NVDEC, CUDA, AMF ¹ | —                         | —                         | —                         |
| System codecs             | —                         | MediaFoundation           | AudioToolbox              | AudioToolbox              | —                         |
| Capture, filters          | —                         | —                         | AVFoundation, CoreImage   | —                         | —                         |
| TLS (https)               | OpenSSL 3 (system)        | Schannel                  | SecureTransport           | SecureTransport           | OpenSSL 3 (KDAB binaries) |
| dav1d (AV1 decoder)       | static                    | static                    | static                    | libdav1d.a, deployed      | static                    |
| SVT-AV1 (AV1 encoder)     | static                    | static, x86_64 only       | static                    | static, deployed          | static, armv8 & x86_64    |
| Opus (audio encoder)      | static                    | static                    | static                    | static, deployed          | static                    |
| libvpx (VP8/VP9)          | static                    | static                    | static                    | static, deployed          | static                    |
| x264 (gpl bundles)        | static                    | static                    | static                    | static, deployed          | static                    |
| x265 (gpl bundles)        | static, 8+10-bit          | static, 8+10-bit          | static, 8+10-bit          | 8+10-bit, deployed        | static, 8+10-bit (64-bit) |
| zlib                      | system                    | static (built)            | system                    | system                    | NDK                       |
| bzip2                     | system                    | —                         | system                    | system                    | —                         |
| lzma                      | system                    | —                         | —                         | —                         | —                         |
| iconv                     | system                    | —                         | system                    | system                    | —                         |
| Assembly                  | yes                       | yes (armasm64 on arm64)   | yes                       | yes                       | yes, not on x86           |
| gpl bundles license       | GPL v3                    | GPL v2+                   | GPL v2+                   | GPL v2+                   | GPL v3                    |

### contribs_builder_gstreamer.py

| Software                              | Version                               |
|---------------------------------------|---------------------------------------|
| GStreamer                             | 1.28.9                                |


## Usage

> ./contribs_builder.py --targets linux,android_armv8 --softwares mbedtls3 --deploy

> ./contribs_builder_qt.py --targets linux --softwares qtmqtt --qt-version 6.10.3 --qt-directory ~/Qt --install

> ./contribs_builder_ffmpeg.py --targets linux,android_armv8 --softwares ffmpeg9_lgpl --deploy

```bash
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
```

### LAYOUT

| Folders                           | Content                                   |
|-----------------------------------|-------------------------------------------|
| src/                              | downloads                                 |
| build/(os)_(arch)/                | build trees                               |
| env/(os)_(arch)/usr/              | generic & FFmpeg install prefix           |
| env/qt/(qt version)/(qt kit)/     | Qt install prefix (same shape as a Qt installation) |
| deploy/*.tar.xz                   | archives (--deploy)                       |

Archive paths start at the folder they're meant to be extracted into:
- generic:  tar -xJf mbedtls3_linux_x86_64.tar.xz -C myapp/contribs/env/
- FFmpeg:   tar -xJf ffmpeg9_lgpl_linux_x86_64.tar.xz -C myapp/contribs/env/
- Qt:       tar -xJf qtmqtt_linux_x86_64_qt6.10.3.tar.xz -C ~/Qt/


## License

The ContribsBuilder project is licensed under the [MIT license](LICENSE.md).

> Copyright (c) Emeric Grange <emeric.grange@gmail.com>
