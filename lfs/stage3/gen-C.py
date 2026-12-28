#!/usr/bin/env python3
"""Erzeugt die Rezepte stage3/C-NNN-name.sh (Qt 6 + Quickshell: Grundlage fuer die Plume-Shell).

    python3 -I stage3/gen-C.py

Laeuft nach Stufe B (braucht Mesa/EGL, Wayland, libxkbcommon, Fonts): ./stage3.sh C
Recipes 110+ are everyday tools (ssh, git, gpg, tmux, nano, htop, wget, jq, libarchive, strace, wl-clipboard, grim, slurp);\nrecipes 130+ are the terminal (kitty, with build-only Go and Slang) and fastfetch.
Alle Quellen liegen schon in rootfs/sources (stage3/B-sources.txt). Nummern/Marker wie bei Stufe B.

Qt-Layout wie bei Arch (kein Chaos in /usr): Werkzeuge in /usr/lib/qt6/bin, Plugins /usr/lib/qt6/plugins,
QML-Module /usr/lib/qt6/qml, Header /usr/include/qt6.
Bewusst NICHT gebaut: OpenSSL-Anbindung (Qt hat dann kein HTTPS - fuer eine Tor-Shell eher ein Vorteil, und
OpenSSL 4 ist fuer Qt 6.12 noch nicht freigegeben), Vulkan, X11/XCB, Drucken, SQL, ICU, glib, libinput-Plugin.
"""
import glob, os
HERE = os.path.dirname(os.path.abspath(__file__))
R = {}


def r(num, name, pkg, body):
    assert num not in R, num
    R[num] = (name, pkg, body.strip('\n'))


r(10, 'jemalloc', 'jemalloc-5.4.0', 'ac')

# PAM nur fuer Quickshell.Services.Pam (Bildschirmsperre); login/su bleiben wie sie sind (ohne PAM gebaut)
r(20, 'linux-pam', 'Linux-PAM-1.7.4', r'''
ms -Ddocs=disabled -Daudit=disabled -Dlogind=disabled -Delogind=disabled -Dselinux=disabled -Dnis=disabled \
   -Di18n=disabled -Deconf=disabled -Dopenssl=disabled -Dexamples=false -Dxtests=false \
   -Dpam_userdb=disabled -Dpam_lastlog=disabled
# pam_unix prueft Passwoerter als normaler Benutzer ueber diesen setuid-Helfer
find /usr -name unix_chkpwd -exec chmod 4755 {} +
find /usr -name unix_chkpwd -exec ls -l {} +
ls /usr/lib/security | head -n 30 || true
''')

# libpipewire: nur der Client fuer Quickshell.Services.Pipewire (+ der Daemon, falls man Ton nachruestet)
r(30, 'pipewire', 'pipewire-1.6.12', r'''
ms -Ddocs=disabled -Dman=disabled -Dexamples=disabled -Dtests=disabled -Dinstalled_tests=disabled \
   -Dgstreamer=disabled -Dlibsystemd=enabled -Dlogind=disabled -Dselinux=disabled \
   -Dsystemd-system-service=disabled -Dsystemd-user-service=disabled \
   -Dpipewire-alsa=disabled -Dpipewire-jack=disabled -Dpipewire-v4l2=disabled -Djack=disabled -Dalsa=disabled \
   -Dbluez5=disabled -Dv4l2=disabled -Dlibcamera=disabled -Dsdl2=disabled -Dsndfile=disabled -Dlibpulse=disabled \
   -Davahi=disabled -Draop=disabled -Dlv2=disabled -Dx11=disabled -Dlibcanberra=disabled -Dopus=disabled \
   -Dvulkan=disabled -Dffmpeg=disabled -Dlibusb=disabled -Dreadline=disabled -Dgsettings=disabled \
   -Dflatpak=disabled -Dsnap=disabled -Dlibmysofa=disabled -Droc=disabled -Dlibffado=disabled -Debur128=disabled \
   -Dfftw=disabled -Donnxruntime=disabled -Dpw-cat=disabled -Davb=disabled -Dcompress-offload=disabled \
   -Decho-cancel-webrtc=disabled -Dsession-managers=[] -Dudev=enabled -Ddbus=enabled
pkg-config --modversion libpipewire-0.3
''')

# ------------------------------------------------------------------ Qt 6
QT_COMMON = '-DQT_BUILD_EXAMPLES=OFF -DQT_BUILD_TESTS=OFF'

r(40, 'qtbase', 'qtbase-everywhere-src-6.12.1', r'''
J=6    # Qt-Header sind speicherhungrig
cm -DINSTALL_BINDIR=lib/qt6/bin -DINSTALL_PUBLICBINDIR=bin -DINSTALL_LIBEXECDIR=lib/qt6 \
   -DINSTALL_DOCDIR=share/doc/qt6 -DINSTALL_ARCHDATADIR=lib/qt6 -DINSTALL_DATADIR=share/qt6 \
   -DINSTALL_INCLUDEDIR=include/qt6 -DINSTALL_MKSPECSDIR=lib/qt6/mkspecs -DINSTALL_EXAMPLESDIR=share/doc/qt6/examples \
   -DQT_BUILD_EXAMPLES=OFF -DQT_BUILD_TESTS=OFF -DQT_BUILD_BENCHMARKS=OFF \
   -DINPUT_opengl=es2 -DFEATURE_egl=ON -DFEATURE_opengl_dynamic=OFF \
   -DFEATURE_system_zlib=ON -DFEATURE_system_png=ON -DFEATURE_system_jpeg=ON -DFEATURE_system_freetype=ON \
   -DFEATURE_system_harfbuzz=ON -DFEATURE_system_pcre2=ON -DFEATURE_fontconfig=ON -DFEATURE_xkbcommon=ON \
   -DFEATURE_dbus=ON -DFEATURE_dbus_linked=ON \
   -DFEATURE_openssl=OFF -DFEATURE_icu=OFF -DFEATURE_glib=OFF -DFEATURE_gtk3=OFF -DFEATURE_cups=OFF \
   -DFEATURE_xcb=OFF -DFEATURE_vulkan=OFF -DFEATURE_sql=OFF -DFEATURE_printsupport=OFF \
   -DFEATURE_libinput=OFF -DFEATURE_mtdev=OFF -DFEATURE_tslib=OFF -DFEATURE_eglfs=OFF -DFEATURE_kms=OFF \
   -DFEATURE_gbm=OFF -DFEATURE_linuxfb=OFF -DFEATURE_journald=OFF -DFEATURE_syslog=OFF \
   -DFEATURE_accessibility_atspi_bridge=OFF -DFEATURE_gssapi=OFF
ls /usr/lib/libQt6Core.so* /usr/lib/qt6/bin 2>&1 | head -n 12 || true
''')

r(50, 'qtshadertools', 'qtshadertools-everywhere-src-6.12.1', 'J=6; cm ' + QT_COMMON)
r(60, 'qtdeclarative', 'qtdeclarative-everywhere-src-6.12.1', 'J=6; cm ' + QT_COMMON)
r(70, 'qtsvg', 'qtsvg-everywhere-src-6.12.1', 'J=6; cm ' + QT_COMMON)
r(80, 'qtwayland', 'qtwayland-everywhere-src-6.12.1', 'J=6; cm ' + QT_COMMON + ' -DFEATURE_wayland_server=OFF')

# ------------------------------------------------------------------ Quickshell
# CLI11: header-only command line parser, required by Quickshell's launcher
r(90, 'cli11', 'CLI11-2.7.2-Source', 'cm -DCLI11_BUILD_TESTS=OFF -DCLI11_BUILD_EXAMPLES=OFF -DCLI11_BUILD_DOCS=OFF -DCLI11_SINGLE_FILE=OFF -DCLI11_PRECOMPILED=OFF')
# Nur, was die Plume-Shell importiert: Wayland (Layer-Shell, Session-Lock), Hyprland, Tray, PipeWire, MPRIS, PAM, Notifications.
r(100, 'quickshell', 'quickshell-9b0f339', r'''
cm -DDISTRIBUTOR=PrivOS -DINSTALL_QML_PREFIX=lib/qt6/qml -DCRASH_HANDLER=OFF \
   -DX11=OFF -DI3=OFF -DI3_IPC=OFF -DSERVICE_POLKIT=OFF -DSERVICE_GREETD=OFF -DSERVICE_UPOWER=OFF \
   -DBLUETOOTH=OFF -DNETWORK=OFF -DSCREENCOPY=OFF -DSCREENCOPY_ICC=OFF -DSCREENCOPY_WLR=OFF \
   -DSCREENCOPY_HYPRLAND_TOPLEVEL=OFF
quickshell --version || true
ls /usr/lib/qt6/qml 2>&1 | head -n 30 || true
''')

# ------------------------------------------------------------------ everyday tools (runs after Quickshell, same runner)
# Small, no GUI toolkits, no X11, no NLS. Host keys must never end up in the image: install-nokeys.
r(110, 'openssh', 'openssh-10.6p2', r"""
./configure --prefix=/usr --sysconfdir=/etc/ssh --localstatedir=/var --with-privsep-path=/var/empty \
            --with-pid-dir=/run --without-pam --with-default-path=/usr/bin \
            --with-superuser-path=/usr/sbin:/usr/bin --disable-strip
make -j"$J"
# plain "make install" would generate host keys INSIDE the image: every VM has to make its own (first boot)
make install-nokeys
install -v -m700 -d /var/empty
rm -f /etc/ssh/ssh_host_*
ssh -V
""")

# Rust is optional in git 2.98 (mandatory only from 3.0); no perl/python/tk/gettext/expat (dumb-HTTP push) needed
r(111, 'git', 'git-2.98.0', r"""
cat > config.mak <<'EOT'
prefix = /usr
sysconfdir = /etc
NO_RUST = 1
NO_PERL = 1
NO_PYTHON = 1
NO_TCLTK = 1
NO_GETTEXT = 1
NO_EXPAT = 1
EOT
make -j"$J" all
make install
git --version
""")

# GnuPG: libraries first, then gpg itself (no smartcards, no LDAP, no NLS; ntbtls gives dirmngr TLS for hkps/WKD)
r(112, 'libgpg-error', 'libgpg-error-1.62', 'ac --disable-nls --disable-doc --disable-tests --disable-languages')
r(113, 'libassuan', 'libassuan-3.0.2', 'ac --disable-doc')
r(114, 'libgcrypt', 'libgcrypt-1.12.5', 'ac --disable-doc')
r(115, 'libksba', 'libksba-1.9.2', 'ac')
r(116, 'npth', 'npth-1.8', 'ac')
r(117, 'ntbtls', 'ntbtls-0.3.2', 'ac')
r(118, 'gnupg', 'gnupg-2.5.25', r"""
ac --disable-nls --disable-doc --disable-ldap --disable-gnutls --disable-scdaemon --disable-tpm2d
gpg --version | head -n 3
""")
r(119, 'pinentry', 'pinentry-1.3.3', r"""
ac --enable-pinentry-curses --enable-fallback-curses --disable-pinentry-gtk2 --disable-pinentry-gnome3 \
   --disable-pinentry-qt --disable-pinentry-qt5 --disable-pinentry-tqt --disable-pinentry-fltk \
   --disable-pinentry-efl --disable-libsecret --disable-inside-emacs
[ -e /usr/bin/pinentry ] || ln -sv pinentry-curses /usr/bin/pinentry
ls -l /usr/bin/pinentry*
""")

r(120, 'nano', 'nano-9.4', r"""
ac --enable-utf8 --disable-nls
install -Dm644 doc/sample.nanorc /etc/nanorc
echo 'include "/usr/share/nano/*.nanorc"' >> /etc/nanorc
nano --version | head -n 1
""")
r(121, 'tmux', 'tmux-3.8a', r"""
ac
tmux -V
""")
r(122, 'htop', 'htop-3.5.3', r"""
ac --enable-unicode --disable-hwloc --disable-delayacct --disable-sensors
htop --version
""")
r(123, 'wget', 'wget-1.25.0', r"""
# OpenSSL 4 has no SSLv3_client_method(); wget 1.25 guards that case with OPENSSL_NO_SSL3_METHOD
CPPFLAGS=-DOPENSSL_NO_SSL3_METHOD ac --with-ssl=openssl --disable-nls --disable-iri --disable-pcre --disable-pcre2 --without-libpsl --without-libidn \
   --without-libidn2 --without-metalink --without-libuuid --without-gpgme --disable-ntlm
wget --version | head -n 1
""")
r(124, 'jq', 'jq-1.8.2', r"""
ac --with-oniguruma=builtin --disable-docs --disable-valgrind --disable-maintainer-mode
jq --version
""")
# bsdtar reads zip/7z/rar/iso too; bsdunzip becomes "unzip"
r(125, 'libarchive', 'libarchive-3.8.12', r"""
cm -DENABLE_TEST=OFF -DENABLE_OPENSSL=ON -DENABLE_ACL=OFF -DENABLE_XATTR=OFF -DENABLE_ICONV=OFF \
   -DENABLE_LIBXML2=ON -DENABLE_EXPAT=OFF -DENABLE_PCREPOSIX=OFF -DENABLE_PCRE2POSIX=OFF -DENABLE_LIBB2=OFF \
   -DENABLE_CAT=ON -DENABLE_CPIO=ON -DENABLE_TAR=ON -DENABLE_UNZIP=ON
ln -sfv bsdunzip /usr/bin/unzip
bsdtar --version
""")
r(126, 'strace', 'strace-7.4', r"""
ac --enable-mpers=no --disable-gcc-Werror
strace -V | head -n 1
""")
# Wayland clipboard + screenshots (Print key, see hyprland.lua)
r(127, 'wl-clipboard', 'wl-clipboard-2.3.0', 'ms -Dfishcompletiondir=no -Dzshcompletiondir=no')
r(128, 'grim', 'grim-1.5.0', 'ms -Dman-pages=disabled')
r(129, 'slurp', 'slurp-1.5.0', 'ms -Dman-pages=disabled')

# ---- Stage E: terminal (kitty) and fastfetch ------------------------------------------------------
# Go and Slang are BUILD-ONLY tools: they live in /opt/go and /opt/slang, which `stage2.sh stage` leaves out of the image.
r(130, 'xxhash', 'xxhash-0.8.4', r"""
make -j$J PREFIX=/usr LIBDIR=/usr/lib
make PREFIX=/usr LIBDIR=/usr/lib install
rm -f /usr/lib/libxxhash.a
pkg-config --modversion libxxhash
""")
# simde: header-only SIMD emulation, a build dependency of kitty
r(131, 'simde', 'simde-amalgamated-0.8.4', r"""
rm -rf /usr/include/simde; install -d /usr/include/simde
cp -a . /usr/include/simde/
find /usr/include/simde -type f ! -name '*.h' -delete
ls /usr/include/simde | head -n 6
""")
# Go: compiles kitty's `kitten` helper (build only)
r(132, 'go', 'go1.27.5.linux-amd64', r"""
rm -rf /opt/go; install -d /opt; cp -a . /opt/go
/opt/go/bin/go version
""")
# Slang: the shader compiler kitty runs while it is built (build only; the finished shaders are part of kitty)
r(133, 'slang', None, r"""
rm -rf /opt/slang; install -d /opt/slang
tar --no-same-owner -xf /sources/slang-2026.24.2-linux-x86_64-glibc-2.28.tar.gz -C /opt/slang
/opt/slang/bin/slangc -version
""")
r(134, 'kitty', 'kitty-0.51.1', r"""
export PATH=/opt/go/bin:/opt/slang/bin:$PATH
export GOTOOLCHAIN=local GOFLAGS=-buildvcs=false GOPATH=/tmp/gopath GOCACHE=/tmp/gocache GOTELEMETRY=off
export SSL_CERT_FILE=/etc/ssl/certs/ca-bundle.crt
# PrivOS has no libGL (Mesa is built without GLX); kitty loads OpenGL through EGL at run time, so an empty gl.pc is enough
mkdir -p /tmp/pc
printf 'Name: gl\nDescription: stub, see recipe\nVersion: 4.6\nLibs:\nCflags:\n' > /tmp/pc/gl.pc
export PKG_CONFIG_PATH=/tmp/pc${PKG_CONFIG_PATH:+:$PKG_CONFIG_PATH}
# Wayland only: PrivOS has no X11 stack (the x11 backend would need the Xrandr/Xinerama/Xi libraries)
sed -i "s/'cocoa' if is_macos else 'x11 wayland'/'cocoa' if is_macos else 'wayland'/" setup.py
grep -n "if is_macos else 'wayland'" setup.py
# the symbols font that kitty bundles with itself
mkdir -p fonts
tar --no-same-owner -xf /sources/nerd-symbols-3.5.1.tar.xz -C fonts SymbolsNerdFontMono-Regular.ttf
python3 setup.py linux-package --update-check-interval=0 --ignore-compiler-warnings --disable-link-time-optimization
cp -a linux-package/. /usr/
chmod -R u+w /tmp/gopath 2>/dev/null || true
rm -rf /tmp/gopath /tmp/gocache /tmp/pc /root/.config
ls -l /usr/bin/kitty /usr/bin/kitten
kitty --version
""")
# fastfetch: system information with the PrivOS logo (config and logo: branding/fastfetch)
r(135, 'fastfetch', 'fastfetch-2.73.1', r"""
cm -DBUILD_FLASHFETCH=OFF -DBUILD_TESTS=OFF -DSET_TWEAK=OFF -DENABLE_LTO=OFF -DINSTALL_LICENSE=OFF \
   -DENABLE_VULKAN=OFF -DENABLE_XCB_RANDR=OFF -DENABLE_XRANDR=OFF -DENABLE_VADRM=OFF -DENABLE_VAX11=OFF \
   -DENABLE_VDPAU=OFF -DENABLE_GIO=OFF -DENABLE_DCONF=OFF -DENABLE_EET=OFF -DENABLE_SQLITE3=OFF -DENABLE_RPM=OFF \
   -DENABLE_GLX=OFF -DENABLE_OPENCL=OFF -DENABLE_ELF=OFF -DENABLE_IMAGE_LOGO=OFF -DENABLE_LUA=OFF \
   -DENABLE_LIBZFS=OFF -DENABLE_WORDEXP=OFF
fastfetch --version
""")

# ------------------------------------------------------------------ schreiben
for f in glob.glob(os.path.join(HERE, 'C-[0-9][0-9][0-9]-*.sh')):
    os.remove(f)
for num in sorted(R):
    name, pkg, body = R[num]
    head = '#!/bin/bash\n' + ('# PKG: %s\n' % pkg if pkg else '') + 'source /recipes/stage3/lib-B.sh\n'
    with open(os.path.join(HERE, 'C-%03d-%s.sh' % (num, name)), 'w') as f:
        f.write(head + body + '\n')
print(len(R), 'Rezepte geschrieben')
