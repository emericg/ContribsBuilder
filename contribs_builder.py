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
print("> Generic contribs builder script")
print("> Make sure you consult ./contribs_builder.py --help")
print("")

targets = ['linux', 'linux_x86_64', 'linux_arm64',
           'macos', 'macos_x86_64', 'macos_arm64',
           'msvc2022', 'msvc2022_arm64', 'msvc2026', 'msvc2026_arm64',
           'android_armv8', 'android_armv7', 'android_x86_64', 'android_x86',
           'ios', 'ios_simulator']

softwares = ['mbedtls',
             'libusb', 'libmtp', 'librtlsdr',
             'libexif', 'taglib', 'minivideo',
             'libavif', 'libheif', 'libjxl']

print("> targets available:")
print(str(targets))
print("")
print("> softwares available:")
print(str(softwares))

## DEPENDENCIES ################################################################
# These software dependencies are needed for this script to run!

## linux:
# python3 cmake ninja libtool automake m4
# sudo apt-get install gcc g++ libxcb-cursor0 libxcb-cursor-dev libgl1-mesa-dev
# libudev-dev (for ?)
# nasm (for libavif, libaom x86 assembly)

## macOS:
# brew install python cmake automake ninja
# brew install libtool pkg-config
# brew install libudev utf8cpp (for libusb)
# brew install iconv gettext (for libexif)
# brew link --force gettext (for libexif)
# brew install nasm (for libavif, libaom x86 assembly)
# xcode (15+)

## Windows:
# python3 (https://www.python.org/downloads/)
# cmake (https://cmake.org/download/)
# ninja (https://ninja-build.org/, also installed by Visual Studio's C++ CMake tools)
# MSVC (2022+): run the script from its developer environment for the target architecture (Developer Command Prompt, or vcvarsall.bat x64|arm64)
# nasm (https://www.nasm.us/, for libavif, libaom x86 assembly)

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

## ARGUMENTS ###################################################################

parser = argparse.ArgumentParser(prog='contribs_builder.py',
                                 description='',
                                 formatter_class=argparse.RawTextHelpFormatter)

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

# Release builds, with debug symbols (libraries installed as built) or without (shared libraries installed stripped)
BUILD_TYPE = "RelWithDebInfo" if DEBUG_SYMBOLS else "Release"
INSTALL_STRIP = [] if DEBUG_SYMBOLS else ["--strip"]

if len(softwares_selected) == 0:
    softwares_selected = softwares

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

# Not needed ATM

## DOWNLOAD SOFTWARES ##########################################################

## mbedTLS
NAME_mbedtls = "mbedTLS"
VERSION_mbedtls = "3.6.8"
FILE_mbedtls = "mbedtls-" + VERSION_mbedtls + ".tar.bz2"
DIR_mbedtls = "mbedtls-" + VERSION_mbedtls

if "mbedtls" in softwares_selected:
    if not os.path.exists(src_dir + FILE_mbedtls):
        print("> Downloading " + FILE_mbedtls + "...")
        urllib.request.urlretrieve("https://github.com/Mbed-TLS/mbedtls/releases/download/mbedtls-" + VERSION_mbedtls + "/" + FILE_mbedtls, src_dir + FILE_mbedtls)

## libUSB
VERSION_libusb = "1.0.30"
FILE_libusb = "libusb-" + VERSION_libusb + ".tar.bz2"
DIR_libusb = "libusb-" + VERSION_libusb

## libMTP
VERSION_libmtp = "1.1.23"
FILE_libmtp = "libmtp-" + VERSION_libmtp + ".tar.gz"
DIR_libmtp = "libmtp-" + VERSION_libmtp

## rtl-sdr
VERSION_librtlsdr = "2.0.3"
FILE_librtlsdr = "rtl-sdr-" + VERSION_librtlsdr + ".tar.gz"
DIR_librtlsdr = "rtl-sdr-" + VERSION_librtlsdr

if {"libusb", "libmtp", "librtlsdr"} & set(softwares_selected):
    if not os.path.exists(src_dir + FILE_libusb):
        print("> Downloading " + FILE_libusb + "...")
        urllib.request.urlretrieve("https://github.com/libusb/libusb/releases/download/v" + VERSION_libusb + "/" + FILE_libusb, src_dir + FILE_libusb)

if "libmtp" in softwares_selected:
    if not os.path.exists(src_dir + FILE_libmtp):
        print("> Downloading " + FILE_libmtp + "...")
        urllib.request.urlretrieve("https://github.com/libmtp/libmtp/releases/download/v" + VERSION_libmtp + "/" + FILE_libmtp, src_dir + FILE_libmtp)

if "librtlsdr" in softwares_selected:
    if not os.path.exists(src_dir + FILE_librtlsdr):
        print("> Downloading " + FILE_librtlsdr + "...")
        urllib.request.urlretrieve("https://github.com/osmocom/rtl-sdr/archive/refs/tags/v" + VERSION_librtlsdr + ".tar.gz", src_dir + FILE_librtlsdr)

## libexif (custom) (version: git) (0.6.25+)
FILE_libexif = "libexif-master.zip"
DIR_libexif = "libexif-master"

if "libexif" in softwares_selected:
    if not os.path.exists(src_dir + FILE_libexif):
        print("> Downloading " + FILE_libexif + "...")
        urllib.request.urlretrieve("https://github.com/emericg/libexif/archive/master.zip", src_dir + FILE_libexif)

## taglib
VERSION_taglib = "2.3.2"
FILE_taglib = "taglib-" + VERSION_taglib + ".tar.gz"
DIR_taglib = "taglib-" + VERSION_taglib
DIR_taglib_utfcpp = DIR_taglib + "/3rdparty/utfcpp"

if "taglib" in softwares_selected:
    if not os.path.exists(src_dir + FILE_taglib):
        print("> Downloading " + FILE_taglib + "...")
        urllib.request.urlretrieve("https://github.com/taglib/taglib/releases/download/v" + VERSION_taglib + "/" + FILE_taglib, src_dir + FILE_taglib)

## minivideo (version: git) (0.15+)
FILE_minivideo = "minivideo-master.zip"
DIR_minivideo = "MiniVideo-master"

if "minivideo" in softwares_selected:
    if not os.path.exists(src_dir + FILE_minivideo):
        print("> Downloading " + FILE_minivideo + "...")
        urllib.request.urlretrieve("https://github.com/emericg/MiniVideo/archive/master.zip", src_dir + FILE_minivideo)

## libavif
VERSION_libavif = "1.4.2"
FILE_libavif = "libavif-" + VERSION_libavif + ".tar.gz"
DIR_libavif = "libavif-" + VERSION_libavif

if "libavif" in softwares_selected:
    if not os.path.exists(src_dir + FILE_libavif):
        print("> Downloading " + FILE_libavif + "...")
        urllib.request.urlretrieve("https://github.com/AOMediaCodec/libavif/archive/refs/tags/v" + VERSION_libavif + ".tar.gz", src_dir + FILE_libavif)

## libheif
VERSION_libheif = "1.23.7"
FILE_libheif = "libheif-" + VERSION_libheif + ".tar.gz"
DIR_libheif = "libheif-" + VERSION_libheif
## libde265
VERSION_libde265 = "1.1.3"
FILE_libde265 = "libde265-" + VERSION_libde265 + ".tar.gz"
DIR_libde265 = "libde265-" + VERSION_libde265

if "libheif" in softwares_selected:
    if not os.path.exists(src_dir + FILE_libde265):
        print("> Downloading " + FILE_libde265 + "...")
        urllib.request.urlretrieve("https://github.com/strukturag/libde265/releases/download/v" + VERSION_libde265 + "/" + FILE_libde265, src_dir + FILE_libde265)
    if not os.path.exists(src_dir + FILE_libheif):
        print("> Downloading " + FILE_libheif + "...")
        urllib.request.urlretrieve("https://github.com/strukturag/libheif/releases/download/v" + VERSION_libheif + "/" + FILE_libheif, src_dir + FILE_libheif)

## libjxl
VERSION_libjxl = "0.13.0"
FILE_libjxl = "libjxl-" + VERSION_libjxl + ".tar.gz"
DIR_libjxl = "libjxl-" + VERSION_libjxl
# libjxl source archives don't include its dependencies (they are git submodules)
DEPS_libjxl = [("brotli", "google/brotli", "db24a98aed38a16de78cc05ca15cdd8dc2a0d92d"),   # v1.2.1
               ("highway", "google/highway", "457c891775a7397bdb0376bb1031e6e027af1c48"), # 1.2.0
               ("skcms", "google/skcms", "96d9171c94b937a1b5f0293de7309ac16311b722")]     # 2025_09_16

if "libjxl" in softwares_selected:
    if not os.path.exists(src_dir + FILE_libjxl):
        print("> Downloading " + FILE_libjxl + "...")
        urllib.request.urlretrieve("https://github.com/libjxl/libjxl/archive/refs/tags/v" + VERSION_libjxl + ".tar.gz", src_dir + FILE_libjxl)
    for dep_dir, dep_repo, dep_commit in DEPS_libjxl:
        dep_file = dep_dir + "-" + dep_commit + ".tar.gz"
        if not os.path.exists(src_dir + dep_file):
            print("> Downloading " + dep_file + "...")
            urllib.request.urlretrieve("https://github.com/" + dep_repo + "/archive/" + dep_commit + ".tar.gz", src_dir + dep_file)

## BUILD SOFTWARES UTILS #######################################################

def fix_libavif_pkgconfig(prefix_dir):
    """
    @brief Remove the aom requirement from the libavif pkg-config file of an install prefix.
    @param prefix_dir: path of the install prefix holding libavif.
    @note libaom is built by libavif (AVIF_CODEC_AOM=LOCAL) and merged into libavif.a, so no aom.pc is installed.
    """
    avif_pc = prefix_dir + "lib/pkgconfig/libavif.pc"
    if os.path.exists(avif_pc):
        with open(avif_pc, encoding="utf-8") as f:
            avif_pc_lines = f.read().splitlines()
        avif_pc_fixed = []
        for line in avif_pc_lines:
            if line.startswith("Requires.private:"):
                requires = [r.strip() for r in line[len("Requires.private:"):].split(",") if r.strip()]
                requires = [r for r in requires if r.split()[0] != "aom"]
                line = "Requires.private: " + ", ".join(requires) if requires else "Requires.private:"
            avif_pc_fixed.append(line)
        if avif_pc_fixed != avif_pc_lines:
            print("> Fixing the aom requirement of " + avif_pc)
            with open(avif_pc, "w", encoding="utf-8") as f:
                f.write("\n".join(avif_pc_fixed) + "\n")

def fix_libheif_cmake_package(prefix_dir):
    """
    @brief Make the CMake package of a static libheif movable, and usable by static libheif users.
    @param prefix_dir: path of the install prefix holding libheif.
    @note The package links libde265 by absolute path: it's made relative to the package, so the install prefix can be moved.
    @note The package hands libheif's own build definitions to its users (LIBHEIF_EXPORTS would make them dllexport
          libheif's functions on Windows): a static libheif user needs LIBHEIF_STATIC_BUILD instead.
    """
    for heif_cmake in glob.glob(prefix_dir + "lib/cmake/libheif/*.cmake"):
        with open(heif_cmake, encoding="utf-8") as f:
            heif_cmake_content = f.read()
        heif_cmake_fixed = heif_cmake_content.replace(os.path.normpath(prefix_dir).replace("\\", "/") + "/", "${_IMPORT_PREFIX}/")
        heif_cmake_fixed = heif_cmake_fixed.replace('INTERFACE_COMPILE_DEFINITIONS "LIBHEIF_EXPORTS;HAVE_VISIBILITY"',
                                                    'INTERFACE_COMPILE_DEFINITIONS "LIBHEIF_STATIC_BUILD"')
        if heif_cmake_fixed != heif_cmake_content:
            print("> Fixing absolute paths and definitions of " + heif_cmake)
            with open(heif_cmake, "w", encoding="utf-8") as f:
                f.write(heif_cmake_fixed)

def write_libjxl_cmake_package(prefix_dir, version):
    """
    @brief Write a CMake package for the static libjxl of an install prefix, which libjxl doesn't provide (pkg-config files only).
    @param prefix_dir: path of the install prefix holding libjxl, its highway and brotli libraries.
    @param version: the libjxl version, checked by find_package(libjxl <version> CONFIG).
    @note Its targets are libjxl::jxl (with libjxl::jxl_cms), and libjxl::jxl_threads.
    @note The libraries are linked by path relative to the package, so the install prefix can be moved,
          and their static definitions (JXL_STATIC_DEFINE...) are given to their users, as their pkg-config files do with --static.
    """
    lib_dir = prefix_dir + "lib/"
    libraries = {}
    for name in ["jxl", "jxl_cms", "jxl_threads", "hwy", "brotlienc", "brotlidec", "brotlicommon"]:
        candidates = ["lib" + name + ".a", name + ".lib", name + "-static.lib", "lib" + name + "-static.a"]
        found = [c for c in candidates if os.path.exists(lib_dir + c)]
        if not found:
            raise RuntimeError("libjxl CMake package: no static " + name + " library in " + lib_dir)
        libraries[name] = "${_libjxl_prefix}/lib/" + found[0]

    package_dir = lib_dir + "cmake/libjxl/"
    os.makedirs(package_dir, exist_ok=True)
    print("> Writing the libjxl CMake package > " + package_dir)

    with open(package_dir + "libjxl-config.cmake", "w", encoding="utf-8") as f:
        f.write("""# libjxl """ + version + """ static libraries, written by contribs_builder.py

include(CMakeFindDependencyMacro)
find_dependency(Threads)

get_filename_component(_libjxl_prefix "${CMAKE_CURRENT_LIST_DIR}/../../.." ABSOLUTE)

if(NOT TARGET libjxl::jxl)
    add_library(libjxl::jxl_cms STATIC IMPORTED)
    set_target_properties(libjxl::jxl_cms PROPERTIES
        IMPORTED_LOCATION "LIB_jxl_cms"
        IMPORTED_LINK_INTERFACE_LANGUAGES "CXX"
        INTERFACE_INCLUDE_DIRECTORIES "${_libjxl_prefix}/include"
        INTERFACE_COMPILE_DEFINITIONS "JXL_CMS_STATIC_DEFINE"
        INTERFACE_LINK_LIBRARIES "$<$<NOT:$<PLATFORM_ID:Windows>>:m>")

    add_library(libjxl::jxl STATIC IMPORTED)
    set_target_properties(libjxl::jxl PROPERTIES
        IMPORTED_LOCATION "LIB_jxl"
        IMPORTED_LINK_INTERFACE_LANGUAGES "CXX"
        INTERFACE_INCLUDE_DIRECTORIES "${_libjxl_prefix}/include"
        INTERFACE_COMPILE_DEFINITIONS "JXL_STATIC_DEFINE;HWY_STATIC_DEFINE"
        INTERFACE_LINK_LIBRARIES "libjxl::jxl_cms;LIB_hwy;LIB_brotlienc;LIB_brotlidec;LIB_brotlicommon;$<$<NOT:$<PLATFORM_ID:Windows>>:m>")

    add_library(libjxl::jxl_threads STATIC IMPORTED)
    set_target_properties(libjxl::jxl_threads PROPERTIES
        IMPORTED_LOCATION "LIB_jxl_threads"
        IMPORTED_LINK_INTERFACE_LANGUAGES "CXX"
        INTERFACE_INCLUDE_DIRECTORIES "${_libjxl_prefix}/include"
        INTERFACE_COMPILE_DEFINITIONS "JXL_THREADS_STATIC_DEFINE"
        INTERFACE_LINK_LIBRARIES "Threads::Threads")
endif()

unset(_libjxl_prefix)
""".replace("LIB_jxl_cms", libraries["jxl_cms"]).replace("LIB_jxl_threads", libraries["jxl_threads"])
   .replace("LIB_jxl\"", libraries["jxl"] + "\"").replace("LIB_hwy", libraries["hwy"])
   .replace("LIB_brotlienc", libraries["brotlienc"]).replace("LIB_brotlidec", libraries["brotlidec"])
   .replace("LIB_brotlicommon", libraries["brotlicommon"]))

    with open(package_dir + "libjxl-config-version.cmake", "w", encoding="utf-8") as f:
        f.write("""# libjxl """ + version + """ static libraries, written by contribs_builder.py
# Compatible with any requested version up to this one (CMake's AnyNewerVersion)

set(PACKAGE_VERSION \"""" + version + """\")

if(PACKAGE_FIND_VERSION VERSION_GREATER PACKAGE_VERSION)
    set(PACKAGE_VERSION_COMPATIBLE FALSE)
else()
    set(PACKAGE_VERSION_COMPATIBLE TRUE)
    if(PACKAGE_FIND_VERSION VERSION_EQUAL PACKAGE_VERSION)
        set(PACKAGE_VERSION_EXACT TRUE)
    endif()
endif()
""")

def android_pkgconfig_cleanup(os_target, pkgconfig_dir):
    """
    @brief Remove the private link flags that don't apply to Android from the pkg-config files of a prefix.
    @param os_target: the target OS, nothing is done unless it's "android".
    @param pkgconfig_dir: path of the pkg-config directory to clean.
    @note Android has no libpthread (pthreads are part of libc), and the NDK links its own C++ runtime (libc++_shared)
    """
    if os_target != "android" or not os.path.isdir(pkgconfig_dir):
        return
    for name in os.listdir(pkgconfig_dir):
        if name.endswith(".pc"):
            with open(pkgconfig_dir + name, "r+", encoding="utf-8") as pc:
                lines = pc.read().split("\n")
                for i, line in enumerate(lines):
                    if line.startswith("Libs"):
                        lines[i] = " ".join(flag for flag in line.split(" ") if flag not in ["-lpthread", "-lc++", "-lstdc++"])
                pc.seek(0)
                pc.truncate()
                pc.write("\n".join(lines))

def cmake_build_codec(name, source_dir, configure_cmd, env, prefix_dir, build_dir, archs, arch_args=lambda arch: []):
    """
    @brief Configure, build and install a CMake image codec, once per architecture for multi-architecture Apple targets.
    @param name: the codec name, for the logs and its staging directories.
    @param source_dir: path of the codec source directory.
    @param configure_cmd: the CMake configure command, with its generator and arguments, without the source directory.
    @param env: the configure environment.
    @param prefix_dir: path of the install prefix.
    @param build_dir: path of the target build directory, holding the staging directories.
    @param archs: the architectures built separately, or an empty list to build the target's architectures at once.
    @param arch_args: a function giving the configure arguments of an architecture (None when built at once).
    Some codecs pick their SIMD code once, at configure time (libaom, libde265): a build can't hold several architectures.
    Each architecture is installed into its own staging directory (DESTDIR, same install prefix), then merged into the prefix:
    everything from the first architecture, the static libraries combined with lipo.
    """
    for arch in archs or [None]:
        codec_build_dir = source_dir + ("/build-" + arch if arch else "/build")
        os.makedirs(codec_build_dir, exist_ok=True)

        print("> Building " + name + (" (" + arch + ")" if arch else ""))
        arch_cmd = configure_cmd + (["-DCMAKE_OSX_ARCHITECTURES=" + arch] if arch else []) + arch_args(arch) + [".."]
        subprocess.check_call(arch_cmd, cwd=codec_build_dir, env=env)
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--config", BUILD_TYPE], cwd=codec_build_dir)

        install_env = None
        if arch:
            staging_dir = build_dir + name + "-staging-" + arch
            shutil.rmtree(staging_dir, ignore_errors=True)
            install_env = dict(os.environ, DESTDIR=staging_dir)
        subprocess.check_call(["cmake", "--install", ".", "--config", BUILD_TYPE] + INSTALL_STRIP, cwd=codec_build_dir, env=install_env)

    if archs:
        staging_dirs = [build_dir + name + "-staging-" + arch + prefix_dir for arch in archs]
        print("> Merging " + name + " architectures " + str(archs) + " > to directory > " + prefix_dir)
        shutil.copytree(staging_dirs[0], prefix_dir, symlinks=True, dirs_exist_ok=True)
        for lib_file in glob.glob(staging_dirs[0] + "lib/*.a"):
            lib_name = os.path.basename(lib_file)
            subprocess.check_call(["lipo", "-create"] + [d + "lib/" + lib_name for d in staging_dirs] + ["-output", prefix_dir + "lib/" + lib_name])

## BUILD SOFTWARES #############################################################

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

    ## CMAKE command selection
    CMAKE_cmd = ["cmake"]
    CMAKE_gen = "Ninja"
    build_shared = "ON"
    build_static = "OFF"

    if OS_HOST == "Linux":
        if OS_TARGET == "linux":
            if ARCH_TARGET == "x86_64":
                CMAKE_cmd = ["cmake"]
            elif ARCH_TARGET == "arm64":
                CMAKE_cmd = ["cmake"]
        if OS_TARGET == "windows":
            if ARCH_TARGET == "i686":
                CMAKE_cmd = ["i686-w64-mingw32-cmake"]
            else:
                CMAKE_cmd = ["x86_64-w64-mingw32-cmake"]

    if OS_HOST == "Darwin":
        if OS_TARGET == "macOS":
            if ARCH_TARGET == "unified":
                CMAKE_cmd = ["cmake", "-DCMAKE_OSX_ARCHITECTURES=x86_64;arm64"]
            elif ARCH_TARGET == "x86_64":
                CMAKE_cmd = ["cmake", "-DCMAKE_OSX_ARCHITECTURES=x86_64"]
            elif ARCH_TARGET == "arm64":
                CMAKE_cmd = ["cmake", "-DCMAKE_OSX_ARCHITECTURES=arm64"]
        if OS_TARGET == "iOS":
            CMAKE_gen = "Xcode"
            build_shared = "OFF"
            build_static = "ON"
            CMAKE_cmd = ["cmake", "-DCMAKE_SYSTEM_NAME=iOS", "-DCMAKE_OSX_DEPLOYMENT_TARGET=" + IOS_DEPLOYMENT_TARGET]
            if ARCH_TARGET == "simulator":
                CMAKE_cmd += ["-DCMAKE_OSX_SYSROOT=iphonesimulator", "-DCMAKE_OSX_ARCHITECTURES=arm64;x86_64"]
            else: # ARCH_TARGET == "arm64":
                CMAKE_cmd += ["-DCMAKE_OSX_SYSROOT=iphoneos", "-DCMAKE_OSX_ARCHITECTURES=arm64"]

    if OS_HOST == "Windows" and OS_TARGET == "windows":
        msvc_check_environment(ARCH_TARGET)

    if OS_TARGET == "android":
        if ARCH_TARGET == "x86":
            CMAKE_cmd = ["cmake", "-DCMAKE_TOOLCHAIN_FILE=" + ANDROID_NDK_ROOT + "/build/cmake/android.toolchain.cmake", "-DANDROID_ABI=x86", "-DANDROID_PLATFORM=android-" + ANDROID_API_LEVEL, "-DANDROID_STL=c++_shared"]
        elif ARCH_TARGET == "x86_64":
            CMAKE_cmd = ["cmake", "-DCMAKE_TOOLCHAIN_FILE=" + ANDROID_NDK_ROOT + "/build/cmake/android.toolchain.cmake", "-DANDROID_ABI=x86_64", "-DANDROID_PLATFORM=android-" + ANDROID_API_LEVEL, "-DANDROID_STL=c++_shared"]
        elif ARCH_TARGET == "armv7":
            CMAKE_cmd = ["cmake", "-DCMAKE_TOOLCHAIN_FILE=" + ANDROID_NDK_ROOT + "/build/cmake/android.toolchain.cmake", "-DANDROID_ABI=armeabi-v7a", "-DANDROID_PLATFORM=android-" + ANDROID_API_LEVEL, "-DANDROID_STL=c++_shared"]
        else: # ARCH_TARGET == "armv8":
            CMAKE_cmd = ["cmake", "-DCMAKE_TOOLCHAIN_FILE=" + ANDROID_NDK_ROOT + "/build/cmake/android.toolchain.cmake", "-DANDROID_ABI=arm64-v8a", "-DANDROID_PLATFORM=android-" + ANDROID_API_LEVEL, "-DANDROID_STL=c++_shared"]

    print("- CMAKE_cmd : " + str(CMAKE_cmd))
    #print("- CMAKE_qt_cmd : " + str(CMAKE_qt_cmd))
    print("")

    #### EXTRACT, BUILD & INSTALL ####

    ## mbedTLS
    if "mbedtls" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_mbedtls):
            zipMBTLS = tarfile.open(src_dir + FILE_mbedtls)
            zipMBTLS.extractall(build_dir)

        os.makedirs(build_dir + DIR_mbedtls + "/build", exist_ok=True)

        # mbedTLS has no DLL exports: static library only on Windows, and on iOS like every other library
        mbedtls_shared = "Off" if OS_TARGET in ["windows", "iOS"] else "On"

        print("> Building mbedTLS")
        subprocess.check_call(CMAKE_cmd + ["-G", CMAKE_gen, "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DUSE_SHARED_MBEDTLS_LIBRARY=" + mbedtls_shared,
                                           "-DMBEDTLS_FATAL_WARNINGS=Off", "-DUNSAFE_BUILD=Off", "-DENABLE_TESTING=Off", "-DENABLE_PROGRAMS=Off",
                                           "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir, ".."], cwd=build_dir + DIR_mbedtls + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--config", BUILD_TYPE], cwd=build_dir + DIR_mbedtls + "/build")
        subprocess.check_call(["cmake", "--install", ".", "--config", BUILD_TYPE] + INSTALL_STRIP, cwd=build_dir + DIR_mbedtls + "/build")

    ## libusb & libmtp & librtlsdr
    if {"libusb", "libmtp", "librtlsdr"} & set(softwares_selected):
        AUTOTOOLS_env, AUTOTOOLS_args = autotools_env(OS_TARGET, ARCH_TARGET, ANDROID_NDK_ROOT, ANDROID_API_LEVEL)

        if AUTOTOOLS_env is None:
            print("> Skipping libUSB & libMTP & libRtlSdr (no autotools build for target " + OS_TARGET + ")")
        else:
            if not os.path.isdir(build_dir + DIR_libusb):
                zipUSB = tarfile.open(src_dir + FILE_libusb)
                zipUSB.extractall(build_dir)

            libusb_args = ["--prefix=" + env_prefix_dir] + AUTOTOOLS_args
            if OS_TARGET == "android":
                libusb_args.append("--disable-udev")

            print("> Building libUSB")
            subprocess.check_call(["./configure"] + libusb_args, cwd=build_dir + DIR_libusb, env=AUTOTOOLS_env)
            subprocess.check_call(["make", "-j" + str(JOBS)], cwd=build_dir + DIR_libusb, env=AUTOTOOLS_env)
            subprocess.check_call(["make", "install" if DEBUG_SYMBOLS else "install-strip"], cwd=build_dir + DIR_libusb, env=AUTOTOOLS_env)

        if "libmtp" in softwares_selected:
            if AUTOTOOLS_env is None or OS_TARGET not in ["linux", "macOS"]:
                print("> Skipping libMTP (not supported on target " + OS_TARGET + ")")
            else:
                if not os.path.isdir(build_dir + DIR_libmtp):
                    zipMTP = tarfile.open(src_dir + FILE_libmtp)
                    zipMTP.extractall(build_dir)

                libmtp_env = AUTOTOOLS_env.copy()
                libmtp_env["PKG_CONFIG_PATH"] = env_prefix_dir + "lib/pkgconfig" + os.pathsep + libmtp_env.get("PKG_CONFIG_PATH", "")
                libmtp_args = ["--disable-mtpz", "--prefix=" + env_prefix_dir, "--with-udev=" + env_prefix_dir + "lib/udev"] + AUTOTOOLS_args

                print("> Building libMTP")
                subprocess.check_call(["./configure"] + libmtp_args, cwd=build_dir + DIR_libmtp, env=libmtp_env)
                subprocess.check_call(["make", "-j" + str(JOBS)], cwd=build_dir + DIR_libmtp, env=libmtp_env)
                subprocess.check_call(["make", "install" if DEBUG_SYMBOLS else "install-strip"], cwd=build_dir + DIR_libmtp, env=libmtp_env)

        if "librtlsdr" in softwares_selected:
            if AUTOTOOLS_env is None or OS_TARGET not in ["linux", "macOS"]:
                print("> Skipping libRtlSdr (not supported on target " + OS_TARGET + ")")
            else:
                if not os.path.isdir(build_dir + DIR_librtlsdr):
                    zipRTL = tarfile.open(src_dir + FILE_librtlsdr)
                    zipRTL.extractall(build_dir)

                os.makedirs(build_dir + DIR_librtlsdr + "/build", exist_ok=True)

                # pkg-config must only find the libUSB built above, never the host one
                librtlsdr_env = os.environ.copy()
                librtlsdr_env["PKG_CONFIG_LIBDIR"] = env_prefix_dir + "lib/pkgconfig"
                librtlsdr_env["PKG_CONFIG_PATH"] = ""
                # detach the DVB-T kernel driver when it holds the dongle (Linux kernels only)
                librtlsdr_detach = "ON" if OS_TARGET in ["linux", "android"] else "OFF"
                librtlsdr_args = ["-DDETACH_KERNEL_DRIVER=" + librtlsdr_detach, "-DINSTALL_UDEV_RULES=OFF"]

                print("> Building libRtlSdr")
                subprocess.check_call(CMAKE_cmd + ["-G", CMAKE_gen, "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE] + librtlsdr_args + ["-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir, ".."], cwd=build_dir + DIR_librtlsdr + "/build", env=librtlsdr_env)
                subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--config", BUILD_TYPE], cwd=build_dir + DIR_librtlsdr + "/build", env=librtlsdr_env)
                subprocess.check_call(["cmake", "--install", ".", "--config", BUILD_TYPE] + INSTALL_STRIP, cwd=build_dir + DIR_librtlsdr + "/build", env=librtlsdr_env)

    ## libexif
    if "libexif" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_libexif):
            zipEX = zipfile.ZipFile(src_dir + FILE_libexif)
            zipEX.extractall(build_dir)

        os.makedirs(build_dir + DIR_libexif + "/build", exist_ok=True)

        print("> Building libexif")
        subprocess.check_call(CMAKE_cmd + ["-G", CMAKE_gen, "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DBUILD_SHARED_LIBS:BOOL=" + build_shared, "-DBUILD_STATIC_LIBS:BOOL=" + build_static,
                                           "-DCMAKE_WINDOWS_EXPORT_ALL_SYMBOLS=TRUE", "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir, ".."], cwd=build_dir + DIR_libexif + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--config", BUILD_TYPE], cwd=build_dir + DIR_libexif + "/build")
        subprocess.check_call(["cmake", "--install", ".", "--config", BUILD_TYPE] + INSTALL_STRIP, cwd=build_dir + DIR_libexif + "/build")

    ## taglib
    if "taglib" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_taglib):
            tarfile.open(src_dir + FILE_taglib).extractall(build_dir)
        os.makedirs(build_dir + DIR_taglib + "/build", exist_ok=True)
        os.makedirs(build_dir + DIR_taglib_utfcpp + "/build", exist_ok=True)

        # utfcpp comes bundled with the taglib release archive
        print("> Building utfcpp")
        subprocess.check_call(CMAKE_cmd + ["-G", CMAKE_gen, "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DBUILD_SHARED_LIBS:BOOL=" + build_shared, "-DBUILD_STATIC_LIBS:BOOL=" + build_static,
                                           "-DCMAKE_WINDOWS_EXPORT_ALL_SYMBOLS=TRUE", "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir, ".."], cwd=build_dir + DIR_taglib_utfcpp + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--config", BUILD_TYPE], cwd=build_dir + DIR_taglib_utfcpp + "/build")
        subprocess.check_call(["cmake", "--install", ".", "--config", BUILD_TYPE] + INSTALL_STRIP, cwd=build_dir + DIR_taglib_utfcpp + "/build")

        print("> Building taglib")
        subprocess.check_call(CMAKE_cmd + ["-G", CMAKE_gen, "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DBUILD_SHARED_LIBS:BOOL=" + build_shared, "-DBUILD_STATIC_LIBS:BOOL=" + build_static, "-DCMAKE_WINDOWS_EXPORT_ALL_SYMBOLS=TRUE",
                                           "-Dutf8cpp_DIR=" + env_prefix_dir + "share/utf8cpp/cmake", "-Dutf8cpp_INCLUDE_DIR=" + env_prefix_dir + "include/utf8cpp", "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir, ".."], cwd=build_dir + DIR_taglib + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--config", BUILD_TYPE], cwd=build_dir + DIR_taglib + "/build")
        subprocess.check_call(["cmake", "--install", ".", "--config", BUILD_TYPE] + INSTALL_STRIP, cwd=build_dir + DIR_taglib + "/build")

    ## minivideo
    if "minivideo" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_minivideo):
            zipMV = zipfile.ZipFile(src_dir + FILE_minivideo)
            zipMV.extractall(build_dir)

        print("> Building minivideo")
        subprocess.check_call(CMAKE_cmd + ["-G", CMAKE_gen, "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DBUILD_SHARED_LIBS:BOOL=" + build_shared, "-DBUILD_STATIC_LIBS:BOOL=" + build_static,
                                           "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir, ".."], cwd=build_dir + DIR_minivideo + "/minivideo/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--config", BUILD_TYPE], cwd=build_dir + DIR_minivideo + "/minivideo/build")
        subprocess.check_call(["cmake", "--install", ".", "--config", BUILD_TYPE] + INSTALL_STRIP, cwd=build_dir + DIR_minivideo + "/minivideo/build")

    ## image codecs (libavif, libheif, libjxl)
    if {"libavif", "libheif", "libjxl"} & set(softwares_selected):
        # Static libraries, so they can be linked into static image format plugins (ex: in an application)
        codecs_args = ["-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DBUILD_SHARED_LIBS=OFF", "-DCMAKE_POSITION_INDEPENDENT_CODE=ON",
                       "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir, "-DCMAKE_INSTALL_LIBDIR=lib", "-DCMAKE_PREFIX_PATH=" + env_prefix_dir]
        if OS_TARGET == "android":
            # the NDK toolchain only searches its sysroot: add the install prefix
            codecs_args.append("-DCMAKE_FIND_ROOT_PATH=" + env_prefix_dir)

        # pkg-config must only find the libraries built here, never the host ones
        codecs_env = os.environ.copy()
        codecs_env["PKG_CONFIG_LIBDIR"] = env_prefix_dir + "lib/pkgconfig"
        codecs_env["PKG_CONFIG_PATH"] = ""

        # multi-architecture Apple targets get one build per architecture, merged with lipo
        codecs_archs = {("macOS", "unified"): ["x86_64", "arm64"], ("iOS", "simulator"): ["arm64", "x86_64"]}.get((OS_TARGET, ARCH_TARGET), [])

    ## libavif
    if "libavif" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_libavif):
            tarfile.open(src_dir + FILE_libavif).extractall(build_dir)

        def libavif_arch_args(arch):
            """
            @brief Get the libaom target CPU of an Apple architecture (libaom detects the host CPU otherwise).
            @param arch: the architecture being built, None for the target's one.
            @note No x86 assembly for the iOS simulator: NASM isn't supported by the Xcode generator.
            """
            if OS_TARGET not in ["macOS", "iOS"]:
                return []
            arch = arch or ARCH_TARGET
            if OS_TARGET == "iOS" and arch == "x86_64":
                return ["-DAOM_TARGET_CPU=generic"]
            return ["-DAOM_TARGET_CPU=" + arch]

        # libaom (AV1 decoder and encoder) is fetched by libavif (at the version it pins), and merged into libavif.a.
        # libavif only installs its CMake package for static builds in vcpkg mode (VCPKG_TARGET_TRIPLET set)
        cmake_build_codec("libavif", build_dir + DIR_libavif, CMAKE_cmd + ["-G", CMAKE_gen] + codecs_args + ["-DAVIF_CODEC_AOM=LOCAL", "-DAVIF_LIBYUV=OFF", "-DAVIF_LIBSHARPYUV=OFF",
                          "-DAVIF_ZLIBPNG=OFF", "-DAVIF_JPEG=OFF", "-DAVIF_BUILD_APPS=OFF", "-DAVIF_BUILD_TESTS=OFF", "-DVCPKG_TARGET_TRIPLET=static"],
                          codecs_env, env_prefix_dir, build_dir, codecs_archs, libavif_arch_args)

        fix_libavif_pkgconfig(env_prefix_dir)

    ## libheif
    if "libheif" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_libde265):
            tarfile.open(src_dir + FILE_libde265).extractall(build_dir)
        if not os.path.isdir(build_dir + DIR_libheif):
            tarfile.open(src_dir + FILE_libheif).extractall(build_dir)
        cmake_build_codec("libde265", build_dir + DIR_libde265, CMAKE_cmd + ["-G", CMAKE_gen] + codecs_args + ["-DENABLE_DECODER=OFF", "-DENABLE_ENCODER=OFF", "-DENABLE_SDL=OFF"],
                          codecs_env, env_prefix_dir, build_dir, codecs_archs)

        # HEVC decoding only (libde265): every other codec is explicitly disabled, so none gets picked from the host
        cmake_build_codec("libheif", build_dir + DIR_libheif, CMAKE_cmd + ["-G", CMAKE_gen] + codecs_args + ["-DENABLE_PLUGIN_LOADING=OFF", "-DWITH_LIBDE265=ON",
                          "-DWITH_X265=OFF", "-DWITH_X264=OFF", "-DWITH_OpenH264_DECODER=OFF", "-DWITH_AOM_DECODER=OFF", "-DWITH_AOM_ENCODER=OFF",
                          "-DWITH_DAV1D=OFF", "-DWITH_RAV1E=OFF", "-DWITH_SvtEnc=OFF", "-DWITH_JPEG_DECODER=OFF", "-DWITH_JPEG_ENCODER=OFF",
                          "-DWITH_OpenJPEG_DECODER=OFF", "-DWITH_OpenJPEG_ENCODER=OFF", "-DWITH_FFMPEG_DECODER=OFF", "-DWITH_LIBSHARPYUV=OFF",
                          "-DWITH_EXAMPLES=OFF", "-DWITH_GDK_PIXBUF=OFF", "-DBUILD_TESTING=OFF", "-DBUILD_DOCUMENTATION=OFF"],
                          codecs_env, env_prefix_dir, build_dir, codecs_archs)

        fix_libheif_cmake_package(env_prefix_dir)

    ## libjxl
    if "libjxl" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_libjxl):
            tarfile.open(src_dir + FILE_libjxl).extractall(build_dir)
            # each dependency archive extracts to '<dir>-<commit>/', moved over the empty submodule directory
            for dep_dir, dep_repo, dep_commit in DEPS_libjxl:
                third_party_dir = build_dir + DIR_libjxl + "/third_party/"
                tarfile.open(src_dir + dep_dir + "-" + dep_commit + ".tar.gz").extractall(third_party_dir)
                shutil.rmtree(third_party_dir + dep_dir, ignore_errors=True)
                os.rename(third_party_dir + dep_dir + "-" + dep_commit, third_party_dir + dep_dir)
        jxl_args = []
        if OS_TARGET == "iOS":
            # highway always builds its hwy_list_targets tool (never installed ), so we need a bundle identifier, and code signing disabled
            jxl_args = ["-DCMAKE_XCODE_ATTRIBUTE_PRODUCT_BUNDLE_IDENTIFIER=io.github.emericg.contribsbuilder.hwy", "-DCMAKE_XCODE_ATTRIBUTE_CODE_SIGNING_ALLOWED=NO"]

        cmake_build_codec("libjxl", build_dir + DIR_libjxl, CMAKE_cmd + ["-G", CMAKE_gen] + codecs_args + jxl_args + ["-DBUILD_TESTING=OFF", "-DJPEGXL_ENABLE_TOOLS=OFF",
                          "-DJPEGXL_ENABLE_DOXYGEN=OFF", "-DJPEGXL_ENABLE_MANPAGES=OFF", "-DJPEGXL_ENABLE_BENCHMARK=OFF",
                          "-DJPEGXL_ENABLE_EXAMPLES=OFF", "-DJPEGXL_ENABLE_JNI=OFF", "-DJPEGXL_ENABLE_SJPEG=OFF", "-DJPEGXL_ENABLE_OPENEXR=OFF",
                          "-DJPEGXL_ENABLE_SKCMS=ON", "-DJPEGXL_BUNDLE_LIBPNG=OFF", "-DJPEGXL_ENABLE_TCMALLOC=OFF"],
                          codecs_env, env_prefix_dir, build_dir, codecs_archs)

        write_libjxl_cmake_package(env_prefix_dir, VERSION_libjxl)

    android_pkgconfig_cleanup(OS_TARGET, env_prefix_dir + "lib/pkgconfig/")

    #### DEPLOY ####

    deploy_debug_symbols(OS_TARGET, env_prefix_dir, build_dir)

    if deploy:
        deploy_archive(contribs_dir + "/env/", OS_TARGET + "_" + ARCH_TARGET + "/usr", deploy_dir + "-".join(softwares_selected) + "_" + OS_TARGET + "_" + ARCH_TARGET)
