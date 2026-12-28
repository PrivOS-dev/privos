#!/usr/bin/env python3
"""Baut stage3/B-sources.txt (Name URL) fuer den Grafik/Hyprland-Stack und prueft, dass alle URLs erreichbar sind."""
import json, urllib.request, concurrent.futures as cf, sys
def get(url):
    r=urllib.request.Request(url,headers={'User-Agent':'curl/8'}); return urllib.request.urlopen(r,timeout=30).read()
def pypi(name):
    j=json.loads(get(f'https://pypi.org/pypi/{name}/json'))
    for u in j['urls']:
        if u['packagetype']=='sdist': return u['filename'],u['url']
def gh_latest(repo):
    j=json.loads(get(f'https://api.github.com/repos/{repo}/releases/latest')); return j['tag_name']
S=[]
def add(n,u): S.append((n,u))
gh='https://github.com'
add('cmake-4.5.1.tar.gz',f'{gh}/Kitware/CMake/releases/download/v4.5.1/cmake-4.5.1.tar.gz')
add('rust-1.100.1-x86_64-unknown-linux-gnu.tar.xz','https://static.rust-lang.org/dist/rust-1.100.1-x86_64-unknown-linux-gnu.tar.xz')
for p in ('mako','pyyaml','attrs'): add(*pypi(p))
add('cargo-c-0.10.28-x86_64-unknown-linux-musl.tar.gz',f'{gh}/lu-zero/cargo-c/releases/download/v0.10.28/cargo-c-x86_64-unknown-linux-musl.tar.gz')
# Stufe C (Qt-Shell): Quickshell-Stand wie auf dem Host (quickshell-git 0.3.2.r11.g9b0f339)
add('jemalloc-5.4.0.tar.bz2',f'{gh}/jemalloc/jemalloc/releases/download/5.4.0/jemalloc-5.4.0.tar.bz2')
add('Linux-PAM-1.7.4.tar.xz',f'{gh}/linux-pam/linux-pam/releases/download/v1.7.4/Linux-PAM-1.7.4.tar.xz')
add('pipewire-1.6.12.tar.gz','https://gitlab.freedesktop.org/pipewire/pipewire/-/archive/1.6.12/pipewire-1.6.12.tar.gz')
add('quickshell-9b0f339.tar.gz',f'{gh}/quickshell-mirror/quickshell/archive/9b0f339b19057f4731bf3b48293307d7ef241671.tar.gz')
add('CLI11-2.7.2-Source.tar.gz',f'{gh}/CLIUtils/CLI11/releases/download/v2.7.2/CLI11-2.7.2-Source.tar.gz')   # Quickshell command line parser (header only)
add('glslang-16.7.0.tar.gz',f'{gh}/KhronosGroup/glslang/archive/refs/tags/16.7.0.tar.gz')   # Hyprland braucht glslang (Shader -> SPIR-V)
add('hicolor-icon-theme-0.18.tar.xz','https://icon-theme.freedesktop.org/releases/hicolor-icon-theme-0.18.tar.xz')
add('libpng-1.6.59.tar.xz','https://download.sourceforge.net/libpng/libpng-1.6.59.tar.xz')
add('libjpeg-turbo-3.2.1.tar.gz',f'{gh}/libjpeg-turbo/libjpeg-turbo/releases/download/3.2.1/libjpeg-turbo-3.2.1.tar.gz')
add('libwebp-1.6.0.tar.gz','https://storage.googleapis.com/downloads.webmproject.org/releases/webp/libwebp-1.6.0.tar.gz')
add('freetype-2.15.0.tar.xz','https://download.savannah.gnu.org/releases/freetype/freetype-2.15.0.tar.xz')
add('harfbuzz-15.2.0.tar.xz',f'{gh}/harfbuzz/harfbuzz/releases/download/15.2.0/harfbuzz-15.2.0.tar.xz')
add('fontconfig-2.18.4.tar.gz','https://gitlab.freedesktop.org/fontconfig/fontconfig/-/archive/2.18.4/fontconfig-2.18.4.tar.gz')
add('glib-2.90.2.tar.xz','https://download.gnome.org/sources/glib/2.90/glib-2.90.2.tar.xz')
add('pixman-0.46.4.tar.gz','https://cairographics.org/releases/pixman-0.46.4.tar.gz')
add('cairo-1.18.6.tar.xz','https://cairographics.org/releases/cairo-1.18.6.tar.xz')
add('fribidi-1.0.18.tar.xz',f'{gh}/fribidi/fribidi/releases/download/v1.0.18/fribidi-1.0.18.tar.xz')
add('pango-1.58.3.tar.xz','https://download.gnome.org/sources/pango/1.58/pango-1.58.3.tar.xz')
add('lcms2-2.20.tar.gz',f'{gh}/mm2/Little-CMS/releases/download/lcms2.20/lcms2-2.20.tar.gz')
add('libxml2-2.15.4.tar.xz','https://download.gnome.org/sources/libxml2/2.15/libxml2-2.15.4.tar.xz')
add('libzip-1.11.4.tar.xz','https://libzip.org/download/libzip-1.11.4.tar.xz')
add('librsvg-2.63.4.tar.xz','https://download.gnome.org/sources/librsvg/2.63/librsvg-2.63.4.tar.xz')
add('iniparser-4.3.2.tar.gz',f'{gh}/ndevilla/iniparser/archive/refs/tags/v4.3.2.tar.gz')
add('libdrm-2.4.134.tar.xz','https://dri.freedesktop.org/libdrm/libdrm-2.4.134.tar.xz')
add('hwdata-0.412.tar.gz',f'{gh}/vcrhonek/hwdata/archive/refs/tags/v0.412.tar.gz')
add('wayland-1.26.0.tar.xz','https://gitlab.freedesktop.org/wayland/wayland/-/releases/1.26.0/downloads/wayland-1.26.0.tar.xz')
add('wayland-protocols-1.50.tar.xz','https://gitlab.freedesktop.org/wayland/wayland-protocols/-/releases/1.50/downloads/wayland-protocols-1.50.tar.xz')
add('xkeyboard-config-2.49.tar.gz','https://gitlab.freedesktop.org/xkeyboard-config/xkeyboard-config/-/archive/xkeyboard-config-2.49/xkeyboard-config-xkeyboard-config-2.49.tar.gz')
add('libxkbcommon-1.13.2.tar.gz',f'{gh}/xkbcommon/libxkbcommon/archive/refs/tags/xkbcommon-1.13.2.tar.gz')
add('libevdev-1.14.0.tar.xz','https://www.freedesktop.org/software/libevdev/libevdev-1.14.0.tar.xz')
add('mtdev-1.1.7.tar.bz2','https://bitmath.org/code/mtdev/mtdev-1.1.7.tar.bz2')
add('libinput-1.32.0.tar.gz','https://gitlab.freedesktop.org/libinput/libinput/-/archive/1.32.0/libinput-1.32.0.tar.gz')
add('seatd-0.9.3.tar.gz','https://git.sr.ht/~kennylevinsen/seatd/archive/0.9.3.tar.gz')
add('libdisplay-info-0.3.0.tar.xz','https://gitlab.freedesktop.org/emersion/libdisplay-info/-/releases/0.3.0/downloads/libdisplay-info-0.3.0.tar.xz')
add('llvm-project-23.1.5.src.tar.xz',f'{gh}/llvm/llvm-project/releases/download/llvmorg-23.1.5/llvm-project-23.1.5.src.tar.xz')
add('mesa-26.3.1.tar.xz','https://archive.mesa3d.org/mesa-26.3.1.tar.xz')
add('libei-1.6.0.tar.gz','https://gitlab.freedesktop.org/libinput/libei/-/archive/1.6.0/libei-1.6.0.tar.gz')
X='https://www.x.org/archive/individual'
add('xorgproto-2026.1.tar.xz',f'{X}/proto/xorgproto-2026.1.tar.xz')
add('xtrans-1.6.0.tar.xz',f'{X}/lib/xtrans-1.6.0.tar.xz')
add('libXau-1.0.12.tar.xz',f'{X}/lib/libXau-1.0.12.tar.xz')
add('libXdmcp-1.1.5.tar.xz',f'{X}/lib/libXdmcp-1.1.5.tar.xz')
add('xcb-proto-1.17.0.tar.xz',f'{X}/proto/xcb-proto-1.17.0.tar.xz')
add('libxcb-1.17.0.tar.xz',f'{X}/lib/libxcb-1.17.0.tar.xz')
add('libX11-1.8.14.tar.xz',f'{X}/lib/libX11-1.8.14.tar.xz')
add('libXrender-0.9.13.tar.xz',f'{X}/lib/libXrender-0.9.13.tar.xz')
add('libXfixes-6.0.2.tar.xz',f'{X}/lib/libXfixes-6.0.2.tar.xz')
add('libXcursor-1.2.3.tar.xz',f'{X}/lib/libXcursor-1.2.3.tar.xz')
add('libogg-1.3.6.tar.xz','https://downloads.xiph.org/releases/ogg/libogg-1.3.6.tar.xz')
add('libvorbis-1.3.7.tar.xz','https://downloads.xiph.org/releases/vorbis/libvorbis-1.3.7.tar.xz')
add('libcanberra-0.30.tar.xz','https://0pointer.de/lennart/projects/libcanberra/libcanberra-0.30.tar.xz')
add('abseil-cpp-20260817.0.tar.gz',f'{gh}/abseil/abseil-cpp/releases/download/20260817.0/abseil-cpp-20260817.0.tar.gz')
add('re2-2025-11-05.tar.gz',f'{gh}/google/re2/releases/download/2025-11-05/re2-2025-11-05.tar.gz')
add('muparser-2.3.5.tar.gz',f'{gh}/beltoforion/muparser/archive/refs/tags/v2.3.5.tar.gz')
add('tomlplusplus-3.5.1.tar.gz',f'{gh}/marzer/tomlplusplus/archive/refs/tags/v3.5.1.tar.gz')
add('pugixml-1.16.tar.gz',f'{gh}/zeux/pugixml/releases/download/v1.16/pugixml-1.16.tar.gz')
add('lua-5.5.1.tar.gz','https://www.lua.org/ftp/lua-5.5.1.tar.gz')
add('sdbus-cpp-2.4.0.tar.gz',f'{gh}/Kistler-Group/sdbus-cpp/archive/refs/tags/v2.4.0.tar.gz')
for r,v in (('hyprutils','0.14.4'),('hyprlang','0.6.8'),('hyprcursor','0.1.14'),('hyprgraphics','0.7.0'),('aquamarine','0.16.0'),('hyprwire','0.3.1'),('hyprtoolkit','0.8.0')):
    add(f'{r}-{v}.tar.gz',f'{gh}/hyprwm/{r}/archive/refs/tags/v{v}.tar.gz')
for r in ('hyprwayland-scanner','hyprland-protocols','hyprtoolkit-lua'):
    try: t=gh_latest('hyprwm/'+r); add(f'{r}-{t.lstrip("v")}.tar.gz',f'{gh}/hyprwm/{r}/archive/refs/tags/{t}.tar.gz')
    except Exception as e: print('# kein Release:',r,e,file=sys.stderr)
add('glaze-7.2.0.tar.gz',f'{gh}/stephenberry/glaze/archive/refs/tags/v7.2.0.tar.gz')
add('Hyprland-0.57.2.tar.gz',f'{gh}/hyprwm/Hyprland/releases/download/v0.57.2/source-v0.57.2.tar.gz')
Q='https://download.qt.io/official_releases/qt/6.12/6.12.1/submodules'
for m in ('qtbase','qtdeclarative','qtshadertools','qtsvg','qtwayland'): add(f'{m}-everywhere-src-6.12.1.tar.xz',f'{Q}/{m}-everywhere-src-6.12.1.tar.xz')
add('dejavu-fonts-ttf-2.37.tar.bz2',f'{gh}/dejavu-fonts/dejavu-fonts/releases/download/version_2_37/dejavu-fonts-ttf-2.37.tar.bz2')
add('JetBrainsMono-nerd-3.5.1.tar.xz',f'{gh}/ryanoasis/nerd-fonts/releases/download/v3.5.1/JetBrainsMono.tar.xz')
add('swaybg-1.2.2.tar.gz',f'{gh}/swaywm/swaybg/releases/download/v1.2.2/swaybg-1.2.2.tar.gz')
add('foot-1.28.0.tar.gz','https://codeberg.org/dnkl/foot/archive/1.28.0.tar.gz')
add('fcft-3.3.3.tar.gz','https://codeberg.org/dnkl/fcft/archive/3.3.3.tar.gz')
add('tllist-1.1.0.tar.gz','https://codeberg.org/dnkl/tllist/archive/1.1.0.tar.gz')
def chk(nu):
    n,u=nu
    try:
        r=urllib.request.Request(u,headers={'User-Agent':'curl/8'},method='HEAD'); c=urllib.request.urlopen(r,timeout=30).status
    except Exception as e: c=str(e)[:50]
    return n,u,c
with cf.ThreadPoolExecutor(12) as ex: res=list(ex.map(chk,S))
bad=[r for r in res if r[2]!=200]
with open('B-sources.txt','w') as f:
    for n,u,c in res: f.write(f'{n} {u}\n')
print(len(res),'Quellen,',len(bad),'nicht erreichbar')
for n,u,c in bad: print('  FEHLT:',n,c,u)
