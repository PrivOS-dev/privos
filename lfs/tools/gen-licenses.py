#!/usr/bin/env python3
"""Writes docs/THIRD-PARTY.md: every program and library that PrivOS is built from, its version (from the file names in
lfs/rootfs/sources), and the licence the upstream project declares.

    python3 -I tools/gen-licenses.py            (from the project folder; writes ../docs/THIRD-PARTY.md)
    python3 -I tools/gen-licenses.py --check    only checks that every source archive is covered, exit status 1 when not

The licences are those that the projects themselves state (SPDX names). The text that counts is in the source package of each one:
the `sources/` folder of a release (tools/release.py dist) holds them all."""
import os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SRC = os.path.join(ROOT, 'rootfs', 'sources')
OUT = os.path.join(os.path.dirname(ROOT), 'docs', 'THIRD-PARTY.md')

G3, G2, L21, L3 = 'GPL-3.0-or-later', 'GPL-2.0-or-later', 'LGPL-2.1-or-later', 'LGPL-3.0-or-later'
QT = 'LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only'
BUILD, TEST = 'build', 'test'

# (name shown, file name prefix, licence, flag): flag '' = it is in the image, 'build' = only used to build it, 'test' = only for test suites
PACKAGES = [
    # ---- the base system (Linux From Scratch)
    ('Linux kernel', 'linux-7', 'GPL-2.0-only WITH Linux-syscall-note', ''),
    ('glibc', 'glibc-2', 'LGPL-2.1-or-later', ''),
    ('gcc', 'gcc-', 'GPL-3.0-or-later WITH GCC-exception-3.1', ''),
    ('binutils', 'binutils-', G3, ''),
    ('gmp', 'gmp-', 'LGPL-3.0-or-later OR GPL-2.0-or-later', ''),
    ('mpfr', 'mpfr-', L3, ''),
    ('mpc', 'mpc-', L3, ''),
    ('acl', 'acl-', 'GPL-2.0-or-later (tools), LGPL-2.1-or-later (library)', ''),
    ('attr', 'attr-', 'GPL-2.0-or-later (tools), LGPL-2.1-or-later (library)', ''),
    ('autoconf', 'autoconf-', 'GPL-3.0-or-later WITH Autoconf-exception-3.0', ''),
    ('automake', 'automake-', G2, ''),
    ('bash', 'bash-', G3, ''),
    ('bc', 'bc-', 'BSD-2-Clause', ''),
    ('bison', 'bison-', G3, ''),
    ('bzip2', 'bzip2-1.0.8.tar', 'bzip2-1.0.6', ''),
    ('coreutils', 'coreutils-9.11.tar', G3, ''),
    ('dbus', 'dbus-', 'AFL-2.1 OR GPL-2.0-or-later', ''),
    ('diffutils', 'diffutils-', G3, ''),
    ('e2fsprogs', 'e2fsprogs-', 'GPL-2.0-only (programs), LGPL-2.0-only (libext2fs), BSD-3-Clause (libuuid)', ''),
    ('elfutils', 'elfutils-', 'GPL-3.0-or-later (tools), GPL-2.0-or-later OR LGPL-3.0-or-later (libraries)', ''),
    ('expat', 'expat-', 'MIT', ''),
    ('file', 'file-', 'BSD-2-Clause', ''),
    ('findutils', 'findutils-', G3, ''),
    ('flex', 'flex-', 'BSD-style (flex licence)', ''),
    ('flit-core', 'flit_core-', 'BSD-3-Clause', BUILD),
    ('gawk', 'gawk-', G3, ''),
    ('gdbm', 'gdbm-', G3, ''),
    ('gettext', 'gettext-', 'GPL-3.0-or-later (tools), LGPL-2.1-or-later (libraries)', ''),
    ('gperf', 'gperf-', G3, ''),
    ('grep', 'grep-', G3, ''),
    ('groff', 'groff-', G3, ''),
    ('GRUB', 'grub-', G3, ''),
    ('gzip', 'gzip-', G3, ''),
    ('iana-etc', 'iana-etc-', 'MIT (data: IANA)', ''),
    ('inetutils', 'inetutils-', G3, ''),
    ('iproute2', 'iproute2-', G2, ''),
    ('Jinja2', 'jinja2-', 'BSD-3-Clause', BUILD),
    ('kbd', 'kbd-2.10.0.tar', G2, ''),
    ('kmod', 'kmod-', 'LGPL-2.1-or-later (library), GPL-2.0-or-later (tools)', ''),
    ('less', 'less-', 'GPL-3.0-or-later OR the less licence (BSD-style)', ''),
    ('libcap', 'libcap-', 'BSD-3-Clause OR GPL-2.0-only', ''),
    ('libffi', 'libffi-', 'MIT', ''),
    ('libpipeline', 'libpipeline-', G3, ''),
    ('libtool', 'libtool-', 'GPL-2.0-or-later (tool), LGPL-2.1-or-later (library)', ''),
    ('libxcrypt', 'libxcrypt-', L21, ''),
    ('lz4', 'lz4-', 'BSD-2-Clause (library), GPL-2.0-or-later (programs)', ''),
    ('m4', 'm4-', G3, ''),
    ('make', 'make-', G3, ''),
    ('man-db', 'man-db-', G2, ''),
    ('man-pages', 'man-pages-', 'various (Linux-man-pages-copyleft and others, see the page headers)', ''),
    ('Mako', 'mako-', 'MIT', BUILD),
    ('MarkupSafe', 'markupsafe-', 'BSD-3-Clause', BUILD),
    ('meson', 'meson-', 'Apache-2.0', BUILD),
    ('mpdecimal', 'mpdecimal-', 'BSD-2-Clause', ''),
    ('ncurses', 'ncurses-', 'MIT-style (X11)', ''),
    ('ninja', 'ninja-', 'Apache-2.0', BUILD),
    ('OpenSSL', 'openssl-', 'Apache-2.0', ''),
    ('packaging', 'packaging-', 'Apache-2.0 OR BSD-2-Clause', BUILD),
    ('patch', 'patch-', G3, ''),
    ('Perl', 'perl-', 'Artistic-1.0-Perl OR GPL-1.0-or-later', ''),
    ('pkgconf', 'pkgconf-', 'ISC', ''),
    ('PCRE2', 'pcre2-', 'BSD-3-Clause', ''),
    ('procps-ng', 'procps-ng-', 'GPL-2.0-or-later (programs), LGPL-2.1-or-later (library)', ''),
    ('psmisc', 'psmisc-', G2, ''),
    ('Python', 'Python-3.14.7.tar', 'PSF-2.0', ''),
    ('readline', 'readline-', G3, ''),
    ('sed', 'sed-', G3, ''),
    ('setuptools', 'setuptools-', 'MIT', BUILD),
    ('shadow', 'shadow-', 'BSD-3-Clause (see the source for the parts under GPL-2.0-or-later)', ''),
    ('SQLite', 'sqlite-autoconf-', 'public domain', ''),
    ('sysklogd', 'sysklogd-', 'BSD-3-Clause', ''),
    ('systemd', 'systemd-261', 'LGPL-2.1-or-later (GPL-2.0-or-later for udev and some tools)', ''),
    ('udev rules (LFS)', 'udev-lfs-', 'see the source', ''),
    ('SysVinit', 'sysvinit-3.14.tar', G2, ''),
    ('tar', 'tar-1.35.tar', G3, ''),
    ('texinfo', 'texinfo-', G3, ''),
    ('tzdata', 'tzdata', 'public domain', ''),
    ('util-linux', 'util-linux-', 'GPL-2.0-or-later (programs), LGPL-2.1-or-later (libraries), some BSD-3-Clause', ''),
    ('Vim', 'vim-', 'Vim', ''),
    ('wheel', 'wheel-', 'MIT', BUILD),
    ('xz', 'xz-', '0BSD (liblzma), GPL-2.0-or-later (tools and scripts)', ''),
    ('zlib', 'zlib-', 'Zlib', ''),
    ('zstd', 'zstd-', 'BSD-3-Clause OR GPL-2.0-only', ''),
    ('Linux-PAM', 'Linux-PAM-', 'BSD-3-Clause OR GPL-2.0-or-later', ''),
    ('Tcl', 'tcl8.6', 'TCL (BSD-style)', TEST),
    ('Expect', 'expect5', 'public domain', TEST),
    ('DejaGnu', 'dejagnu-', G3, TEST),
    # ---- network, Tor, firewall
    ('Tor', 'tor-0.4.9.18.tar.gz', 'BSD-3-Clause', ''),
    ('libevent', 'libevent-', 'BSD-3-Clause', ''),
    ('libmnl', 'libmnl-', L21, ''),
    ('libnftnl', 'libnftnl-', G2, ''),
    ('nftables', 'nftables-', 'GPL-2.0-only', ''),
    ('curl', 'curl-', 'curl (MIT-style)', ''),
    ('CA certificates (Mozilla bundle)', 'cacert.pem', 'MPL-2.0', ''),
    ('OpenSSH', 'openssh-', 'BSD-style (SSH-OpenSSH)', ''),
    ('wget', 'wget-', G3, ''),
    ('iwd (Wi-Fi)', 'iwd-', L21, ''),
    ('ell (library of iwd)', 'ell-', L21, ''),
    # ---- graphics, fonts, desktop libraries
    ('CMake', 'cmake-', 'BSD-3-Clause', ''),
    ('Rust (compiler, build only)', 'rust-1.', 'MIT OR Apache-2.0', BUILD),
    ('rust-bindgen', 'rust-bindgen-', 'BSD-3-Clause; its 48 crates (sources/crates-bindgen.tar): MIT, Apache-2.0, ISC or Unlicense, some with Unicode-3.0', BUILD),
    ('cbindgen (the finished program of the project)', 'cbindgen-', 'MPL-2.0', BUILD),
    ('SPIRV-Headers', 'SPIRV-Headers-', 'MIT', BUILD),
    ('SPIRV-Tools', 'SPIRV-Tools-', 'Apache-2.0', BUILD),
    ('SPIRV-LLVM-Translator', 'SPIRV-LLVM-Translator-', 'NCSA', BUILD),
    ('Vulkan-Headers', 'Vulkan-Headers-', 'Apache-2.0 OR MIT', BUILD),
    ('Vulkan-Loader', 'Vulkan-Loader-', 'Apache-2.0', ''),
    ('cargo-c', 'cargo-c-', 'MIT', BUILD),
    ('Go (compiler, build only)', 'go1.', 'BSD-3-Clause', BUILD),
    ('Slang (shader compiler, build only)', 'slang-', 'Apache-2.0 WITH LLVM-exception', BUILD),
    ('glslang', 'glslang-', 'BSD-3-Clause (see the source for the rest)', BUILD),
    ('PyYAML', 'pyyaml-', 'MIT', BUILD),
    ('attrs', 'attrs-', 'MIT', BUILD),
    ('libpng', 'libpng-', 'libpng-2.0', ''),
    ('libjpeg-turbo', 'libjpeg-turbo-', 'BSD-3-Clause AND IJG AND Zlib', ''),
    ('libwebp', 'libwebp-', 'BSD-3-Clause', ''),
    ('FreeType', 'freetype-', 'FTL OR GPL-2.0-or-later', ''),
    ('HarfBuzz', 'harfbuzz-', 'MIT', ''),
    ('Fontconfig', 'fontconfig-', 'MIT-style (HPND-sell-variant)', ''),
    ('GLib', 'glib-', L21, ''),
    ('pixman', 'pixman-', 'MIT', ''),
    ('cairo', 'cairo-', 'LGPL-2.1-only OR MPL-1.1', ''),
    ('FriBidi', 'fribidi-', L21, ''),
    ('Pango', 'pango-', 'LGPL-2.1-or-later', ''),
    # the GTK 3 stack: only the web browser uses it (stage3/G-*.sh)
    ('GTK 3', 'gtk-3.', 'LGPL-2.1-or-later', ''),
    ('gdk-pixbuf', 'gdk-pixbuf-', 'LGPL-2.1-or-later', ''),
    ('at-spi2-core (ATK)', 'at-spi2-core-', 'LGPL-2.1-or-later', ''),
    ('libepoxy', 'libepoxy-', 'MIT', ''),
    ('shared-mime-info', 'shared-mime-info-', 'GPL-2.0-or-later', ''),
    ('Little CMS', 'lcms2-', 'MIT', ''),
    ('libxml2', 'libxml2-', 'MIT', ''),
    ('libzip', 'libzip-', 'BSD-3-Clause', ''),
    ('librsvg', 'librsvg-', L21, ''),
    ('iniparser', 'iniparser-', 'MIT', ''),
    ('libdrm', 'libdrm-', 'MIT', ''),
    ('hwdata', 'hwdata-', 'GPL-2.0-or-later OR XFree86-1.0', ''),
    ('Wayland', 'wayland-1', 'MIT', ''),
    ('wayland-protocols', 'wayland-protocols-', 'MIT', ''),
    ('xkeyboard-config', 'xkeyboard-config-', 'MIT-style', ''),
    ('libxkbcommon', 'libxkbcommon-', 'MIT', ''),
    ('libevdev', 'libevdev-', 'MIT', ''),
    ('mtdev', 'mtdev-', 'MIT', ''),
    ('libinput', 'libinput-', 'MIT', ''),
    ('libei', 'libei-', 'MIT', ''),
    ('seatd', 'seatd-', 'MIT', ''),
    ('libdisplay-info', 'libdisplay-info-', 'MIT', ''),
    ('xorgproto', 'xorgproto-', 'MIT-style', ''),
    ('xtrans', 'xtrans-', 'MIT', ''),
    ('xcb-proto', 'xcb-proto-', 'MIT', BUILD),
    ('libxcb', 'libxcb-', 'MIT', ''),
    ('libX11', 'libX11-', 'MIT-style', ''),
    ('libXau', 'libXau-', 'MIT-style', ''),
    ('libXdmcp', 'libXdmcp-', 'MIT-style', ''),
    ('libXrender', 'libXrender-', 'MIT-style', ''),
    ('libXfixes', 'libXfixes-', 'MIT-style', ''),
    ('libXcursor', 'libXcursor-', 'MIT-style', ''),
    ('libXext', 'libXext-', 'MIT-style', ''),
    ('libXi', 'libXi-', 'MIT-style', ''),
    ('libXrandr', 'libXrandr-', 'MIT-style', ''),
    ('libXcomposite', 'libXcomposite-', 'MIT-style', ''),
    ('libXdamage', 'libXdamage-', 'MIT-style', ''),
    ('libXinerama', 'libXinerama-', 'MIT-style', ''),
    ('Mesa', 'mesa-26.3.1.tar', 'MIT (and others, see the source); its NVIDIA driver uses six Rust crates (sources/crates-mesa.tar): MIT OR Apache-2.0', ''),
    ('LLVM (for the software renderer)', 'llvm-project-', 'Apache-2.0 WITH LLVM-exception', ''),
    ('Hyprland', 'Hyprland-', 'BSD-3-Clause', ''),
    ('aquamarine', 'aquamarine-', 'BSD-3-Clause', ''),
    ('hyprcursor', 'hyprcursor-', 'BSD-3-Clause', ''),
    ('hyprgraphics', 'hyprgraphics-', 'BSD-3-Clause', ''),
    ('hyprland-protocols', 'hyprland-protocols-', 'BSD-3-Clause', ''),
    ('hyprlang', 'hyprlang-', 'BSD-3-Clause', ''),
    ('hyprutils', 'hyprutils-', 'BSD-3-Clause', ''),
    ('hyprwayland-scanner', 'hyprwayland-scanner-', 'BSD-3-Clause', BUILD),
    ('hyprtoolkit', 'hyprtoolkit-0.8.0.tar', 'BSD-3-Clause', ''),
    ('hyprtoolkit-lua', 'hyprtoolkit-lua-0.1.0.tar', 'BSD-3-Clause', ''),
    ('hyprwire', 'hyprwire-', 'BSD-3-Clause', ''),
    ('Lua', 'lua-', 'MIT', ''),
    ('sdbus-c++', 'sdbus-cpp-', L21 + ' with the sdbus-c++ LGPL exception', ''),
    ('toml++', 'tomlplusplus-', 'MIT', ''),
    ('muParser', 'muparser-', 'BSD-2-Clause', ''),
    ('RE2', 're2-', 'BSD-3-Clause', ''),
    ('Abseil', 'abseil-cpp-', 'Apache-2.0', ''),
    ('pugixml', 'pugixml-', 'MIT', ''),
    ('Glaze', 'glaze-', 'MIT', BUILD),
    ('CLI11', 'CLI11-', 'BSD-3-Clause', BUILD),
    ('jemalloc', 'jemalloc-', 'BSD-2-Clause', ''),
    ('Qt base', 'qtbase-', QT, ''),
    ('Qt declarative', 'qtdeclarative-', QT, ''),
    ('Qt shader tools', 'qtshadertools-', QT, ''),
    ('Qt SVG', 'qtsvg-', QT, ''),
    ('Qt Wayland', 'qtwayland-', QT, ''),
    ('Quickshell', 'quickshell-', 'LGPL-3.0-only', ''),
    ('kitty', 'kitty-', 'GPL-3.0-only', ''),
    ('foot', 'foot-', 'MIT', ''),
    ('fcft', 'fcft-', 'MIT', ''),
    ('tllist', 'tllist-', 'MIT', ''),
    ('fastfetch', 'fastfetch-', 'MIT', ''),
    ('grim', 'grim-', 'MIT', ''),
    ('slurp', 'slurp-', 'MIT', ''),
    ('swaybg', 'swaybg-', 'MIT', ''),
    ('wl-clipboard', 'wl-clipboard-', G3, ''),
    ('xxHash', 'xxhash-', 'BSD-2-Clause (library), GPL-2.0-or-later (xxhsum)', ''),
    ('SIMDe', 'simde-', 'MIT', BUILD),
    # ---- sound
    ('libcanberra', 'libcanberra-', L21, ''),
    ('libogg', 'libogg-', 'BSD-3-Clause', ''),
    ('libvorbis', 'libvorbis-', 'BSD-3-Clause', ''),
    ('ALSA library', 'alsa-lib-', L21, ''),
    ('ALSA utilities', 'alsa-utils-', G2, ''),
    ('ALSA UCM configuration', 'alsa-ucm-conf-', 'BSD-3-Clause', ''),
    ('ALSA topology configuration', 'alsa-topology-conf-', 'BSD-3-Clause', ''),
    ('PipeWire', 'pipewire-', 'MIT', ''),
    ('WirePlumber', 'wireplumber_', 'MIT', ''),
    ('GotaTun (WireGuard with DAITA)', 'crates-gotatun/', 'MPL-2.0; it uses 123 other Rust crates (sources/crates-gotatun.tar): nearly all MIT OR Apache-2.0 or MIT, some BSD-2-Clause, BSD-3-Clause, ISC, Apache-2.0 or CC0-1.0, one WTFPL (tun). Their texts: /usr/share/licenses/gotatun', ''),
    # ---- disk encryption
    ('cryptsetup', 'cryptsetup-', 'GPL-2.0-or-later WITH cryptsetup-OpenSSL-exception (library: LGPL-2.1-or-later)', ''),
    ('popt', 'popt-', 'MIT', ''),
    ('json-c', 'json-c-', 'MIT', ''),
    ('LVM2 (device-mapper)', 'LVM2.', 'GPL-2.0-only (tools), LGPL-2.1-only (libdevmapper)', ''),
    # ---- everyday tools
    ('git', 'git-', 'GPL-2.0-only', ''),
    ('GnuPG', 'gnupg-', G3, ''),
    ('libgcrypt', 'libgcrypt-', L21, ''),
    ('libgpg-error', 'libgpg-error-', L21, ''),
    ('libassuan', 'libassuan-', L21, ''),
    ('libksba', 'libksba-', 'LGPL-3.0-or-later OR GPL-2.0-or-later', ''),
    ('nPth', 'npth-', L21, ''),
    ('ntbtls', 'ntbtls-', L21, ''),
    ('pinentry', 'pinentry-', G2, ''),
    ('libarchive', 'libarchive-', 'BSD-2-Clause', ''),
    ('nano', 'nano-', G3, ''),
    ('tmux', 'tmux-', 'ISC', ''),
    ('htop', 'htop-', G2, ''),
    ('jq', 'jq-', 'MIT', ''),
    ('strace', 'strace-', L21, ''),
    # ---- the web browser: Zen's own build, installed unchanged in /usr/lib/zen (stage3/G-050-zen.sh). Not a build of this project: its source is
    # Zen's repository (github.com/zen-browser/desktop, the commit named in application.ini) on top of Mozilla's Firefox source of release 162.0.2.
    # "Firefox" and its logo are trademarks of the Mozilla Foundation, "Zen" and its logo belong to the Zen project; PrivOS is not affiliated
    # with or endorsed by either.
    ('Zen Browser (Zen\'s build of the Firefox engine; contains NSS, NSPR, SQLite and more: about:license)', 'zen-', 'MPL-2.0 (the libraries inside have their own licences)', ''),
    # ---- sound and fonts for the browser (stage3/G-042 .. G-046)
    ('PulseAudio (client library only)', 'pulseaudio-', 'LGPL-2.1-or-later', ''),
    ('libsndfile', 'libsndfile-', 'LGPL-2.1-or-later', ''),
    ('Noto Color Emoji (font)', 'NotoColorEmoji', 'OFL-1.1', ''),
    ('Noto Sans CJK (font)', 'NotoSansCJK', 'OFL-1.1', ''),
    # ---- Flatpak (stage3 group H, docs/FLATPAK.md): apps in a sandbox, installed per user; pyparsing is only used to BUILD flatpak
    ('Flatpak', 'flatpak-1.', L21, ''),
    ('bubblewrap', 'bubblewrap-', 'LGPL-2.0-or-later', ''),
    ('xdg-dbus-proxy', 'xdg-dbus-proxy-', L21, ''),
    ('xdg-desktop-portal', 'xdg-desktop-portal-1.', L21, ''),
    ('xdg-desktop-portal-hyprland (sharing the screen)', 'xdg-desktop-portal-hyprland-', 'BSD-3-Clause', ''),
    ('tpm2-tss (the chip of the computer)', 'tpm2-tss-', 'BSD-2-Clause', ''),
    ('quirc (reads QR codes)', 'quirc-', 'ISC', ''),
    ('OSTree (libostree)', 'libostree-', 'LGPL-2.0-or-later', ''),
    ('libseccomp', 'libseccomp-', 'LGPL-2.1-only', ''),
    ('json-glib', 'json-glib-', L21, ''),
    ('GPGME', 'gpgme-', 'LGPL-2.1-or-later (library), GPL-3.0-or-later (tools)', ''),
    ('libxmlb', 'libxmlb-', L21, ''),
    ('libfyaml', 'libfyaml-', 'MIT', ''),
    ('AppStream (library only)', 'AppStream-', L21, ''),
    ('libfuse (library only)', 'fuse-3.', 'LGPL-2.1-only (library), GPL-2.0-only (the tools, which are not installed)', ''),
    ('pyparsing', 'pyparsing-', 'MIT', BUILD),
    # ---- fonts and icons
    ('DejaVu fonts', 'dejavu-fonts-', 'Bitstream-Vera (and public domain parts)', ''),
    ('JetBrains Mono Nerd Font', 'JetBrainsMono-nerd-', 'OFL-1.1 (font), MIT (Nerd Fonts patches)', ''),
    ('Terminess Nerd Font Mono (Terminus TTF)', 'TerminessNerdFontMono-3.5.1-R', 'OFL-1.1 (font), MIT (Nerd Fonts patches): /usr/share/licenses/terminess-nerd-font', ''),
    ('Terminess Nerd Font Mono (Terminus TTF), bold', 'TerminessNerdFontMono-3.5.1-B', 'OFL-1.1 (font), MIT (Nerd Fonts patches): /usr/share/licenses/terminess-nerd-font', ''),
    ('Nerd Fonts symbols', 'nerd-symbols-', 'MIT and OFL-1.1 (the icon sets, see the source)', ''),
    ('hicolor icon theme', 'hicolor-icon-theme-', 'GPL-2.0-only', ''),
    # ---- firmware and microcode: binary files, no source
    ('linux-firmware', 'linux-firmware-', 'various redistributable licences: /usr/share/licenses/linux-firmware', 'firmware'),
    ('Intel CPU microcode', 'microcode-', 'Intel licence (redistribution allowed): LICENSE.intel-ucode', 'firmware'),
    ('wireless-regdb', 'wireless-regdb-', 'ISC: /usr/share/licenses/wireless-regdb (data: the Wi-Fi rules of every country)', 'data'),
    ('Sound Open Firmware (sof-bin)', 'sof-bin-', 'BSD-3-Clause with an Intel patent licence, NXP: BSD-3-Clause: /usr/share/licenses/sof-bin', 'sof'),
]

ARCHIVE = re.compile(r'\.(tar\.(gz|xz|bz2|zst)|tgz|zip|pem|whl|ttf|ttc)$|(?<=[0-9])-ubuntu[0-9.]+$')         # (the last one: cbindgen, a finished program)
CRATES = ['crates-gotatun/gotatun-0.11.0.crate']            # (a program that comes in Rust packages only)
NOT_PACKAGES = re.compile(r'(\.log|\.config(\.old)?|md5sums|\.sha256sum|\.patch)$')


def sources():
    names = sorted(os.listdir(SRC))
    return [n for n in names if ARCHIVE.search(n) and not NOT_PACKAGES.search(n)] + [n for n in CRATES if os.path.exists(os.path.join(SRC, n))], [n for n in names if n.endswith('.patch')]


def version_of(fname):
    """the first dotted number of the file name (1.2.3, 3.8a, 10.6p2); without one the number at the end (tzdata2026c, 20260805)"""
    f = ARCHIVE.sub('', fname)
    m = re.search(r'\d+(?:\.\d+)+(?:esr|[a-z])?\d*', f)
    if m:
        return m.group(0)
    m = re.search(r'[-_]?([0-9][0-9a-z]*)$', f)
    return m.group(1) if m else ''


def main():
    files, patches = sources()
    used, rows, missing = set(), [], []
    for label, prefix, lic, flag in PACKAGES:
        hit = [f for f in files if f.startswith(prefix)]
        # a prefix like 'tor-0.4.9.18.tar.gz' must not also match the checksum file (already excluded); take the shortest name
        hit.sort(key=len)
        if not hit:
            missing.append(label)
            continue
        used.add(hit[0])
        rows.append((label, version_of(hit[0]), lic, flag, hit[0]))
    unknown = [f for f in files if f not in used]
    # a second copy of a package under another version (hyprtoolkit 0.7.0, the .tgz of LVM2) is not a second package
    unknown = [f for f in unknown if not re.match(r'(hyprtoolkit-0\.7\.0|LVM2\.2\.03\.44\.tar\.gz|expect-5|tcl8|sqlite-doc|python-3|Python-3.14.7-docs|systemd-man|linux-7|mesa-26|man-pages)', f)]
    if '--check' in sys.argv:
        for f in unknown:
            print('not in the table:', f)
        for m in missing:
            print('in the table, but no source file:', m)
        sys.exit(1 if unknown or missing else 0)

    out = []
    w = out.append
    w('# Third-party software in PrivOS')
    w('')
    w('PrivOS is a collection of free software. This page lists every program and library it is built from, the version, and the licence')
    w('that the upstream project states for it (SPDX names). *The text that counts is in the source package of each one* - see')
    w('"Source code" below. The page is generated by `lfs/tools/gen-licenses.py` from the file names in `lfs/rootfs/sources`.')
    w('')
    w('PrivOS\' own parts (the shell, the start screen, the installer, the helpers, the build scripts, the tests and the documents) are free')
    w('software under the GNU General Public License, version 3 or (at your option) any later version: see the file `LICENSE` of the project.')
    w('The PrivOS logo and the pictures (`assets/logo`, `lfs/branding/*.png`, the wallpapers) are not part of that licence: ask the')
    w('author before you use them for something else.')
    w('')
    w('## Source code')
    w('')
    w('For every program under the GPL, LGPL or a similar licence, the *complete corresponding source* is offered with the release that')
    w('contains the binary: a release consists of the image (`privos-VERSION-x86_64.img.zst`; the ISO and the update file hold the same system), the build tree (`privos-VERSION-build-tree.tar.zst`:')
    w('the scripts of this repository) and the folder `sources/` (every source archive and every patch that went into the image, as listed')
    w('below, with checksums in `SHA256SUMS`). Everything can be rebuilt from them (see `docs/BUILDING.md`). If a release was distributed')
    w('without the `sources/` folder, write to the maintainer: the source is provided on request, for at least three years after the release.')
    w('')
    w('## Firmware and microcode')
    w('')
    w('`/usr/lib/firmware` holds the firmware files of the *linux-firmware* release that were chosen for the drivers of the kernel, and the')
    w('processor microcode of Intel (`intel-ucode`) and AMD (`amd-ucode`). They are **binary files without source code**, distributed under')
    w('the licences of their makers (permitting redistribution); every licence text is in `/usr/share/licenses/linux-firmware/` (and')
    w('`LICENSE.intel-ucode` for the Intel microcode). They are loaded into the devices; the kernel does not run them.')
    w('')
    w('Two more sets of files sit next to them. The *Sound Open Firmware* release (`intel/sof*`: the firmware and the topologies of the sound')
    w('chips of recent Intel laptops) is built from open source (github.com/thesofproject/sof) and signed by Intel; its licences')
    w('(BSD-3-Clause, an Intel patent licence, NXP) are in `/usr/share/licenses/sof-bin/`. (The first Sound Open Firmware files of AMD,')
    w('`amd/sof*`, come with linux-firmware itself: licence `LICENSE.amdsof`.) The *wireless regulatory database*')
    w('(`regulatory.db` and its signature `regulatory.db.p7s`: which Wi-Fi channels and powers each country allows) is public data under the')
    w('ISC licence, in `/usr/share/licenses/wireless-regdb/`; the kernel checks the signature before it uses the database.')
    w('')
    w('## The web browser (Zen Browser)')
    w('')
    w('`/usr/lib/zen` is Zen Browser\'s own binary build for Linux (release 1.28b, built on the engine of Firefox 162): PrivOS does not build, patch or')
    w('rebuild it. Zen publishes no signature and no build attestation for its releases: `lfs/stage3/fetch-G.sh` checks the file only against the')
    w('SHA-256 that GitHub\'s release API shows and pins it, so **who built it and from which source is not verified**. The only change to the files of')
    w('the release is that the update and telemetry-ping programs are deleted (`lfs/stage3/G-050-zen.sh`). Configuration is added next to them:')
    w('`distribution/policies.json` and `privos.cfg` (`lfs/branding/browser/`). Zen is free software under the Mozilla Public License 2.0; the build also')
    w('contains libraries with licences of their own (NSS, NSPR, SQLite and others, and the Twemoji Mozilla font: type `about:license` in the browser for')
    w('the list). The source code of this exact build is Zen\'s repository, <https://github.com/zen-browser/desktop>, commit')
    w('`a9d7fd3da01c948c83b6d81608f12fdcc5198a72` (the "source stamp" in `/usr/lib/zen/application.ini`), which builds on Mozilla\'s Firefox source of')
    w('release 162.0.2 (<https://ftp.mozilla.org/pub/firefox/releases/>). "Firefox" and the Firefox logo are trademarks of the Mozilla Foundation; "Zen" and')
    w('its logo belong to the Zen project. PrivOS is not affiliated with, endorsed by or sponsored by either, and its browser is **not Tor Browser**')
    w('(see `docs/SECURITY.md`, "The web browser").')
    w('')
    w('The browser plays sound only through the PulseAudio client library (`libpulse`; built without the sound server, `lfs/stage3/G-044-pulseaudio-client.sh`),')
    w('and PulseAudio\'s build requires libsndfile. Coloured emoji and Chinese, Japanese and Korean characters come from Google\'s Noto Color Emoji and')
    w('Noto Sans CJK fonts (SIL Open Font License 1.1, in `/usr/share/fonts/noto/`, with a notice in `/usr/share/licenses/noto-fonts/`).')
    w('Sources: <https://www.freedesktop.org/software/pulseaudio/releases/>, <https://github.com/libsndfile/libsndfile/releases>,')
    w('<https://github.com/googlefonts/noto-emoji>, <https://github.com/notofonts/noto-cjk>. The signature of the libsndfile tarball was downloaded but not')
    w('checked (its signer\'s public key was not fetched); PulseAudio publishes only a checksum file next to its tarball.')
    w('')
    w('The GTK 3 libraries (GTK, gdk-pixbuf, ATK), libepoxy, shared-mime-info and a few X11 client libraries in the table below are in the image')
    w('only because the browser is linked against them (`lfs/stage3/G-*.sh`).')
    w('')
    w('## What is in the image, and what only builds it')
    w('')
    w('| Component | Version | Licence | |')
    w('|---|---|---|---|')
    for label, ver, lic, flag, fname in rows:
        note = {'': '', BUILD: 'build only', TEST: 'tests only', 'firmware': 'binary, no source', 'data': 'data (db.txt in the archive)',
                'sof': 'binary, source: github.com/thesofproject/sof'}[flag]
        w('| %s | %s | %s | %s |' % (label, ver, lic.replace('|', '/'), note))
    w('')
    w('"build only" and "tests only" components run on the build machine to make the image; they are not part of it (their source is part of the')
    w('bundle all the same, as the scripts need it).')
    w('')
    w('## Patches that were applied')
    w('')
    for p in patches:
        w('- `%s`' % p)
    w('')
    w('Patches come from the Linux From Scratch project (<https://www.linuxfromscratch.org/patches/>) and carry the licence of the program they')
    w('patch. The configuration of the kernel is in `lfs/stage2/*.fragment`, and one patch changes its code: `lfs/stage2/kernel-spoof.patch`')
    w('(what programs are told about the hardware, see `docs/HARDWARE-SPOOF.md`; GPL-2.0-only, like the kernel).')
    w('')
    w('Two protocol descriptions of the wlroots project (MIT licence, the text is in the files) are part of PrivOS\'s own source:')
    w('`lfs/branding/src/wlr-gamma-control-unstable-v1.xml` (the night light) and `lfs/branding/src/virtual-keyboard-unstable-v1.xml` (typing a login).')
    w('')
    w('Made for PrivOS, under the licence of the program they change (what each one does is written at its top):')
    w('')
    for p in sorted(n for n in os.listdir(os.path.join(HERE, '..', 'stage3')) if n.endswith('.patch')):
        w('- `lfs/stage3/%s`' % p)
    w('')
    w('## How these licences affect you')
    w('')
    w('- You may use, copy and share PrivOS, and change it. If you pass on an image, you must also pass on (or offer) the source code of the GPL')
    w('  and LGPL parts: the simplest way is to share the source bundle with it.')
    w('- Nothing in PrivOS limits what you do with the programs *you run on it*.')
    w('- Trademarks and logos of other projects (Linux, Tor, Hyprland, ...) belong to their owners.')
    w('')
    with open(OUT, 'w') as f:
        f.write('\n'.join(out))
    print('wrote %s: %d components, %d patches; %d archives not in the table, %d table entries without a source file' % (OUT, len(rows), len(patches), len(unknown), len(missing)))
    for f in unknown:
        print('  not in the table:', f)
    for m in missing:
        print('  no source file for:', m)


if __name__ == '__main__':
    main()
