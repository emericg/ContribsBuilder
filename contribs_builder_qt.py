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
print("> Qt contribs builder script")
print("> Make sure you consult ./contribs_builder_qt.py --help")
print("")

targets = ['linux', 'linux_x86_64', 'linux_arm64',
           'macos', 'macos_x86_64', 'macos_arm64',
           'msvc2022', 'msvc2022_arm64', 'msvc2026', 'msvc2026_arm64',
           'android_armv8', 'android_armv7', 'android_x86_64', 'android_x86',
           'ios', 'ios_simulator']

softwares = ['qtmqtt', 'qtconnectivity',
             'maplibre-plugin', 'maplibre-plugin-bin',
             'avif-plugin', 'heic-plugin', 'jpegxl-plugin']

print("> targets available:")
print(str(targets))
print("")
print("> softwares available:")
print(str(softwares))

## DEPENDENCIES ################################################################
# These software dependencies are needed for this script to run!

## Qt module(s) 
# qtwebsocket (for qtmqtt)

## linux:
# python3 cmake ninja libtool automake m4
# sudo apt-get install gcc g++ libxcb-cursor0 libxcb-cursor-dev libgl1-mesa-dev

## macOS:
# brew install python cmake automake ninja
# brew install libtool pkg-config
# xcode (15+)

## Windows:
# python3 (https://www.python.org/downloads/)
# cmake (https://cmake.org/download/)
# MSVC (2022+)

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
MSVC_GEN_VER = ""

JOBS = CPU_COUNT

DEBUG_SYMBOLS = False

## ARGUMENTS ###################################################################

parser = argparse.ArgumentParser(prog='contribs_builder_qt.py',
                                 description='',
                                 formatter_class=argparse.RawTextHelpFormatter)

parser.add_argument('-c', '--clean', help="clean everything and exit (downloaded files and all temporary directories)", action='store_true')
parser.add_argument('-r', '--rebuild', help="rebuild the contribs even if already built", action='store_true')
parser.add_argument('-i', '--install', help="install the built Qt modules and plugins into the Qt kit (see --qt-directory)", action='store_true')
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
        MSVC_GEN_VER = "Visual Studio 17 2022"
        TARGETS.append(["windows", "x86_64", "msvc2022_64"])
    if "msvc2022_arm64" in targets_selected:
        MSVC_GEN_VER = "Visual Studio 17 2022"
        TARGETS.append(["windows", "arm64", "msvc2022_arm64"])
    if "msvc2026" in targets_selected:
        MSVC_GEN_VER = "Visual Studio 18 2026"
        TARGETS.append(["windows", "x86_64", "msvc2026_64"])
    if "msvc2026_arm64" in targets_selected:
        MSVC_GEN_VER = "Visual Studio 18 2026"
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
            MSVC_GEN_VER = "Visual Studio 18 2026"
            TARGETS.append(["windows", "x86_64", "msvc2026_64"])
        else:
            MSVC_GEN_VER = "Visual Studio 17 2022" # DEFAULT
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

## QtMqtt (version: QT_VERSION)
NAME_qtmqtt = "QtMqtt"
FILE_qtmqtt = "qtmqtt-" + QT_VERSION + ".zip"
DIR_qtmqtt = "qtmqtt-" + QT_VERSION

if "qtmqtt" in softwares_selected:
    if not os.path.exists(src_dir + FILE_qtmqtt):
        print("> Downloading " + FILE_qtmqtt + "...")
        urllib.request.urlretrieve("https://github.com/qt/qtmqtt/archive/refs/tags/v" + QT_VERSION + ".zip", src_dir + FILE_qtmqtt)

## QtConnectivity with Android / Linux patches (version: QT_VERSION+patch)
for TARGET in TARGETS:
    if TARGET[0] == "android" or TARGET[0] == "linux":
        NAME_qtconnectivity = "QtConnectivity"
        FILE_qtconnectivity = "qtconnectivity-blescanfiltering_v1_" + QT_VERSION.replace('.', '') + ".zip"
        DIR_qtconnectivity = "qtconnectivity-blescanfiltering_v1_" + QT_VERSION.replace('.', '')

        if "qtconnectivity" in softwares_selected:
            if not os.path.exists(src_dir + FILE_qtconnectivity):
                print("> Downloading " + FILE_qtconnectivity + "...")
                urllib.request.urlretrieve("https://github.com/emericg/qtconnectivity/archive/refs/heads/blescanfiltering_v1_" + QT_VERSION.replace('.','') + ".zip", src_dir + FILE_qtconnectivity)

## maplibre-native-qt (version: git)
NAME_maplibre = "maplibre-native-qt"
DIR_maplibre = "maplibre-native-qt"
URL_maplibre = "https://github.com/maplibre/maplibre-native-qt.git"

if "maplibre-plugin" in softwares_selected:
    # core.longpaths: some submodule test files go past the Windows MAX_PATH limit
    if not os.path.exists(src_dir + DIR_maplibre):
        print("> Cloning " + NAME_maplibre + "...")
        subprocess.check_call(["git", "-c", "core.longpaths=true", "clone", "--recurse-submodules", URL_maplibre], cwd=src_dir)
    else:
        print("> Updating " + NAME_maplibre + "...")
        subprocess.check_call(["git", "-c", "core.longpaths=true", "submodule", "update", "--init", "--recursive"], cwd=src_dir + DIR_maplibre)

## maplibre-native-qt (version: BINARY)
DIR_maplibre_bin = ""
FILE_maplibre_bin = ""
MaplibreVersion = "3.0.0"
MaplibreQtVersion = "6.7.3"
URL_maplibre_bin = "https://emeric.io/CI/maplibre/"
#URL_maplibre_bin = "https://github.com/maplibre/maplibre-native-qt/releases/download/v" + MaplibreVersion + "/"

if "maplibre-plugin-bin" in softwares_selected:
    if "linux" in targets_selected: FILE_maplibre_bin ="maplibre-native-qt_v" + MaplibreVersion + "_Qt" + MaplibreQtVersion + "_Linux.tar.bz2"
    if "macos" in targets_selected: FILE_maplibre_bin = "maplibre-native-qt_v" + MaplibreVersion + "_Qt" + MaplibreQtVersion + "_macOS.tar.bz2"
    if "msvc2022" in targets_selected: FILE_maplibre_bin = "maplibre-native-qt_v" + MaplibreVersion + "_Qt" + MaplibreQtVersion + "_Windows.tar.bz2"

    if "android" in targets_selected: FILE_maplibre_bin = "maplibre-native-qt_v" + MaplibreVersion + "_Qt" + MaplibreQtVersion + "_Android.tar.bz2"
    if "ios" in targets_selected: FILE_maplibre_bin = "maplibre-native-qt_v" + MaplibreVersion + "_Qt" + MaplibreQtVersion + "_iOS.tar.bz2"

    URL_maplibre_bin = URL_maplibre_bin + FILE_maplibre_bin
    DIR_maplibre_bin = FILE_maplibre_bin[:-8] # remove ".tar.bz2" extension

    if not os.path.exists(src_dir + FILE_maplibre_bin):
        print("> Downloading " + URL_maplibre_bin + "...")
        urllib.request.urlretrieve(URL_maplibre_bin, src_dir + FILE_maplibre_bin)

## image format plugins
# their codecs (libavif, libheif, libjxl) must be built first by contribs_builder.py, for the same targets, in the same contribs directory (env/<os>_<arch>/usr/)
softwares_imgplugins = ["avif-plugin", "heic-plugin", "jpegxl-plugin"]

## avif-plugin (custom) (version: 0.10.9)
VERSION_avifplugin = "master"
FILE_avifplugin = "qt-avif-image-plugin-" + VERSION_avifplugin + ".tar.gz"
DIR_avifplugin = "qt-avif-image-plugin-" + VERSION_avifplugin

if "avif-plugin" in softwares_selected:
    if not os.path.exists(src_dir + FILE_avifplugin):
        print("> Downloading " + FILE_avifplugin + "...")
        urllib.request.urlretrieve("https://github.com/emericg/qt-avif-image-plugin/archive/" + VERSION_avifplugin + ".tar.gz", src_dir + FILE_avifplugin)

## heic-plugin (custom) (version: 0.7.4)
VERSION_heicplugin = "main"
FILE_heicplugin = "qt-heic-image-plugin-" + VERSION_heicplugin + ".tar.gz"
DIR_heicplugin = "qt-heic-image-plugin-" + VERSION_heicplugin

if "heic-plugin" in softwares_selected:
    if not os.path.exists(src_dir + FILE_heicplugin):
        print("> Downloading " + FILE_heicplugin + "...")
        urllib.request.urlretrieve("https://github.com/emericg/qt-heic-image-plugin/archive/" + VERSION_heicplugin + ".tar.gz", src_dir + FILE_heicplugin)

## jpegxl-plugin (custom) (version: 0.9.2)
VERSION_jpegxlplugin = "main"
FILE_jpegxlplugin = "qt-jpegxl-image-plugin-" + VERSION_jpegxlplugin + ".tar.gz"
DIR_jpegxlplugin = "qt-jpegxl-image-plugin-" + VERSION_jpegxlplugin

if "jpegxl-plugin" in softwares_selected:
    if not os.path.exists(src_dir + FILE_jpegxlplugin):
        print("> Downloading " + FILE_jpegxlplugin + "...")
        urllib.request.urlretrieve("https://github.com/emericg/qt-jpegxl-image-plugin/archive/" + VERSION_jpegxlplugin + ".tar.gz", src_dir + FILE_jpegxlplugin)

## BUILD SOFTWARES #############################################################

for TARGET in TARGETS:

    ## PREPARE environment
    OS_TARGET = TARGET[0]
    ARCH_TARGET = TARGET[1]
    QT_TARGET = TARGET[2]

    build_dir = contribs_dir + "/build/" + OS_TARGET + "_" + ARCH_TARGET + "/"
    env_dir = contribs_dir + "/env/qt/"
    env_prefix_dir = env_dir + QT_VERSION + "/" + QT_TARGET + "/"
    qt6_dir = QT_DIRECTORY + "/" + QT_VERSION + "/" + QT_TARGET + "/"
    qt6_bin_dir = QT_DIRECTORY + "/" + QT_VERSION + "/" + QT_TARGET + "/bin/"

    os.makedirs(build_dir, exist_ok=True)
    os.makedirs(env_prefix_dir, exist_ok=True)

    print("> TARGET : " + str(TARGET))
    print("- build_dir : " + build_dir)
    print("- env_dir : " + env_dir)
    print("- env_prefix_dir : " + env_prefix_dir)
    print("- qt6_dir : " + qt6_dir)
    print("- qt6_bin_dir : " + qt6_bin_dir)

    ## PREPARE Qt modules build
    if OS_HOST == "Windows":
        QT_CONF_MODULE_cmd = qt6_bin_dir + "qt-configure-module.bat"
        CMAKE_qt_cmd = [qt6_bin_dir + "qt-cmake.bat"]
        #VCVARS_cwd = "C:/Program Files (x86)/Microsoft Visual Studio/2022/Community/VC/Auxiliary/Build/"
        #VCVARS_cmd = VCVARS_cwd + "vcvarsall.bat"
        #subprocess.check_call([VCVARS_cmd, "x86_amd64"], cwd=VCVARS_cwd)
    else:
        QT_CONF_MODULE_cmd = qt6_bin_dir + "qt-configure-module"
        CMAKE_qt_cmd = [qt6_bin_dir + "qt-cmake"]
        # Qt kits built on a Windows host (ex: android_armv7) ship their shell scripts without exec bits,
        # and with Windows separators in their relative paths (ex: "$script_dir_path/..\lib\cmake\Qt6")
        for kit_file in glob.glob(qt6_dir + "bin/*") + glob.glob(qt6_dir + "libexec/*"):
            if not os.path.isfile(kit_file) or os.path.islink(kit_file): continue
            with open(kit_file, "rb") as f:
                if f.read(2) != b"#!": continue
                kit_script = b"#!" + f.read()
            kit_script_fixed = re.sub(rb'\.\.\\[^"\s]*', lambda m: m.group(0).replace(b"\\", b"/"), kit_script)
            if kit_script_fixed != kit_script:
                print("> Fixing path separators of " + kit_file)
                with open(kit_file, "wb") as f:
                    f.write(kit_script_fixed)
            kit_file_mode = os.stat(kit_file).st_mode
            if not kit_file_mode & 0o111:
                print("> Fixing exec permission of " + kit_file)
                os.chmod(kit_file, kit_file_mode | 0o111)
        if OS_TARGET == "android" or OS_TARGET == "iOS":
            # HACK # GitHub CI + aqt + Qt cross compilation
            if (OS_HOST == "Linux"): os.environ["QT_HOST_PATH"] = str(QT_DIRECTORY + "/" + QT_VERSION + "/gcc_64/")
            if (OS_HOST == "Darwin"): os.environ["QT_HOST_PATH"] = str(QT_DIRECTORY + "/" + QT_VERSION + "/macos/")
        if OS_TARGET == "android":
            # HACK # env variables?
            os.environ["ANDROID_SDK_ROOT"] = str(ANDROID_SDK_ROOT)
            os.environ["ANDROID_NDK_ROOT"] = str(ANDROID_NDK_ROOT)

    # Explicit install prefix: without it, Qt modules default to the install prefix of the machine
    # that built the Qt kit, unusable on another host (ex: android_armv7 kits are built on Windows)
    QT_CONF_MODULE_args = ["--", "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir.replace("\\", "/")]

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

    if OS_HOST == "Windows":
        CMAKE_gen = MSVC_GEN_VER
        if ARCH_TARGET == "armv7":
            CMAKE_cmd = ["cmake", "-A", "ARM"]
        elif ARCH_TARGET == "armv8" or ARCH_TARGET == "arm64":
            CMAKE_cmd = ["cmake", "-A", "ARM64"]
        elif ARCH_TARGET == "x86":
            CMAKE_cmd = ["cmake", "-A", "Win32"]
        else: # ARCH_TARGET == "x86_64":
            CMAKE_cmd = ["cmake", "-A", "x64"]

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
    print("- CMAKE_qt_cmd : " + str(CMAKE_qt_cmd))
    print("")

    #### EXTRACT, BUILD & INSTALL ####

    ## QtMqtt
    if "qtmqtt" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_qtmqtt):
            zipQtM = zipfile.ZipFile(src_dir + FILE_qtmqtt)
            zipQtM.extractall(build_dir)

        os.makedirs(build_dir + DIR_qtmqtt + "/build", exist_ok=True)

        print("> Building QtMqtt")
        subprocess.check_call([QT_CONF_MODULE_cmd, ".."] + QT_CONF_MODULE_args, cwd=build_dir + DIR_qtmqtt + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--target", "all"], cwd=build_dir + DIR_qtmqtt + "/build")
        subprocess.check_call(["cmake", "--install", ".", "--prefix", env_prefix_dir] + INSTALL_STRIP, cwd=build_dir + DIR_qtmqtt + "/build")

    ## QtConnectivity (patched)
    if "qtconnectivity" in softwares_selected:
        if OS_TARGET == "android"or OS_TARGET == "linux":
            if not os.path.isdir(build_dir + DIR_qtconnectivity):
                zipQtC = zipfile.ZipFile(src_dir + FILE_qtconnectivity)
                zipQtC.extractall(build_dir)

            os.makedirs(build_dir + DIR_qtconnectivity + "/build", exist_ok=True)

            print("> Building QtConnectivity")
            # QT_ALLOW_DOWNLOAD lets Qt's offline Gradle check fetch the pinned Android Gradle Plugin
            # (Qt 6.12 pins AGP 9.2.1, not present in older Gradle caches) and cache it for later builds.
            subprocess.check_call([QT_CONF_MODULE_cmd, ".."] + QT_CONF_MODULE_args + ["-DQT_ALLOW_DOWNLOAD=ON"], cwd=build_dir + DIR_qtconnectivity + "/build")
            subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS), "--target", "all"], cwd=build_dir + DIR_qtconnectivity + "/build")
            subprocess.check_call(["cmake", "--install", ".", "--prefix", env_prefix_dir] + INSTALL_STRIP, cwd=build_dir + DIR_qtconnectivity + "/build")

    ## maplibre-native-qt (build)
    if "maplibre-plugin" in softwares_selected:
        os.makedirs(build_dir + DIR_maplibre + "/build", exist_ok=True)
        os.makedirs(build_dir + DIR_maplibre + "/install", exist_ok=True)

        pathToQtInstall = qt6_dir
        #pathToQtInstall = build_dir + DIR_maplibre + "/install" # test

        # Graphics backend, matching the Qt Quick default RHI backend (except Windows, where it's Direct3D)
        if OS_TARGET == "macOS" or OS_TARGET == "iOS":
            maplibre_backend = "-DMLN_WITH_METAL=ON"
        else:
            maplibre_backend = "-DMLN_WITH_OPENGL=ON"

        print("> Building maplibre-native-qt")
        subprocess.check_call(CMAKE_qt_cmd + [src_dir + DIR_maplibre, "-GNinja", "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, maplibre_backend, "-DMLN_QT_WITH_WIDGETS=OFF", "-DMLN_QT_WITH_INTERNAL_ICU=ON", "-DCMAKE_INSTALL_PREFIX=" + pathToQtInstall], cwd=build_dir + DIR_maplibre + "/build")
        subprocess.check_call(["ninja", "-j" + str(JOBS)], cwd=build_dir + DIR_maplibre + "/build")
        subprocess.check_call(["cmake", "--install", ".", "--prefix", env_prefix_dir] + INSTALL_STRIP, cwd=build_dir + DIR_maplibre + "/build")

    ## maplibre-native-qt (install)
    if "maplibre-plugin-bin" in softwares_selected:

        pathToQtInstall = env_prefix_dir
        #pathToQtInstall = build_dir + DIR_maplibre_bin + "/install" # test

        if not os.path.isdir(build_dir + DIR_maplibre_bin):
            print("> Extracting maplibre-plugin-bin > to directory > " + build_dir)
            tarMLQt = tarfile.open(src_dir + FILE_maplibre_bin)
            tarMLQt.extractall(build_dir)

        if os.path.isdir(build_dir + DIR_maplibre_bin):
            #if "linux" in targets_selected: # lib64 dir hack
            #    shutil.copytree(build_dir + DIR_maplibre_bin + "/lib64", build_dir + DIR_maplibre_bin + "/lib")

            print("> Installing maplibre-plugin-bin > to directory > " + pathToQtInstall)
            shutil.copytree(build_dir + DIR_maplibre_bin, pathToQtInstall, symlinks=True, dirs_exist_ok=True)
            shutil.rmtree(build_dir + DIR_maplibre_bin)

    ## image format plugins
    if set(softwares_imgplugins) & set(softwares_selected):
        # The plugins link the static codecs built by contribs_builder.py (QT_IMAGEPLUGIN_DEPS=CONTRIBS: never the host ones),
        # and install into plugins/imageformats/, with the same relative runpath as the Qt image format plugins
        codecs_prefix_dir = contribs_dir + "/env/" + OS_TARGET + "_" + ARCH_TARGET + "/usr/"
        imgplugin_args = ["-G", "Ninja", "-DCMAKE_BUILD_TYPE=" + BUILD_TYPE, "-DQT_IMAGEPLUGIN_DEPS=CONTRIBS",
                          "-DQT_IMAGEPLUGIN_CONTRIBS_DIR=" + contribs_dir.replace("\\", "/"), "-DCMAKE_INSTALL_PREFIX=" + env_prefix_dir]
        if OS_TARGET == "linux":
            imgplugin_args.append("-DCMAKE_INSTALL_RPATH=$ORIGIN/../../lib")
        if OS_TARGET == "macOS":
            imgplugin_args.append("-DCMAKE_INSTALL_RPATH=@loader_path/../../lib")
        if OS_TARGET == "android":
            # the NDK toolchain only searches its sysroot: add the codecs install prefix
            imgplugin_args.append("-DCMAKE_FIND_ROOT_PATH=" + codecs_prefix_dir)

    ## avif-plugin
    if "avif-plugin" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_avifplugin):
            tarfile.open(src_dir + FILE_avifplugin).extractall(build_dir)
        os.makedirs(build_dir + DIR_avifplugin + "/build", exist_ok=True)

        print("> Building avif-plugin")
        subprocess.check_call(CMAKE_qt_cmd + [".."] + imgplugin_args, cwd=build_dir + DIR_avifplugin + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS)], cwd=build_dir + DIR_avifplugin + "/build")
        subprocess.check_call(["cmake", "--install", "."] + INSTALL_STRIP, cwd=build_dir + DIR_avifplugin + "/build")

    ## heic-plugin
    if "heic-plugin" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_heicplugin):
            tarfile.open(src_dir + FILE_heicplugin).extractall(build_dir)
        os.makedirs(build_dir + DIR_heicplugin + "/build", exist_ok=True)

        print("> Building heic-plugin")
        subprocess.check_call(CMAKE_qt_cmd + [".."] + imgplugin_args, cwd=build_dir + DIR_heicplugin + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS)], cwd=build_dir + DIR_heicplugin + "/build")
        subprocess.check_call(["cmake", "--install", "."] + INSTALL_STRIP, cwd=build_dir + DIR_heicplugin + "/build")

    ## jpegxl-plugin
    if "jpegxl-plugin" in softwares_selected:
        if not os.path.isdir(build_dir + DIR_jpegxlplugin):
            tarfile.open(src_dir + FILE_jpegxlplugin).extractall(build_dir)
        os.makedirs(build_dir + DIR_jpegxlplugin + "/build", exist_ok=True)

        print("> Building jpegxl-plugin")
        subprocess.check_call(CMAKE_qt_cmd + [".."] + imgplugin_args, cwd=build_dir + DIR_jpegxlplugin + "/build")
        subprocess.check_call(["cmake", "--build", ".", "--parallel", str(JOBS)], cwd=build_dir + DIR_jpegxlplugin + "/build")
        subprocess.check_call(["cmake", "--install", "."] + INSTALL_STRIP, cwd=build_dir + DIR_jpegxlplugin + "/build")

    #### INSTALL & DEPLOY ####

    deploy_debug_symbols(OS_TARGET, env_prefix_dir, build_dir)

    if install:
        print("> Installing " + env_prefix_dir + " > to directory > " + qt6_dir)
        shutil.copytree(env_prefix_dir, qt6_dir, symlinks=True, dirs_exist_ok=True)

    if deploy:
        deploy_archive(env_dir, QT_VERSION + "/" + QT_TARGET, deploy_dir + "-".join(softwares_selected) + "_" + OS_TARGET + "_" + ARCH_TARGET + "_qt" + QT_VERSION)
