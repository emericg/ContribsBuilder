#!/usr/bin/env python3

import os
import sys
import platform

if sys.version_info < (3, 9):
    print("This script NEEDS Python 3.9 or later. Run it with 'python3 %s'" % os.path.basename(sys.argv[0]))
    sys.exit(1)

if os.path.basename(os.getcwd()) != "contribs":
    print("This script SHOULD be run from the contribs/ directory")
    #sys.exit()

if platform.system() != "Windows":
    if os.getuid() == 0:
        print("This script SHOULD NOT be run as root")
        sys.exit()

import re
import glob
import shutil
import zipfile
import tarfile
import argparse
import subprocess
import multiprocessing
import urllib.request

## WELCOME #####################################################################

print("")
print("> FFmpeg contribs builder script")
print("> Make sure you consult ./contribs_builder_ffmpeg.py --help")
print("")

targets = ['linux', 'linux_x86_64', 'linux_arm64',
           'macos', 'macos_x86_64', 'macos_arm64',
           'msvc2022', 'msvc2022_arm64', 'msvc2026', 'msvc2026_arm64',
           'android_armv8', 'android_armv7', 'android_x86_64', 'android_x86',
           'ios', 'ios_simulator']

softwares = ['ffmpeg8_lgpl', 'ffmpeg8_gpl', 'ffmpeg9_lgpl', 'ffmpeg9_gpl']

print("> targets available:")
print(str(targets))
print("")
print("> softwares available:")
print(str(softwares))

## DEPENDENCIES ################################################################
# These software dependencies are needed for this script to run!

## linux:
# python3 make pkg-config nasm cmake meson ninja
# sudo apt-get install gcc g++ make pkgconf nasm cmake meson ninja-build
# sudo apt-get install zlib1g-dev libbz2-dev liblzma-dev libva-dev libdrm-dev libssl-dev

## macOS:
# brew install python pkg-config nasm cmake meson ninja
# xcode (15+)

## Windows:
# python3 (https://www.python.org/downloads/)
# cmake (https://cmake.org/download/)
# ninja (https://ninja-build.org/, also installed by Visual Studio's C++ CMake tools)
# MSVC (2022+): run the script from its developer environment for the target architecture (Developer Command Prompt, or vcvarsall.bat x64|arm64)
# MSYS2 (https://www.msys2.org/), with make, diffutils, pkg-config, perl and yasm (pacman -S make diffutils pkgconf perl yasm)
# msbuild (part of Visual Studio, in the developer environment PATH), for libvpx
# meson & ninja (pip install meson ninja)
# gas-preprocessor.pl, for arm64 builds (downloaded by the script, runs with the MSYS2 perl)
# nasm (https://www.nasm.us/, for the x86 assembly of FFmpeg, dav1d, SVT-AV1, x264 and x265, yasm for libvpx)

## HOST ########################################################################

# Supported platforms / architectures:

# Natives:
# - Linux
# - macOS
# - Windows
# Cross compilation (from Linux):
# - Windows (mingw32-w64)
# Cross compilation (from Linux or macOS):
# - Android (armv7, armv8, x86, x86_64)
# Cross compilation (from macOS):
# - iOS (device, simulator)

OS_NAME = os.name
OS_HOST = platform.system()
OS_HOST_VERSION = platform.release()
ARCH_HOST = platform.machine()
CPU_COUNT = multiprocessing.cpu_count()

print("")
print(f"HOST SYSTEM : {OS_HOST} ({OS_HOST_VERSION}) [{OS_NAME}]")
print(f"HOST ARCH   : {ARCH_HOST}")
print(f"HOST CPUs   : {CPU_COUNT} cores")
print("")

## UTILS #######################################################################

def copytree(src, dst, symlinks=False, ignore=None):
    """
    @brief Recursively copy a directory tree, merging it into an existing destination.
    @param src: path of the source directory.
    @param dst: path of the destination directory, created if it doesn't exist.
    @param symlinks: unused, kept for compatibility with shutil.copytree().
    @param ignore: unused, kept for compatibility with shutil.copytree().
    @note A file is only copied if it's missing from dst, or if the source is more than 1 second newer.
    """
    if not os.path.exists(dst):
        os.makedirs(dst)
    for item in os.listdir(src):
        s = os.path.join(src, item)
        d = os.path.join(dst, item)
        if os.path.isdir(s):
            copytree(s, d, symlinks, ignore)
        else:
            if not os.path.exists(d) or os.stat(s).st_mtime - os.stat(d).st_mtime > 1:
                shutil.copy2(s, d)

def copytree_wildcard(src, dst, symlinks=False, ignore=None):
    """
    @brief Copy the files matching a wildcard pattern into a directory.
    @param src: glob pattern of the files to copy (not recursive, matches must be files).
    @param dst: path of the destination directory, created if it doesn't exist.
    @param symlinks: unused, kept for compatibility with shutil.copytree().
    @param ignore: unused, kept for compatibility with shutil.copytree().
    """
    if not os.path.exists(dst):
        os.makedirs(dst)
    for item in glob.glob(src):
        shutil.copy2(item, dst)

def autotools_env(os_target, arch_target, android_ndk, android_api):
    """
    @brief Get the environment and configure arguments to build an autotools project for a target.
    @param os_target: the target OS, as used in TARGETS.
    @param arch_target: the target architecture, as used in TARGETS.
    @param android_ndk: path to the Android NDK root directory, used by android targets.
    @param android_api: minimum Android API level, used by android targets.
    @return a (env, configure_args) tuple, or (None, None) if the target has no autotools support.
    """
    env = os.environ.copy()

    if os_target == "linux":
        return env, []

    if os_target == "macOS":
        archs = {"unified": ["x86_64", "arm64"], "x86_64": ["x86_64"], "arm64": ["arm64"]}[arch_target]
        arch_flags = " ".join("-arch " + arch for arch in archs)
        for var in ["CFLAGS", "CXXFLAGS", "LDFLAGS"]:
            env[var] = (env.get(var, "") + " " + arch_flags).strip()
        # autoconf only defaults to '-g -O2' when CFLAGS is unset
        for var in ["CFLAGS", "CXXFLAGS"]:
            env[var] += " -O2" + (" -g" if DEBUG_SYMBOLS else "")
        return env, ["--disable-dependency-tracking"]

    if os_target == "android":
        host_tag = "darwin-x86_64" if platform.system() == "Darwin" else "linux-x86_64"
        ndk_bin = android_ndk + "/toolchains/llvm/prebuilt/" + host_tag + "/bin/"
        host, clang = {"armv8": ("aarch64-linux-android", "aarch64-linux-android"),
                       "armv7": ("arm-linux-androideabi", "armv7a-linux-androideabi"),
                       "x86_64": ("x86_64-linux-android", "x86_64-linux-android"),
                       "x86": ("i686-linux-android", "i686-linux-android")}[arch_target]
        env["CC"] = ndk_bin + clang + android_api + "-clang"
        env["CXX"] = ndk_bin + clang + android_api + "-clang++"
        env["AR"] = ndk_bin + "llvm-ar"
        env["RANLIB"] = ndk_bin + "llvm-ranlib"
        env["STRIP"] = ndk_bin + "llvm-strip"
        return env, ["--host=" + host]

    return None, None

def deploy_archive(root_dir, prefix_subdir, archive_path):
    """
    @brief Archive a target install prefix into a compressed tarball, ready to be distributed.
    @param root_dir: path of the directory the archive is meant to be extracted into (ex: env/).
    @param prefix_subdir: path of the install prefix to archive, relative to root_dir (ex: linux_x86_64/usr).
    @param archive_path: path of the archive to create, without its extension.
    @return the path of the created archive, or None if the install prefix is empty (nothing was built for that target).
    @note Archived paths start with prefix_subdir, so extracting the archive into another root_dir puts the install prefix where it belongs, and archives of other targets or bundles merge into the same tree.
    @note Symbolic links are stored as links, not followed.
    @note Builds with debug symbols (--debug-symbols) get a '-dbg' suffix, so both kinds of archives never mix.
    """
    env_prefix_dir = os.path.join(root_dir, prefix_subdir)
    if not os.path.isdir(env_prefix_dir) or not os.listdir(env_prefix_dir):
        print("> Nothing to deploy from " + env_prefix_dir)
        return None
    archive_file = archive_path + ("-dbg" if DEBUG_SYMBOLS else "") + ".tar.xz"
    print("> Deploying " + env_prefix_dir + " > to archive > " + archive_file)
    with tarfile.open(archive_file, "w:xz") as tar:
        tar.add(env_prefix_dir, arcname=prefix_subdir)
    return archive_file

def deploy_debug_symbols(os_target, prefix_dir, build_dir):
    """
    @brief Put the debug symbols that live outside of the libraries next to them, in the install prefix (--debug-symbols only).
    @param os_target: the target OS, as used in TARGETS.
    @param prefix_dir: path of the install prefix, searched recursively.
    @param build_dir: path of the target build directory, searched recursively for the Windows PDB files.
    @note macOS: the DWARF stays in the build tree object files, dsymutil gathers it into a .dSYM bundle next to each library (next to its framework, for a framework).
    @note Windows: the linker writes a PDB next to each DLL in the build tree, it's copied next to the installed DLL.
    @note Linux and Android libraries hold their debug symbols, iOS libraries are static: nothing to do.
    """
    if not DEBUG_SYMBOLS or os_target not in ["macOS", "windows"] or not os.path.isdir(prefix_dir):
        return

    if os_target == "macOS":
        for root, dirs, files in os.walk(prefix_dir):
            dirs[:] = [d for d in dirs if not d.endswith(".dSYM")]
            for name in files:
                path = os.path.join(root, name)
                if os.path.islink(path) or name.endswith(".a"):
                    continue
                with open(path, "rb") as f:
                    header = f.read(16)
                # Mach-O 64-bit dylib (6) or bundle (8), or universal binary
                if len(header) < 16:
                    continue
                if header[0:4] == b"\xcf\xfa\xed\xfe":
                    if int.from_bytes(header[12:16], "little") not in [6, 8]:
                        continue
                elif header[0:4] != b"\xca\xfe\xba\xbe":
                    continue
                bundle = path[:path.index(".framework/") + len(".framework")] if ".framework/" in path else path
                dsym = bundle + ".dSYM"
                if os.path.isdir(dsym):
                    shutil.rmtree(dsym)
                result = subprocess.run(["dsymutil", path, "-o", dsym], capture_output=True, text=True)
                if result.returncode != 0 or "no debug symbols" in result.stdout + result.stderr:
                    shutil.rmtree(dsym, ignore_errors=True)
                    continue
                print("> Debug symbols > " + dsym)

    if os_target == "windows":
        pdb_files = {}
        for root, dirs, files in os.walk(build_dir):
            dirs[:] = [d for d in dirs if d != "CMakeFiles"]
            for name in files:
                if name.lower().endswith(".pdb"):
                    pdb_files.setdefault(name[:-4].lower(), os.path.join(root, name))
        for root, dirs, files in os.walk(prefix_dir):
            for name in files:
                if name.lower().endswith(".dll") and name[:-4].lower() in pdb_files:
                    shutil.copy2(pdb_files[name[:-4].lower()], os.path.join(root, name[:-4] + ".pdb"))
                    print("> Debug symbols > " + os.path.join(root, name[:-4] + ".pdb"))

def msvc_check_environment(arch):
    """
    @brief Check that the script runs from an MSVC developer environment targeting an architecture.
    @param arch: the target architecture, as used in TARGETS.
    @note Windows builds use Ninja, and the compiler of that environment (Developer Command Prompt, vcvarsall.bat <arch>, msvc-dev-cmd on CI). Also sets the MSVC toolset the libraries are built with (ex: vcvarsall.bat arm64 -vcvars_ver=14.44).
    """
    msvc_arch = {"x86_64": "x64", "x86": "x86", "arm64": "arm64", "armv8": "arm64", "armv7": "arm"}[arch]
    env_arch = os.getenv("VSCMD_ARG_TGT_ARCH", "")
    if env_arch.lower() != msvc_arch:
        print("ERROR: Windows builds must run from an MSVC developer environment targeting " + msvc_arch + " (current: " + (env_arch or "none") + "), ex: vcvarsall.bat " + msvc_arch)
        sys.exit(1)

## SETTINGS ####################################################################

contribs_dir = os.getcwd()
src_dir = contribs_dir + "/src/"
deploy_dir = contribs_dir + "/deploy/"

clean = False
rebuild = False
deploy = False
install = False
targets_selected = []
softwares_selected = []

QT_VERSION = "6.10.3"
QT_DIRECTORY = ""

if os.getenv('QT_DIRECTORY', ''):
    # try autodetection
    QT_DIRECTORY = os.getenv('QT_DIRECTORY', '')
elif os.getenv('QT_ROOT_DIR', ''):
    # HACK # from GitHub jurplel/install-qt-action
    QT_DIRECTORY = os.getenv('QT_ROOT_DIR', '') + "/../../"

# try autodetection
ANDROID_SDK_ROOT = os.getenv('ANDROID_SDK_ROOT', '')
ANDROID_NDK_ROOT = os.getenv('ANDROID_NDK_ROOT', '')
ANDROID_API_LEVEL = "28"

MACOS_DEPLOYMENT_TARGET = "12.0"
IOS_DEPLOYMENT_TARGET = "16.0"

MSYS2_ROOT = os.getenv('MSYS2_ROOT') or 'C:/msys64'

JOBS = CPU_COUNT

DEBUG_SYMBOLS = False

FFMPEG_BUILD_SUFFIX = ""

## ARGUMENTS ###################################################################

parser = argparse.ArgumentParser(prog='contribs_builder_ffmpeg.py', description='', formatter_class=argparse.RawTextHelpFormatter)

parser.add_argument('-c', '--clean', help="clean everything and exit (downloaded files and all temporary directories)", action='store_true')
parser.add_argument('-r', '--rebuild', help="rebuild the contribs even if already built", action='store_true')
parser.add_argument('-i', '--install', help="install the built librairies into the system", action='store_true')
parser.add_argument('-d', '--deploy', help="archive each target install prefix (from env/) into the deploy/ directory", action='store_true')
parser.add_argument('-j', '--jobs', type=int, help="number of parallel build jobs (default: all CPU cores)")
parser.add_argument('--targets', help="specify target(s) platforms")
parser.add_argument('--softwares', help="specify software(s) to build")
parser.add_argument('--qt-version', dest='qtversion', help="specify a Qt version to use")
parser.add_argument('--qt-directory', dest='qtdirectory', help="specify a custom path to the Qt install root dir (if QT_DIRECTORY or QT_ROOT_DIR environment variables aren't set)")
parser.add_argument('--android-sdk', dest='androidsdk', help="specify a custom path to the android-sdk (if ANDROID_SDK_ROOT environment variable isn't set)")
parser.add_argument('--android-ndk', dest='androidndk', help="specify a custom path to the android-ndk (if ANDROID_NDK_ROOT environment variable isn't set)")
parser.add_argument('--debug-symbols', dest='debugsymbols', help="build with debug symbols, and install the libraries unstripped (default: stripped)", action='store_true')
parser.add_argument('--build-suffix', dest='buildsuffix', help="suffix of the FFmpeg library names (ex: '_ffmpeg8' gives libavcodec_ffmpeg8), to live next to another FFmpeg")

if len(sys.argv) > 1:
    result = parser.parse_args()
    if result.clean:
        clean = result.clean
    if result.rebuild:
        rebuild = result.rebuild
    if result.install:
        install = result.install
    if result.deploy:
        deploy = result.deploy
    if result.jobs:
        JOBS = result.jobs
    if result.targets:
        targets_selected = result.targets.split(',')
    if result.softwares:
        softwares_selected = result.softwares.split(',')
    if result.qtversion:
        QT_VERSION = result.qtversion
    if result.qtdirectory:
        QT_DIRECTORY = result.qtdirectory
    if result.androidsdk:
        ANDROID_SDK_ROOT = result.androidsdk
    if result.androidndk:
        ANDROID_NDK_ROOT = result.androidndk
    if result.debugsymbols:
        DEBUG_SYMBOLS = True
    if result.buildsuffix:
        FFMPEG_BUILD_SUFFIX = result.buildsuffix

# Empty software selection
if len(softwares_selected) == 0:
    softwares_selected = softwares

# Release builds, with debug symbols (libraries installed as built) or without (shared libraries installed stripped)
BUILD_TYPE = "RelWithDebInfo" if DEBUG_SYMBOLS else "Release"
INSTALL_STRIP = [] if DEBUG_SYMBOLS else ["--strip"]

## CLEAN #######################################################################

if rebuild:
    if os.path.exists(contribs_dir + "/build/"):
        shutil.rmtree(contribs_dir + "/build/")

if clean:
    if os.path.exists(contribs_dir + "/src/"):
        shutil.rmtree(contribs_dir + "/src/")
    if os.path.exists(contribs_dir + "/build/"):
        shutil.rmtree(contribs_dir + "/build/")
    if os.path.exists(contribs_dir + "/env/"):
        shutil.rmtree(contribs_dir + "/env/")
    print(">> Contribs cleaned!")
    sys.exit()

if not os.path.exists(src_dir):
    os.makedirs(src_dir)
if not os.path.exists(deploy_dir):
    os.makedirs(deploy_dir)

## TARGETS #####################################################################

TARGETS = [] # 1: OS_TARGET # 2: ARCH_TARGET # 3: QT_TARGET

# > using script arguments
if len(targets_selected):
    print("TARGETS from script arguments")

    if "linux" in targets_selected: TARGETS.append(["linux", "x86_64", "gcc_64"])
    if "linux_x86_64" in targets_selected: TARGETS.append(["linux", "x86_64", "gcc_64"])
    if "linux_arm64" in targets_selected: TARGETS.append(["linux", "arm64", "gcc_arm64"])

    if "macos" in targets_selected: TARGETS.append(["macOS", "unified", "macos"])
    if "macos_x86_64" in targets_selected: TARGETS.append(["macOS", "x86_64", "macos"])
    if "macos_arm64" in targets_selected: TARGETS.append(["macOS", "arm64", "macos"])

    if "msvc2022" in targets_selected:
        TARGETS.append(["windows", "x86_64", "msvc2022_64"])
    if "msvc2022_arm64" in targets_selected:
        TARGETS.append(["windows", "arm64", "msvc2022_arm64"])
    if "msvc2026" in targets_selected:
        TARGETS.append(["windows", "x86_64", "msvc2026_64"])
    if "msvc2026_arm64" in targets_selected:
        TARGETS.append(["windows", "arm64", "msvc2026_arm64"])

    if "android_armv8" in targets_selected: TARGETS.append(["android", "armv8", "android_arm64_v8a"])
    if "android_armv7" in targets_selected: TARGETS.append(["android", "armv7", "android_armv7"])
    if "android_x86_64" in targets_selected: TARGETS.append(["android", "x86_64", "android_x86_64"])
    if "android_x86" in targets_selected: TARGETS.append(["android", "x86", "android_x86"])

    if "ios" in targets_selected: TARGETS.append(["iOS", "arm64", "ios"])
    if "ios_simulator" in targets_selected: TARGETS.append(["iOS", "simulator", "ios"])

# > using auto-selection
if len(TARGETS) == 0:
    print("TARGETS auto-selection")

    if OS_HOST == "Linux":
        TARGETS.append(["linux", "x86_64", "gcc_64"])
        #TARGETS.append(["linux_x86_64", "x86_64", "gcc_64"])
        #TARGETS.append(["linux_arm64", "arm64", "gcc_arm64"])
        #TARGETS.append(["windows", "x86_64", ""]) # Windows cross compilation

    if OS_HOST == "Darwin":
        TARGETS.append(["macOS", "unified", "macos"])
        TARGETS.append(["iOS", "arm64", "ios"])
        TARGETS.append(["iOS", "simulator", "ios"])

    if OS_HOST == "Windows":
        if "18.0" in os.getenv('VisualStudioVersion', ''):
            TARGETS.append(["windows", "x86_64", "msvc2026_64"])
        else:
            TARGETS.append(["windows", "x86_64", "msvc2022_64"])

    if ANDROID_NDK_ROOT: # Android cross compilation
        TARGETS.append(["android", "armv8", "android_arm64_v8a"])
        TARGETS.append(["android", "armv7", "android_armv7"])
        TARGETS.append(["android", "x86_64", "android_x86_64"])
        TARGETS.append(["android", "x86", "android_x86"])

## RECAP #######################################################################

# > targets recap:
print("TARGETS selected:\n" + str(TARGETS) + "\n")

# > softwares recap:
print("SOFTWARES selected:\n" + str(softwares_selected) + "\n")

# > debug symbols recap:
print("DEBUG SYMBOLS:\n" + ("yes" if DEBUG_SYMBOLS else "no (shared libraries stripped)") + "\n")

## DOWNLOAD TOOLS ##############################################################

## Android OpenSSL (version: git)
for TARGET in TARGETS:
    if TARGET[0] == "android":
        FILE_androidopenssl = "android_openssl-master.zip"
        DIR_androidopenssl = "android_openssl-master"

        if not os.path.exists(src_dir + FILE_androidopenssl):
            print("> Downloading " + FILE_androidopenssl + "...")
            urllib.request.urlretrieve("https://github.com/KDAB/android_openssl/archive/master.zip", src_dir + FILE_androidopenssl)
        if not os.path.isdir("env/" + DIR_androidopenssl):
            zipSSL = zipfile.ZipFile(src_dir + FILE_androidopenssl)
            zipSSL.extractall("env/")

## gas-preprocessor (version: git ac18363)
# Windows arm64: lets MSVC's armasm64 assemble the GNU style ARM assembly of FFmpeg and dav1d (runs with the MSYS2 perl)
VERSION_gaspp = "ac1836309c2e77023c228b7184485597286289d3"
DIR_gaspp = src_dir + "gas-preprocessor/"
FILE_gaspp = DIR_gaspp + "gas-preprocessor.pl"

if any(TARGET[0] == "windows" and TARGET[1] == "arm64" for TARGET in TARGETS):
    if not os.path.exists(FILE_gaspp):
        print("> Downloading gas-preprocessor.pl...")
        os.makedirs(DIR_gaspp, exist_ok=True)
        urllib.request.urlretrieve("https://raw.githubusercontent.com/FFmpeg/gas-preprocessor/" + VERSION_gaspp + "/gas-preprocessor.pl", FILE_gaspp)

## DOWNLOAD SOFTWARES ##########################################################

## FFmpeg
# ffmpeg<major>_<license>: every bundle installs into the same prefix, only one per run.
VERSIONS_ffmpeg = {"8": "8.1.4", "9": "9.1"}

ffmpeg_selected = [s for s in softwares if s in softwares_selected]
if len(ffmpeg_selected) > 1:
    print("ERROR: " + " and ".join(ffmpeg_selected) + " can't be built in the same run (same install prefix), select one with --softwares")
    sys.exit(1)
FFMPEG_MAJOR, FFMPEG_LICENSE = ffmpeg_selected[0][len("ffmpeg"):].split("_") if ffmpeg_selected else ("9", "lgpl")

VERSION_ffmpeg = VERSIONS_ffmpeg[FFMPEG_MAJOR]
FILE_ffmpeg = "ffmpeg-" + VERSION_ffmpeg + ".tar.xz"
DIR_ffmpeg = "ffmpeg-" + VERSION_ffmpeg

if ffmpeg_selected:
    if not os.path.exists(src_dir + FILE_ffmpeg):
        print("> Downloading " + FILE_ffmpeg + "...")
        urllib.request.urlretrieve("https://ffmpeg.org/releases/" + FILE_ffmpeg, src_dir + FILE_ffmpeg)

## dav1d AV1 software decoder (static build)
VERSION_dav1d = "1.5.5"
FILE_dav1d = "dav1d-" + VERSION_dav1d + ".tar.xz"
DIR_dav1d = "dav1d-" + VERSION_dav1d

if ffmpeg_selected:
    if not os.path.exists(src_dir + FILE_dav1d):
        print("> Downloading " + FILE_dav1d + "...")
        urllib.request.urlretrieve("https://downloads.videolan.org/pub/videolan/dav1d/" + VERSION_dav1d + "/" + FILE_dav1d, src_dir + FILE_dav1d)

## SVT-AV1
VERSION_svtav1 = "4.3.0"
FILE_svtav1 = "SVT-AV1-v" + VERSION_svtav1 + ".tar.bz2"
DIR_svtav1 = "SVT-AV1-v" + VERSION_svtav1

if ffmpeg_selected:
    if not os.path.exists(src_dir + FILE_svtav1):
        print("> Downloading " + FILE_svtav1 + "...")
        urllib.request.urlretrieve("https://gitlab.com/AOMediaCodec/SVT-AV1/-/archive/v" + VERSION_svtav1 + "/" + FILE_svtav1, src_dir + FILE_svtav1)

## Opus
VERSION_opus = "1.6.1"
FILE_opus = "opus-" + VERSION_opus + ".tar.gz"
DIR_opus = "opus-" + VERSION_opus

if ffmpeg_selected:
    if not os.path.exists(src_dir + FILE_opus):
        print("> Downloading " + FILE_opus + "...")
        urllib.request.urlretrieve("https://downloads.xiph.org/releases/opus/" + FILE_opus, src_dir + FILE_opus)

## x264 (version: git stable b35605a)
VERSION_x264 = "b35605ace3ddf7c1a5d67a2eb553f034aef41d55"
FILE_x264 = "x264-" + VERSION_x264 + ".tar.bz2"
DIR_x264 = "x264-" + VERSION_x264

if FFMPEG_LICENSE == "gpl":
    if not os.path.exists(src_dir + FILE_x264):
        print("> Downloading " + FILE_x264 + "...")
        urllib.request.urlretrieve("https://code.videolan.org/videolan/x264/-/archive/" + VERSION_x264 + "/" + FILE_x264, src_dir + FILE_x264)

## x265
VERSION_x265 = "4.2"
FILE_x265 = "x265_" + VERSION_x265 + ".tar.gz"
DIR_x265 = "x265_" + VERSION_x265

if FFMPEG_LICENSE == "gpl":
    if not os.path.exists(src_dir + FILE_x265):
        print("> Downloading " + FILE_x265 + "...")
        urllib.request.urlretrieve("https://downloads.videolan.org/pub/videolan/x265/" + FILE_x265, src_dir + FILE_x265)

## libvpx
VERSION_libvpx = "1.17.0"
FILE_libvpx = "libvpx-" + VERSION_libvpx + ".tar.gz"
DIR_libvpx = "libvpx-" + VERSION_libvpx

if ffmpeg_selected:
    if not os.path.exists(src_dir + FILE_libvpx):
        print("> Downloading " + FILE_libvpx + "...")
        urllib.request.urlretrieve("https://github.com/webmproject/libvpx/archive/refs/tags/v" + VERSION_libvpx + ".tar.gz", src_dir + FILE_libvpx)

## NVIDIA NVENC/NVDEC/CUDA headers (Linux, Windows x86_64)
# 12.1 needs NVIDIA drivers 530.41.03+ (Linux) or 531.61+ (Windows)
VERSION_ffnvcodec = "12.1.14.1"
FILE_ffnvcodec = "nv-codec-headers-n" + VERSION_ffnvcodec + ".tar.gz"
DIR_ffnvcodec = "nv-codec-headers-n" + VERSION_ffnvcodec

if ffmpeg_selected and any(TARGET[0] == "linux" or (TARGET[0] == "windows" and TARGET[1] != "arm64") for TARGET in TARGETS):
    if not os.path.exists(src_dir + FILE_ffnvcodec):
        print("> Downloading " + FILE_ffnvcodec + "...")
        urllib.request.urlretrieve("https://github.com/FFmpeg/nv-codec-headers/archive/refs/tags/n" + VERSION_ffnvcodec + ".tar.gz", src_dir + FILE_ffnvcodec)

## AMD AMF headers (Windows x86_64)
VERSION_amf = "1.5.3"
FILE_amf = "AMF-headers-v" + VERSION_amf + ".tar.gz"
DIR_amf = "amf-headers-v" + VERSION_amf

if ffmpeg_selected and any(TARGET[0] == "windows" and TARGET[1] != "arm64" for TARGET in TARGETS):
    if not os.path.exists(src_dir + FILE_amf):
        print("> Downloading " + FILE_amf + "...")
        urllib.request.urlretrieve("https://github.com/GPUOpen-LibrariesAndSDKs/AMF/releases/download/v" + VERSION_amf + "/" + FILE_amf, src_dir + FILE_amf)

## zlib
# Windows only (the other platforms have a system zlib), built as a static library linked into FFmpeg
VERSION_zlib = "1.4"
FILE_zlib = "zlib-" + VERSION_zlib + ".tar.xz"
DIR_zlib = "zlib-" + VERSION_zlib

if ffmpeg_selected and any(TARGET[0] == "windows" for TARGET in TARGETS):
    if not os.path.exists(src_dir + FILE_zlib):
        print("> Downloading " + FILE_zlib + "...")
        urllib.request.urlretrieve("https://github.com/madler/zlib/releases/download/v" + VERSION_zlib + "/" + FILE_zlib, src_dir + FILE_zlib)

## BUILD SOFTWARES #############################################################

def msys2_path(path):
    """
    @brief Convert a Windows path into an MSYS2 one (ex: C:/dir/file > /c/dir/file).
    @param path: the Windows path to convert, absolute or relative.
    @return the MSYS2 path, unchanged if it has no drive letter.
    """
    path = path.replace("\\", "/")
    if len(path) > 1 and path[1] == ":":
        path = "/" + path[0].lower() + path[2:]
    return path

def msys2_call(command, cwd, env):
    """
    @brief Run a command line from an MSYS2 shell, keeping the MSVC environment (PATH, INCLUDE, LIB).
    @param command: the shell command line.
    @param cwd: path of the working directory.
    @param env: the environment of the shell.
    @return the exit code of the command line.
    """
    env = dict(env, MSYS2_PATH_TYPE="inherit", CHERE_INVOKING="1")
    return subprocess.call([MSYS2_ROOT + "/usr/bin/bash.exe", "-lc", command], cwd=cwd, env=env)

def meson_cross_file(cross_file, os_target, arch, arch_target):
    """
    @brief Write a meson cross file for one architecture of a target.
    @param cross_file: path of the cross file to write.
    @param os_target: the target OS, as used in TARGETS.
    @param arch: the architecture being built (multi-architecture targets build each one separately).
    @param arch_target: the target architecture, as used in TARGETS (tells iOS devices and simulators apart).
    @return the path of the cross file, or None for the native builds (Linux and Windows).
    """
    if os_target in ["linux", "windows"]:
        return None
    cpu_family, cpu = {"armv8": ("aarch64", "aarch64"), "arm64": ("aarch64", "aarch64"), "armv7": ("arm", "armv7"),
                       "x86_64": ("x86_64", "x86_64"), "x86": ("x86", "i686")}[arch]
    c_args = []
    if os_target == "android":
        ndk_env, _ = autotools_env(os_target, arch, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)
        binaries = {"c": [ndk_env["CC"]], "ar": [ndk_env["AR"]], "strip": [ndk_env["STRIP"]]}
    elif os_target == "macOS":
        binaries = {"c": ["clang", "-arch", arch], "ar": ["ar"], "strip": ["strip"]}
        c_args = ["-mmacosx-version-min=" + MACOS_DEPLOYMENT_TARGET]
    elif os_target == "iOS":
        sdk = "iphoneos" if arch_target == "arm64" else "iphonesimulator"
        sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"]).decode().strip()
        binaries = {"c": ["xcrun", "--sdk", sdk, "clang", "-arch", arch], "ar": ["ar"], "strip": ["strip"]}
        c_args = ["-isysroot", sdk_path, ("-miphoneos-version-min=" if sdk == "iphoneos" else "-mios-simulator-version-min=") + IOS_DEPLOYMENT_TARGET]
    meson_list = lambda values: "[" + ", ".join("'" + v + "'" for v in values) + "]"
    with open(cross_file, "w", encoding="utf-8") as f:
        f.write("[binaries]\n")
        for name, command in binaries.items():
            f.write(name + " = " + meson_list(command) + "\n")
        f.write("\n[built-in options]\n")
        f.write("c_args = " + meson_list(c_args) + "\n")
        f.write("c_link_args = " + meson_list(c_args) + "\n")
        f.write("\n[host_machine]\n")
        f.write("system = '" + ("android" if os_target == "android" else "darwin") + "'\n")
        f.write("cpu_family = '" + cpu_family + "'\ncpu = '" + cpu + "'\nendian = 'little'\n")
    return cross_file

def cmake_cross_args(os_target, arch, arch_target):
    """
    @brief Get the CMake arguments to build one architecture of a target.
    @param os_target: the target OS, as used in TARGETS.
    @param arch: the architecture being built (multi-architecture targets build each one separately).
    @param arch_target: the target architecture, as used in TARGETS (tells iOS devices and simulators apart).
    @return the CMake arguments, empty for the native builds (Linux and Windows).
    @note On Apple platforms CMAKE_SYSTEM_PROCESSOR is set too: the libraries pick their SIMD code from it (ex: Opus), and CMake gives the host processor otherwise (ex: arm64 while building x86_64 on Apple Silicon).
    """
    if os_target in ["linux", "windows"]:
        return []
    if os_target == "android":
        abi = {"armv8": "arm64-v8a", "armv7": "armeabi-v7a", "x86_64": "x86_64", "x86": "x86"}[arch]
        return ["-DCMAKE_TOOLCHAIN_FILE=" + ANDROID_NDK_ROOT + "/build/cmake/android.toolchain.cmake",
                "-DANDROID_ABI=" + abi, "-DANDROID_PLATFORM=android-" + ANDROID_API_LEVEL]
    args = ["-DCMAKE_OSX_ARCHITECTURES=" + arch, "-DCMAKE_SYSTEM_PROCESSOR=" + ("aarch64" if arch == "arm64" else arch)]
    if os_target == "macOS":
        return args + ["-DCMAKE_SYSTEM_NAME=Darwin", "-DCMAKE_OSX_DEPLOYMENT_TARGET=" + MACOS_DEPLOYMENT_TARGET]
    sdk = "iphoneos" if arch_target == "arm64" else "iphonesimulator"
    return args + ["-DCMAKE_SYSTEM_NAME=iOS", "-DCMAKE_OSX_SYSROOT=" + sdk, "-DCMAKE_OSX_DEPLOYMENT_TARGET=" + IOS_DEPLOYMENT_TARGET]

def android_pkgconfig_cleanup(os_target, pkgconfig_dir):
    """
    @brief Remove the private link flags that don't apply to Android from the pkg-config files of a prefix.
    @param os_target: the target OS, nothing is done unless it's "android".
    @param pkgconfig_dir: path of the pkg-config directory to clean.
    @note Android has no libpthread (pthreads are part of libc).
    """
    if os_target != "android" or not os.path.isdir(pkgconfig_dir):
        return
    for name in os.listdir(pkgconfig_dir):
        if name.endswith(".pc"):
            with open(pkgconfig_dir + name, "r+", encoding="utf-8") as pc:
                lines = pc.read().split("\n")
                for i, line in enumerate(lines):
                    if line.startswith("Libs"):
                        lines[i] = " ".join(flag for flag in line.split(" ") if flag != "-lpthread")
                pc.seek(0)
                pc.truncate()
                pc.write("\n".join(lines))

def android_openssl_dirs(arch):
    """
    @brief Get the directories of KDAB's Android OpenSSL build (the one Qt applications ship).
    @param arch: the Android architecture, as used in TARGETS.
    @return a (include_dir, lib_dir) tuple, lib_dir holding libssl_3.so and libcrypto_3.so.
    """
    ssl_dir = contribs_dir + "/env/" + DIR_androidopenssl + "/ssl_3/"
    ssl_abi = {"armv8": "arm64-v8a", "armv7": "armeabi-v7a", "x86_64": "x86_64", "x86": "x86"}[arch]
    return ssl_dir + "include/", ssl_dir + ssl_abi + "/"

def ffmpeg_check_dependencies(os_target, arch_target, prefix_dir):
    """
    @brief Check the runtime dependencies of the FFmpeg shared libraries of an install prefix.
    @param os_target: the target OS, as used in TARGETS.
    @param arch_target: the target architecture, as used in TARGETS.
    @param prefix_dir: path of the install prefix.
    @return True if every dependency is a system library, or a library of the install prefix.
    @note Catches the libraries picked up from the build machine by mistake (ex: a Homebrew dylib, a newer OpenSSL). Unexpected dependencies stop the script on CI (CI environment variable set), and are only reported otherwise.
    @note iOS has no shared libraries to check.
    """
    if os_target == "iOS":
        return True

    ffmpeg_lib = re.compile(r"^(lib)?(avcodec|avformat|avutil|avfilter|avdevice|swscale|swresample)")
    lib_dir = prefix_dir + ("bin/" if os_target == "windows" else "lib/")
    own_libs = set(f.lower() for f in os.listdir(lib_dir)) if os.path.isdir(lib_dir) else set()
    libraries = [lib_dir + f for f in sorted(os.listdir(lib_dir)) if ffmpeg_lib.match(f) and not os.path.islink(lib_dir + f)
                 and re.search(r"\.(so(\.\d+)*|dylib|dll)$", f)] if own_libs else []

    if os_target == "linux":
        # glibc, and the system libraries FFmpeg is configured with (OpenSSL: the 3.x ABI of the oldest supported distribution),
        # plus the GCC C++ runtime of x265 (gpl bundles), and the glibc vector math its -ffast-math code calls (libmvec)
        system_libs = ["libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "librt.so.1", "libz.so.1", "libbz2.so.1.0",
                       "liblzma.so.5", "libva.so.2", "libva-drm.so.2", "libdrm.so.2", "libssl.so.3", "libcrypto.so.3",
                       "libstdc++.so.6", "libgcc_s.so.1", "libmvec.so.1"]
        is_system = lambda dep: dep in system_libs or dep.startswith("ld-linux")
    elif os_target == "android":
        # plus the C++ runtime of x265 (gpl bundles), the one Qt applications ship
        system_libs = ["libc.so", "libm.so", "libdl.so", "liblog.so", "libz.so", "libandroid.so", "libmediandk.so", "libcamera2ndk.so",
                       "libc++_shared.so"]
        is_system = lambda dep: dep in system_libs
    elif os_target == "macOS":
        is_system = lambda dep: dep.startswith("/usr/lib/") or dep.startswith("/System/Library/")
    elif os_target == "windows":
        system32 = os.path.join(os.environ.get("SystemRoot", "C:/Windows"), "System32")
        is_system = lambda dep: (dep.startswith("api-ms-win-") or dep.startswith("ext-ms-win-") or dep.startswith("vcruntime")
                                 or dep.startswith("msvcp") or os.path.exists(os.path.join(system32, dep)))

    unexpected = []
    for library in libraries:
        if os_target in ["linux", "android"]:
            readelf = "readelf"
            if os_target == "android":
                readelf = os.path.dirname(autotools_env(os_target, arch_target, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)[0]["CC"]) + "/llvm-readelf"
            output = subprocess.check_output([readelf, "-d", library]).decode(errors="replace")
            deps = re.findall(r"\(NEEDED\).*\[(.+?)\]", output)
        elif os_target == "macOS":
            output = subprocess.check_output(["otool", "-L", library]).decode(errors="replace")
            deps = [line.split()[0] for line in output.splitlines() if "(compatibility version" in line]
        elif os_target == "windows":
            output = subprocess.check_output(["dumpbin", "/nologo", "/dependents", library]).decode(errors="replace")
            deps = [line.strip().lower() for line in output.splitlines()
                    if line.strip().lower().endswith(".dll") and " " not in line.strip()]
        for dep in deps:
            name = dep.split("/")[-1].lower() if dep.startswith("@rpath/") else dep.lower()
            if not is_system(dep) and name not in own_libs:
                unexpected.append(os.path.basename(library) + " > " + dep)

    if unexpected:
        print("> " + ("ERROR" if os.getenv("CI") else "WARNING") + ": unexpected runtime dependencies (not system libraries, not in " + lib_dir + "):")
        for line in sorted(set(unexpected)):
            print("  - " + line)
        if os.getenv("CI"):
            sys.exit(1)
        return False
    print("> Runtime dependencies checked (" + str(len(libraries)) + " libraries)")
    return True

def ffmpeg_deps(os_target, arch, arch_target, build_dir, deps_dir):
    """
    @brief Build the static libraries FFmpeg links with, into a private install prefix.
    @param os_target: the target OS, as used in TARGETS.
    @param arch: the architecture being built (multi-architecture targets build each one separately).
    @param arch_target: the target architecture, as used in TARGETS.
    @param build_dir: path of the target build directory, holding the extracted sources.
    @param deps_dir: path of the private install prefix.
    @return the FFmpeg configure arguments enabling the libraries and headers installed for this architecture.
    @note dav1d and Opus are built everywhere, zlib only on Windows (the other platforms have a system zlib).
    @note SVT-AV1 is only built for 64-bit architectures (Android armv7 and x86 have no AV1 encoder), and not for Windows arm64 (its GNU style ARM assembly doesn't build with MSVC).
    @note libvpx is built everywhere, with its own configure (Visual Studio projects built by msbuild on Windows, x86_64 assembly through yasm). The Android x86 and iOS simulator builds have no SIMD code (generic target).
    @note x264 and x265 are GPL: only built for the gpl bundles.
    @note libvpx encodes VP9 in 8, 10 and 12-bit.
    @note x265 encodes in 8 and 10-bit (Main and Main10): a Main10 library is built and merged into libx265, except on Android armv7 and x86 (8-bit only, x265 only supports high bit depths on 64-bit architectures).
    @note x265 has no assembly on Android (except x86_64), iOS arm64 and Windows arm64: its ARM assembly is built by custom commands, without the target flags of these cross builds (or with GNU flags for MSVC).
    @note x265 is C++: FFmpeg links its C++ runtime (libstdc++ on Linux, libc++ on Apple platforms, libc++_shared on Android).
    @note On Windows, x265 reads the registry: its pkg-config file gets advapi32, which x265 leaves out (MinGW links it by default).
    @note On Windows, SVT-AV1's pkg-config file loses its Cflags.private (-UEB_DLL): FFmpeg's configure passes it to link.exe, and since FFmpeg 9 an unknown linker option fails the check.
    @note NVIDIA (nv-codec-headers, Linux and Windows) and AMD AMF (Windows) are headers only: FFmpeg loads the driver libraries at runtime, they're not runtime dependencies.
    @note Neither is built for Windows arm64: FFmpeg's configure only allows NVIDIA on x86 and Linux aarch64, and neither vendor ships a Windows on ARM driver for it.
    @note On Android, KDAB's OpenSSL (libssl_3.so, libcrypto_3.so, the build Qt applications ship) gets a pkg-config file: FFmpeg's configure only knows the -lssl -lcrypto names otherwise.
    @note The libraries end up inside the FFmpeg shared libraries, the private prefix isn't deployed (except its static libraries on iOS, where FFmpeg is static too).
    @note On Windows, the static libraries also get the names FFmpeg's MSVC toolchain links ('-ldav1d' > dav1d.lib, and the special case '-lz' > zlib.lib).
    @note On Windows, the libraries use the dynamic CRT (/MD, the meson and CMake release default), like FFmpeg and Qt.
    @note SVT-AV1's link time optimization is disabled: the static library would hold compiler specific bitcode.
    @note On Android, the CMake builds get the NDK tools on PATH: SVT-AV1 replaces the archiver with a bare 'llvm-ar'.
    """
    deps_prefix = deps_dir.replace("\\", "/")
    static_lib = lambda name: deps_dir + "lib/" + (name + ".lib" if os_target == "windows" else "lib" + name + ".a")
    ffmpeg_args = []

    def cmake_build(name, source_dir, args, install=True):
        """
        @brief Configure and build a CMake dependency (static, Ninja), then install it into the private prefix.
        @param name: the dependency name, for its build directory.
        @param source_dir: path of the directory holding the CMakeLists.txt.
        @param args: the dependency's own configure arguments.
        @param install: False to leave the build in its build directory.
        @return the path of the build directory.
        """
        dep_build_dir = build_dir + name + "-build-" + arch + "/"
        if os.path.isdir(dep_build_dir):
            shutil.rmtree(dep_build_dir)
        cmake_env = os.environ.copy()
        if os_target == "android":
            ndk_bin = os.path.dirname(autotools_env(os_target, arch, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)[0]["CC"])
            cmake_env["PATH"] = ndk_bin + os.pathsep + cmake_env.get("PATH", "")
        subprocess.check_call(["cmake", "-G", "Ninja", "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DCMAKE_INSTALL_PREFIX=" + deps_prefix,
                               "-DCMAKE_INSTALL_LIBDIR=lib", "-DBUILD_SHARED_LIBS=OFF", "-DCMAKE_POSITION_INDEPENDENT_CODE=ON"]
                              + cmake_cross_args(os_target, arch, arch_target) + args + ["-S", source_dir, "-B", dep_build_dir], env=cmake_env)
        subprocess.check_call(["cmake", "--build", dep_build_dir, "--config", BUILD_TYPE, "--parallel", str(JOBS)], env=cmake_env)
        if install:
            subprocess.check_call(["cmake", "--install", dep_build_dir, "--config", BUILD_TYPE], env=cmake_env)
        return dep_build_dir

    if os_target == "android":
        ssl_include_dir, ssl_lib_dir = android_openssl_dirs(arch)
        with open(ssl_include_dir + "openssl/opensslv.h", encoding="utf-8") as f:
            ssl_version = re.search(r'define\s+OPENSSL_VERSION_STR\s+"([^"]+)"', f.read()).group(1)
        os.makedirs(deps_dir + "lib/pkgconfig/", exist_ok=True)
        with open(deps_dir + "lib/pkgconfig/openssl.pc", "w", encoding="utf-8") as f:
            f.write("Name: OpenSSL\nDescription: KDAB Android OpenSSL\nVersion: " + ssl_version + "\n")
            f.write("Libs: -L" + ssl_lib_dir + " -lssl_3 -lcrypto_3\nCflags: -I" + ssl_include_dir + "\n")

    if os_target == "linux" or (os_target == "windows" and arch != "arm64"):
        shutil.copytree(build_dir + DIR_ffnvcodec + "/include/ffnvcodec", deps_dir + "include/ffnvcodec", dirs_exist_ok=True)
        os.makedirs(deps_dir + "lib/pkgconfig/", exist_ok=True)
        with open(build_dir + DIR_ffnvcodec + "/ffnvcodec.pc.in", encoding="utf-8") as f:
            ffnvcodec_pc = f.read().replace("@@PREFIX@@", deps_prefix.rstrip("/"))
        with open(deps_dir + "lib/pkgconfig/ffnvcodec.pc", "w", encoding="utf-8") as f:
            f.write(ffnvcodec_pc)
        ffmpeg_args += ["--enable-ffnvcodec", "--enable-cuda", "--enable-cuvid", "--enable-nvdec", "--enable-nvenc"]

    if os_target == "windows" and arch != "arm64":
        shutil.copytree(build_dir + DIR_amf + "/AMF", deps_dir + "include/AMF", dirs_exist_ok=True)
        ffmpeg_args.append("--enable-amf")

    if not os.path.exists(deps_dir + "lib/libdav1d.a") and not os.path.exists(deps_dir + "lib/dav1d.lib"):
        print("> Building dav1d (" + arch + ")")
        dav1d_build_dir = build_dir + "dav1d-build-" + arch + "/"
        if os.path.isdir(dav1d_build_dir):
            shutil.rmtree(dav1d_build_dir)
        dav1d_args = ["--prefix=" + deps_prefix, "--libdir=lib", "--buildtype=release", "--default-library=static",
                      "--wrap-mode=nodownload", "-Denable_tools=false", "-Denable_examples=false", "-Denable_tests=false"]
        if DEBUG_SYMBOLS:
            dav1d_args.append("-Ddebug=true")
        cross_file = meson_cross_file(build_dir + "meson-cross-" + arch + ".txt", os_target, arch, arch_target)
        if cross_file:
            dav1d_args += ["--cross-file", cross_file]
        if os_target == "windows" and arch == "arm64":
            # MSVC assembles the GNU style ARM assembly through gas-preprocessor.pl, run with the MSYS2 perl.
            # A native file points meson at both, instead of adding the MSYS2 binaries (and their 'link') to the PATH
            native_file = build_dir + "meson-native-" + arch + ".txt"
            with open(native_file, "w", encoding="utf-8") as f:
                f.write("[binaries]\n")
                f.write("gas-preprocessor.pl = ['" + (MSYS2_ROOT + "/usr/bin/perl.exe").replace("\\", "/") + "', '" + FILE_gaspp.replace("\\", "/") + "']\n")
            dav1d_args += ["--native-file", native_file]
        subprocess.check_call(["meson", "setup", dav1d_build_dir, build_dir + DIR_dav1d] + dav1d_args)
        subprocess.check_call(["meson", "compile", "-C", dav1d_build_dir, "-j", str(JOBS)])
        subprocess.check_call(["meson", "install", "-C", dav1d_build_dir])
        if os_target == "windows" and os.path.exists(deps_dir + "lib/libdav1d.a"):
            shutil.copy2(deps_dir + "lib/libdav1d.a", deps_dir + "lib/dav1d.lib")

    if os_target == "windows" and not os.path.exists(deps_dir + "lib/zlib.lib"):
        print("> Building zlib (" + arch + ")")
        cmake_build("zlib", build_dir + DIR_zlib, ["-DZLIB_BUILD_SHARED=OFF", "-DZLIB_BUILD_TESTING=OFF"])
        zlib_static = glob.glob(deps_dir + "lib/libz*.lib") + glob.glob(deps_dir + "lib/zs.lib")
        if not zlib_static:
            print("ERROR: zlib static library not found in " + deps_dir + "lib/")
            sys.exit(1)
        shutil.copy2(zlib_static[0], deps_dir + "lib/zlib.lib")

    if not os.path.exists(static_lib("opus")):
        print("> Building Opus (" + arch + ")")
        cmake_build("opus", build_dir + DIR_opus, ["-DOPUS_BUILD_SHARED_LIBRARY=OFF", "-DOPUS_BUILD_TESTING=OFF",
                                                   "-DOPUS_BUILD_PROGRAMS=OFF", "-DBUILD_TESTING=OFF"])
    ffmpeg_args.append("--enable-libopus")

    if arch not in ["armv7", "x86"] and not (os_target == "windows" and arch == "arm64"):
        if not os.path.exists(static_lib("SvtAv1Enc")):
            print("> Building SVT-AV1 (" + arch + ")")
            cmake_build("svtav1", build_dir + DIR_svtav1, ["-DBUILD_APPS=OFF", "-DBUILD_TESTING=OFF", "-DSVT_AV1_LTO=OFF"])
            if os_target == "windows":
                svtav1_pc = deps_dir + "lib/pkgconfig/SvtAv1Enc.pc"
                with open(svtav1_pc, "r+", encoding="utf-8") as pc:
                    lines = [line for line in pc.read().split("\n") if not line.startswith("Cflags.private:")]
                    pc.seek(0)
                    pc.truncate()
                    pc.write("\n".join(lines))
        ffmpeg_args.append("--enable-libsvtav1")

    if FFMPEG_LICENSE == "gpl":
        if not os.path.exists(deps_dir + "lib/" + ("libx264.lib" if os_target == "windows" else "libx264.a")):
            print("> Building x264 (" + arch + ")")
            x264_build_dir = build_dir + "x264-build-" + arch + "/"
            if os.path.isdir(x264_build_dir):
                shutil.rmtree(x264_build_dir)
            os.makedirs(x264_build_dir)
            x264_args = ["--prefix=" + deps_prefix, "--enable-static", "--enable-pic", "--disable-cli", "--disable-opencl",
                         "--disable-lavf", "--disable-swscale", "--disable-ffms", "--disable-gpac", "--disable-lsmash", "--disable-avs"]
            if DEBUG_SYMBOLS:
                x264_args.append("--enable-debug")
            x264_env = os.environ.copy()
            if os_target == "android":
                x264_env, host_args = autotools_env(os_target, arch, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)
                x264_args += host_args
                if arch == "x86":
                    # 32-bit x86 assembly isn't position independent: Android refuses text relocations
                    x264_args.append("--disable-asm")
            elif os_target in ["macOS", "iOS"]:
                x264_args.append("--host=" + ("aarch64" if arch == "arm64" else "x86_64") + "-apple-darwin")
                if os_target == "macOS":
                    x264_env["CC"] = "clang -arch " + arch + " -mmacosx-version-min=" + MACOS_DEPLOYMENT_TARGET
                else:
                    sdk = "iphoneos" if arch_target == "arm64" else "iphonesimulator"
                    sdk_path = subprocess.check_output(["xcrun", "--sdk", sdk, "--show-sdk-path"]).decode().strip()
                    x264_env["CC"] = ("xcrun --sdk " + sdk + " clang -arch " + arch + " -isysroot " + sdk_path + " "
                                      + ("-miphoneos-version-min=" if sdk == "iphoneos" else "-mios-simulator-version-min=") + IOS_DEPLOYMENT_TARGET)
            elif os_target == "windows":
                # x264's configure only supports MSVC from an MSYS2 shell, its arm64 assembly goes through its own gas-preprocessor.pl
                x264_env["CC"] = "cl"
                x264_args += ["--host=" + ("aarch64" if arch == "arm64" else "x86_64") + "-w64-mingw32", "--extra-cflags=-MD"]

            if os_target == "windows":
                import shlex
                x264_cmd = " ".join([shlex.quote(msys2_path(build_dir + DIR_x264 + "/configure"))] + [shlex.quote(a) for a in x264_args])
                x264_cmd += " && make -j" + str(JOBS) + " && make install-lib-static"
                if msys2_call(x264_cmd, x264_build_dir, x264_env) != 0:
                    print("ERROR: x264 build failed (" + arch + ")")
                    sys.exit(1)
            else:
                subprocess.check_call([build_dir + DIR_x264 + "/configure"] + x264_args, cwd=x264_build_dir, env=x264_env)
                subprocess.check_call(["make", "-j" + str(JOBS)], cwd=x264_build_dir, env=x264_env)
                subprocess.check_call(["make", "install-lib-static"], cwd=x264_build_dir, env=x264_env)
        ffmpeg_args.append("--enable-libx264")

        if not os.path.exists(static_lib("x265")):
            print("> Building x265 (" + arch + ")")
            x265_args = ["-DENABLE_SHARED=OFF", "-DENABLE_CLI=OFF", "-DENABLE_LIBNUMA=OFF"]
            if os_target == "android":
                x265_args.append("-DANDROID_STL=c++_shared")
            if (os_target == "android" and arch != "x86_64") or (os_target in ["iOS", "windows"] and arch == "arm64"):
                x265_args.append("-DENABLE_ASSEMBLY=OFF")
            x265_lib = deps_dir + "lib/" + ("x265-static.lib" if os_target == "windows" else "libx265.a")
            x265_10bit_lib = None
            if arch not in ["armv7", "x86"]:
                # x265 builds one bit depth per library: the Main10 one is linked into the 8-bit one (x265_api_get(10))
                x265_10bit_dir = cmake_build("x265-10bit", build_dir + DIR_x265 + "/source", x265_args + ["-DHIGH_BIT_DEPTH=ON", "-DEXPORT_C_API=OFF"], install=False)
                x265_10bit_lib = (x265_10bit_dir + os.path.basename(x265_lib)).replace("\\", "/")
                x265_args += ["-DEXTRA_LIB=" + x265_10bit_lib, "-DLINKED_10BIT=ON"]
            cmake_build("x265", build_dir + DIR_x265 + "/source", x265_args)
            if x265_10bit_lib:
                print("> Merging the x265 8-bit and 10-bit libraries (" + arch + ")")
                x265_8bit_lib = build_dir + "x265-8bit-" + arch + os.path.splitext(x265_lib)[1]
                shutil.move(x265_lib, x265_8bit_lib)
                if os_target == "windows":
                    # both libraries hold objects of the same names
                    subprocess.check_call(["lib.exe", "/nologo", "/ignore:4006", "/ignore:4221", "/OUT:" + static_lib("x265"), x265_8bit_lib, x265_10bit_lib])
                elif os_target in ["macOS", "iOS"]:
                    subprocess.check_call(["xcrun", "libtool", "-static", "-o", x265_lib, x265_8bit_lib, x265_10bit_lib])
                else:
                    ar = "ar"
                    if os_target == "android":
                        ar = os.path.dirname(autotools_env(os_target, arch, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)[0]["CC"]) + "/llvm-ar"
                    ar_script = "CREATE " + x265_lib + "\nADDLIB " + x265_8bit_lib + "\nADDLIB " + x265_10bit_lib + "\nSAVE\nEND\n"
                    subprocess.run([ar, "-M"], input=ar_script.encode(), check=True)
            elif os_target == "windows":
                shutil.copy2(x265_lib, static_lib("x265"))
            if os_target in ["android", "windows"]:
                x265_pc = deps_dir + "lib/pkgconfig/x265.pc"
                with open(x265_pc, "r+", encoding="utf-8") as pc:
                    lines = pc.read().split("\n")
                    for i, line in enumerate(lines):
                        if line.startswith("Libs.private:"):
                            flags = line.split()[1:]
                            if os_target == "android":
                                flags = ["-lc++_shared"] + [flag for flag in flags if not re.search(r"c\+\+|stdc|gcc|unwind", flag)]
                            else:
                                flags.append("-ladvapi32")
                            lines[i] = " ".join(["Libs.private:"] + flags)
                    pc.seek(0)
                    pc.truncate()
                    pc.write("\n".join(lines))
        ffmpeg_args.append("--enable-libx265")

    if not os.path.exists(static_lib("vpx")):
        print("> Building libvpx (" + arch + ")")
        vpx_build_dir = build_dir + "libvpx-build-" + arch + "/"
        if os.path.isdir(vpx_build_dir):
            shutil.rmtree(vpx_build_dir)
        os.makedirs(vpx_build_dir)
        vpx_args = ["--prefix=" + deps_prefix, "--enable-static", "--disable-shared", "--enable-pic", "--enable-vp8", "--enable-vp9", "--enable-vp9-highbitdepth",
                    "--disable-examples", "--disable-tools", "--disable-docs", "--disable-unit-tests", "--disable-webm-io", "--disable-libyuv"]
        if DEBUG_SYMBOLS:
            vpx_args.append("--enable-debug")
        vpx_env = os.environ.copy()
        if os_target == "android":
            vpx_env, _ = autotools_env(os_target, arch, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)
            vpx_env["LD"] = vpx_env["CC"]
            vpx_env["NM"] = os.path.dirname(vpx_env["CC"]) + "/llvm-nm"
            if arch in ["armv8", "armv7"]:
                vpx_env["AS"] = vpx_env["CC"]
            vpx_args.append("--target=" + {"armv8": "arm64-android-gcc", "armv7": "armv7-android-gcc",
                                           "x86_64": "x86_64-android-gcc", "x86": "generic-gnu"}[arch])
        elif os_target == "macOS":
            vpx_env.update(CC="clang", CXX="clang++")
            vpx_args += ["--target=" + arch + "-darwin20-gcc", "--extra-cflags=-mmacosx-version-min=" + MACOS_DEPLOYMENT_TARGET]
        elif os_target == "iOS" and arch_target == "arm64":
            vpx_args += ["--target=arm64-darwin-gcc", "--extra-cflags=-miphoneos-version-min=" + IOS_DEPLOYMENT_TARGET]
        elif os_target == "iOS":
            sdk_path = subprocess.check_output(["xcrun", "--sdk", "iphonesimulator", "--show-sdk-path"]).decode().strip()
            sim_flags = " -arch " + arch + " -isysroot " + sdk_path + " -mios-simulator-version-min=" + IOS_DEPLOYMENT_TARGET
            vpx_env.update(CC="xcrun --sdk iphonesimulator clang" + sim_flags, CXX="xcrun --sdk iphonesimulator clang++" + sim_flags,
                           LD="xcrun --sdk iphonesimulator clang" + sim_flags)
            vpx_args.append("--target=generic-gnu")
        elif os_target == "windows":
            vpx_args.append("--target=" + ("arm64" if arch == "arm64" else "x86_64") + "-win64-vs17")
            if arch != "arm64":
                vpx_args.append("--as=yasm")

        if os_target == "windows":
            import shlex
            vpx_platform = "ARM64" if arch == "arm64" else "x64"
            vpx_cmd = " ".join([shlex.quote(msys2_path(build_dir + DIR_libvpx + "/configure"))] + [shlex.quote(a) for a in vpx_args])
            vpx_cmd += " && make -j" + str(JOBS) + " NO_LAUNCH_DEVENV=1"
            vpx_cmd += " && msbuild.exe vpx.sln -m:" + str(JOBS) + " -t:Build -p:Configuration=Release -p:Platform=" + vpx_platform
            if msys2_call(vpx_cmd, vpx_build_dir, vpx_env) != 0:
                print("ERROR: libvpx build failed (" + arch + ")")
                sys.exit(1)
            os.makedirs(deps_dir + "include/vpx/", exist_ok=True)
            for header in glob.glob(build_dir + DIR_libvpx + "/vpx/*.h"):
                shutil.copy2(header, deps_dir + "include/vpx/")
            shutil.copy2(vpx_build_dir + vpx_platform + "/Release/vpxmd.lib", static_lib("vpx"))
            os.makedirs(deps_dir + "lib/pkgconfig/", exist_ok=True)
            with open(deps_dir + "lib/pkgconfig/vpx.pc", "w", encoding="utf-8") as f:
                f.write("prefix=" + deps_prefix.rstrip("/") + "\nlibdir=${prefix}/lib\nincludedir=${prefix}/include\n\n")
                f.write("Name: vpx\nDescription: WebM Project VPx codec implementation\nVersion: " + VERSION_libvpx + "\n")
                f.write("Libs: -L${libdir} -lvpx\nCflags: -I${includedir}\n")
        else:
            subprocess.check_call([build_dir + DIR_libvpx + "/configure"] + vpx_args, cwd=vpx_build_dir, env=vpx_env)
            subprocess.check_call(["make", "-j" + str(JOBS)], cwd=vpx_build_dir, env=vpx_env)
            subprocess.check_call(["make", "install"], cwd=vpx_build_dir, env=vpx_env)
    ffmpeg_args.append("--enable-libvpx")

    android_pkgconfig_cleanup(os_target, deps_dir + "lib/pkgconfig/")
    return ffmpeg_args

for TARGET in TARGETS:

    ## PREPARE environment
    OS_TARGET = TARGET[0]
    ARCH_TARGET = TARGET[1]
    QT_TARGET = TARGET[2]

    build_dir = contribs_dir + "/build/" + OS_TARGET + "_" + ARCH_TARGET + "/"
    env_dir = contribs_dir + "/env/" + OS_TARGET + "_" + ARCH_TARGET + "/"
    env_prefix_dir = env_dir + "usr/"

    os.makedirs(build_dir, exist_ok=True)
    os.makedirs(env_prefix_dir, exist_ok=True)

    print("> TARGET : " + str(TARGET))
    print("- build_dir : " + build_dir)
    print("- env_dir : " + env_dir)
    print("- env_prefix_dir : " + env_prefix_dir)
    print("")

    if OS_TARGET == "windows":
        msvc_check_environment(ARCH_TARGET)

    #### EXTRACT, BUILD & INSTALL ####

    ## FFmpeg
    if ffmpeg_selected:
        ffmpeg_sources = [(FILE_ffmpeg, DIR_ffmpeg), (FILE_dav1d, DIR_dav1d), (FILE_svtav1, DIR_svtav1), (FILE_opus, DIR_opus)]
        ffmpeg_sources.append((FILE_libvpx, DIR_libvpx))
        if FFMPEG_LICENSE == "gpl":
            ffmpeg_sources += [(FILE_x264, DIR_x264), (FILE_x265, DIR_x265)]
        if OS_TARGET == "linux" or (OS_TARGET == "windows" and ARCH_TARGET != "arm64"):
            ffmpeg_sources.append((FILE_ffnvcodec, DIR_ffnvcodec))
        if OS_TARGET == "windows":
            ffmpeg_sources.append((FILE_zlib, DIR_zlib))
            if ARCH_TARGET != "arm64":
                ffmpeg_sources.append((FILE_amf, DIR_amf))
        for ffmpeg_src, ffmpeg_src_dir in ffmpeg_sources:
            if not os.path.isdir(build_dir + ffmpeg_src_dir):
                print("> Extracting " + ffmpeg_src)
                tarfile.open(src_dir + ffmpeg_src).extractall(build_dir)

        # FFmpeg's configure handles one architecture at a time:
        # multi-architecture targets get one build per architecture, merged afterward with lipo
        if OS_TARGET == "macOS":
            ffmpeg_archs = {"unified": ["x86_64", "arm64"], "x86_64": ["x86_64"], "arm64": ["arm64"]}[ARCH_TARGET]
        elif OS_TARGET == "iOS":
            ffmpeg_archs = ["arm64"] if ARCH_TARGET == "arm64" else ["arm64", "x86_64"]
        else:
            ffmpeg_archs = [ARCH_TARGET]

        # Every external library is explicitly selected below, so nothing gets picked up from the host
        ffmpeg_common_args = ["--prefix=" + (msys2_path(env_prefix_dir) if OS_TARGET == "windows" else env_prefix_dir),
                              "--disable-autodetect", "--disable-programs", "--disable-doc", "--enable-pic", "--enable-libdav1d"]
        # FFmpeg compiles with debug symbols and strips its installed shared libraries by default
        ffmpeg_common_args.append("--disable-stripping" if DEBUG_SYMBOLS else "--disable-debug")
        if FFMPEG_LICENSE == "gpl":
            ffmpeg_common_args.append("--enable-gpl")
            if OS_TARGET in ["linux", "android"]:
                # OpenSSL 3 is Apache 2.0, only compatible with the GPL version 3
                ffmpeg_common_args.append("--enable-version3")
        if FFMPEG_BUILD_SUFFIX:
            ffmpeg_common_args.append("--build-suffix=" + FFMPEG_BUILD_SUFFIX)
        if OS_TARGET == "iOS":
            ffmpeg_common_args += ["--enable-static", "--disable-shared"]
        else:
            ffmpeg_common_args += ["--enable-shared", "--disable-static"]

        for arch in ffmpeg_archs:
            ffmpeg_build_dir = build_dir + DIR_ffmpeg + "-build-" + arch + "/"
            os.makedirs(ffmpeg_build_dir, exist_ok=True)
            ffmpeg_env = os.environ.copy()
            ffmpeg_args = list(ffmpeg_common_args)

            # Static dependencies, found by configure through their pkg-config files
            ffmpeg_deps_dir = build_dir + "ffmpeg-deps-" + arch + "/"
            ffmpeg_args += ffmpeg_deps(OS_TARGET, arch, ARCH_TARGET, build_dir, ffmpeg_deps_dir)
            ffmpeg_pkgconfig_dir = ffmpeg_deps_dir + "lib/pkgconfig"
            if OS_TARGET == "linux":
                # the system libraries (libva, libdrm) are found through pkg-config too
                ffmpeg_env["PKG_CONFIG_PATH"] = os.pathsep.join(filter(None, [ffmpeg_pkgconfig_dir, ffmpeg_env.get("PKG_CONFIG_PATH")]))
            else:
                ffmpeg_env["PKG_CONFIG_LIBDIR"] = ffmpeg_pkgconfig_dir
            # the static dependencies need their private libraries (ex: Opus needs -lm)
            ffmpeg_args.append("--pkg-config-flags=--static")

            if OS_TARGET == "linux":
                # $ORIGIN runpath, so the libraries find each other in their own directory.
                # Passed through a linker response file: configure, make and the shell would each expand it otherwise
                with open(ffmpeg_build_dir + "rpath.rsp", "w", encoding="utf-8") as f:
                    f.write("-rpath=$ORIGIN\n")
                ffmpeg_args += ["--enable-zlib", "--enable-bzlib", "--enable-lzma", "--enable-iconv",
                                "--enable-vaapi", "--enable-libdrm", "--enable-openssl",
                                "--extra-ldflags=-Wl,@" + ffmpeg_build_dir + "rpath.rsp"]

            elif OS_TARGET == "android":
                ffmpeg_arch, ffmpeg_cpu = {"armv8": ("aarch64", "armv8-a"), "armv7": ("arm", "armv7-a"),
                                           "x86_64": ("x86_64", "x86-64"), "x86": ("x86", "i686")}[arch]
                ndk_env, _ = autotools_env(OS_TARGET, arch, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)
                ndk_bin = os.path.dirname(ndk_env["CC"]) + "/"
                ffmpeg_args += ["--enable-cross-compile", "--target-os=android", "--arch=" + ffmpeg_arch, "--cpu=" + ffmpeg_cpu,
                                "--cc=" + ndk_env["CC"], "--cxx=" + ndk_env["CXX"], "--ar=" + ndk_bin + "llvm-ar",
                                "--ranlib=" + ndk_bin + "llvm-ranlib", "--nm=" + ndk_bin + "llvm-nm", "--strip=" + ndk_bin + "llvm-strip",
                                "--enable-jni", "--enable-mediacodec", "--enable-zlib", "--enable-openssl"]
                if arch == "x86":
                    # 32-bit x86 assembly isn't position independent: Android refuses text relocations
                    ffmpeg_args.append("--disable-asm")

            elif OS_TARGET == "macOS":
                ffmpeg_arch = "aarch64" if arch == "arm64" else "x86_64"
                ffmpeg_flags = "-arch " + arch + " -mmacosx-version-min=" + MACOS_DEPLOYMENT_TARGET
                ffmpeg_args += ["--enable-cross-compile", "--target-os=darwin", "--arch=" + ffmpeg_arch, "--cc=clang -arch " + arch,
                                "--extra-cflags=" + ffmpeg_flags, "--extra-ldflags=" + ffmpeg_flags + " -Wl,-rpath,@loader_path",
                                "--install-name-dir=@rpath",
                                "--enable-videotoolbox", "--enable-audiotoolbox", "--enable-avfoundation", "--enable-coreimage",
                                "--enable-securetransport", "--enable-zlib", "--enable-bzlib", "--enable-iconv", "--extra-libs=-liconv"]

            elif OS_TARGET == "iOS":
                ffmpeg_arch = "aarch64" if arch == "arm64" else "x86_64"
                ffmpeg_sdk = "iphoneos" if ARCH_TARGET == "arm64" else "iphonesimulator"
                ffmpeg_sdk_path = subprocess.check_output(["xcrun", "--sdk", ffmpeg_sdk, "--show-sdk-path"]).decode().strip()
                ffmpeg_min = ("-miphoneos-version-min=" if ffmpeg_sdk == "iphoneos" else "-mios-simulator-version-min=") + IOS_DEPLOYMENT_TARGET
                ffmpeg_flags = "-arch " + arch + " -isysroot " + ffmpeg_sdk_path + " " + ffmpeg_min
                ffmpeg_args += ["--enable-cross-compile", "--target-os=darwin", "--arch=" + ffmpeg_arch,
                                "--cc=xcrun --sdk " + ffmpeg_sdk + " clang", "--sysroot=" + ffmpeg_sdk_path,
                                "--extra-cflags=" + ffmpeg_flags, "--extra-ldflags=" + ffmpeg_flags,
                                "--enable-videotoolbox", "--enable-audiotoolbox", "--enable-securetransport",
                                "--enable-zlib", "--enable-bzlib", "--enable-iconv", "--extra-libs=-liconv"]

            elif OS_TARGET == "windows":
                ffmpeg_arch = "aarch64" if arch == "arm64" else "x86_64"
                ffmpeg_deps_prefix = ffmpeg_deps_dir.replace("\\", "/")
                ffmpeg_args += ["--toolchain=msvc", "--arch=" + ffmpeg_arch,
                                "--extra-cflags=-MD", "--extra-cflags=-I" + ffmpeg_deps_prefix + "include", "--extra-ldflags=-libpath:" + ffmpeg_deps_prefix + "lib",
                                "--enable-d3d11va", "--enable-d3d12va", "--enable-dxva2", "--enable-mediafoundation", "--enable-schannel", "--enable-zlib"]

            # Multi-architecture targets install each architecture into its own staging directory
            ffmpeg_install_args = []
            if len(ffmpeg_archs) > 1:
                ffmpeg_install_args = ["DESTDIR=" + build_dir + DIR_ffmpeg + "-staging-" + arch]

            print("> Building FFmpeg " + VERSION_ffmpeg + " (" + FFMPEG_LICENSE + ", " + arch + ")")
            if OS_TARGET == "windows":
                # configure and make run from an MSYS2 shell, keeping the MSVC environment (PATH, INCLUDE, LIB)
                import shlex
                ffmpeg_shell_env = "export PKG_CONFIG_LIBDIR=" + shlex.quote(msys2_path(ffmpeg_pkgconfig_dir)) + " && "
                if arch == "arm64":
                    # armasm64 assembles the GNU style ARM assembly through gas-preprocessor.pl
                    ffmpeg_shell_env += "export PATH=" + shlex.quote(msys2_path(DIR_gaspp)) + ":\"$PATH\" && "
                ffmpeg_cmd = ffmpeg_shell_env + " ".join([shlex.quote(msys2_path(build_dir + DIR_ffmpeg + "/configure"))] + [shlex.quote(a) for a in ffmpeg_args])
                if msys2_call(ffmpeg_cmd, ffmpeg_build_dir, ffmpeg_env) != 0:
                    print("ERROR: FFmpeg configure failed (" + arch + ")")
                    sys.exit(1)
                ffmpeg_cmd = ffmpeg_shell_env + "make -j" + str(JOBS) + " && make install"
                if msys2_call(ffmpeg_cmd, ffmpeg_build_dir, ffmpeg_env) != 0:
                    print("ERROR: FFmpeg build failed (" + arch + ")")
                    sys.exit(1)
            else:
                subprocess.check_call([build_dir + DIR_ffmpeg + "/configure"] + ffmpeg_args, cwd=ffmpeg_build_dir, env=ffmpeg_env)
                subprocess.check_call(["make", "-j" + str(JOBS)], cwd=ffmpeg_build_dir, env=ffmpeg_env)
                subprocess.check_call(["make", "install"] + ffmpeg_install_args, cwd=ffmpeg_build_dir, env=ffmpeg_env)

        # Merge the architectures: headers and pkg-config files from the first one, libraries combined with lipo
        if len(ffmpeg_archs) > 1:
            staging_dirs = [build_dir + DIR_ffmpeg + "-staging-" + arch + env_prefix_dir for arch in ffmpeg_archs]
            print("> Merging FFmpeg architectures " + str(ffmpeg_archs) + " > to directory > " + env_prefix_dir)
            shutil.copytree(staging_dirs[0], env_prefix_dir, symlinks=True, dirs_exist_ok=True)
            for lib_file in glob.glob(staging_dirs[0] + "lib/*"):
                if os.path.islink(lib_file) or not os.path.isfile(lib_file): continue
                lib_name = os.path.basename(lib_file)
                subprocess.check_call(["lipo", "-create"] + [d + "lib/" + lib_name for d in staging_dirs] + ["-output", env_prefix_dir + "lib/" + lib_name])

        # FFmpeg is static on iOS: applications link its dependencies too (dav1d, Opus, SVT-AV1, libvpx, x264, x265)
        if OS_TARGET == "iOS":
            os.makedirs(env_prefix_dir + "lib/", exist_ok=True)
            for dep_lib in glob.glob(build_dir + "ffmpeg-deps-" + ffmpeg_archs[0] + "/lib/*.a"):
                dep_name = os.path.basename(dep_lib)
                if dep_name in ["libx264.a", "libx265.a"] and FFMPEG_LICENSE != "gpl":
                    continue # left by a gpl build of the same build directory
                dep_libs = [build_dir + "ffmpeg-deps-" + arch + "/lib/" + dep_name for arch in ffmpeg_archs]
                subprocess.check_call(["lipo", "-create"] + dep_libs + ["-output", env_prefix_dir + "lib/" + dep_name])

        # FFmpeg links KDAB's OpenSSL on Android: shipped next to it
        if OS_TARGET == "android":
            for ssl_lib in ["libssl_3.so", "libcrypto_3.so"]:
                shutil.copy2(android_openssl_dirs(ARCH_TARGET)[1] + ssl_lib, env_prefix_dir + "lib/")

        ffmpeg_check_dependencies(OS_TARGET, ARCH_TARGET, env_prefix_dir)

    #### DEPLOY ####

    deploy_debug_symbols(OS_TARGET, env_prefix_dir, build_dir)

    if deploy:
        deploy_archive(contribs_dir + "/env/", OS_TARGET + "_" + ARCH_TARGET + "/usr", deploy_dir + "-".join(softwares_selected) + "_" + OS_TARGET + "_" + ARCH_TARGET)
