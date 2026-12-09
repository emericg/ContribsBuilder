# Contribs script

Two standalone build scripts for third party "contribs", usable alone or together:

- contribs_builder.py      (generic libraries)
- contribs_builder_qt.py   (Qt modules & plugins)

> [!NOTE]
> Run them from the directory that will hold the contribs (ex: an application 'contribs/' folder).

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


## TODO

- ffmpeg
- gstreamer


## License

The ContribsBuilder project is licensed under the [MIT license](LICENSE.md).

> Copyright (c) Emeric Grange <emeric.grange@gmail.com>
