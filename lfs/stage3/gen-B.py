#!/usr/bin/env python3
"""Erzeugt die Rezepte stage3/B-NNN-name.sh (Grafik-Stack: Rust, LLVM, Mesa, Wayland, Hyprland, foot).

    python3 -I stage3/gen-B.py

Die Nummern sind fest vergeben (Abhaengigkeits-Reihenfolge, Luecken fuer Nachtraege); die Marker in
rootfs/.state heissen nach der Datei, ein Rezept laeuft also nur einmal. Nachtraege: neue Nummer waehlen.
Jedes Rezept bekommt "# PKG: <Tarball ohne .tar.*>" (run-recipe.sh entpackt und wechselt hinein)
und laedt stage3/lib-B.sh (ms = meson, cm = cmake, ac = autotools).
"""
import glob, os
HERE = os.path.dirname(os.path.abspath(__file__))
R = {}


def r(num, name, pkg, body):
    assert num not in R, num
    R[num] = (name, pkg, body.strip('\n'))


# ------------------------------------------------------------------ Werkzeuge
r(5, 'cmake', 'cmake-4.5.1', r'''
sed -i '/"lib64"/s/64//' Modules/GNUInstallDirs.cmake
./bootstrap --prefix=/usr --parallel="$J" --generator=Ninja --no-qt-gui \
            --mandir=/share/man --docdir=/share/doc/cmake -- \
            -DCMAKE_BUILD_TYPE=Release -DCMAKE_USE_OPENSSL=OFF -DBUILD_TESTING=OFF
ninja -j"$J"
ninja install
rm -rf /usr/share/doc/cmake /usr/doc
cmake --version | head -n 1
''')

r(10, 'rust', 'rust-1.100.1-x86_64-unknown-linux-gnu', r'''
# vorgebautes Toolchain-Archiv von rust-lang.org (Pruefsumme in fetch-B.sh geprueft); nur zum Bauen noetig
./install.sh --prefix=/opt/rust --disable-ldconfig \
             --components=rustc,cargo,rust-std-x86_64-unknown-linux-gnu
for b in rustc cargo rustdoc; do ln -sfv /opt/rust/bin/$b /usr/bin/$b; done
rustc --version; cargo --version
''')

r(15, 'mako', 'mako-1.4.3', 'pyinst Mako')
r(16, 'pyyaml', 'pyyaml-6.0.5', 'pyinst PyYAML')
r(17, 'attrs', 'attrs-26.1.0', r'''
# reines Python-Paket mit hatchling-Build; fuer libei genuegt der Quellcode im site-packages
d=$(python3 -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
cp -rv src/attr src/attrs "$d"/
python3 -c 'import attr, attrs; print("attrs ok")'
''')

# ------------------------------------------------------------------ Bilder, Schrift, Text
r(20, 'libpng', 'libpng-1.6.59', 'ac')
r(25, 'libjpeg-turbo', 'libjpeg-turbo-3.2.1',
  'cm -DENABLE_STATIC=FALSE -DWITH_JPEG8=1 -DWITH_JAVA=0 -DCMAKE_INSTALL_DOCDIR=/usr/share/doc/libjpeg-turbo')
r(30, 'libwebp', 'libwebp-1.6.0', r'''
ac --enable-libwebpmux --enable-libwebpdemux --enable-libwebpdecoder \
   --disable-gl --disable-sdl --disable-png --disable-jpeg --disable-tiff --disable-gif
''')
r(35, 'freetype', 'freetype-2.15.0',
  'ms -Dharfbuzz=disabled -Dbrotli=disabled -Dpng=enabled -Dzlib=system -Dbzip2=enabled -Dtests=disabled')
r(40, 'harfbuzz', 'harfbuzz-15.2.0', r'''
ms -Dfreetype=enabled -Dglib=disabled -Dgobject=disabled -Dcairo=disabled -Dicu=disabled \
   -Dgraphite2=disabled -Dchafa=disabled -Dtests=disabled -Dintrospection=disabled \
   -Ddocs=disabled -Dbenchmark=disabled -Dutilities=disabled
''')
r(45, 'fontconfig', 'fontconfig-2.18.4',
  'ms -Ddoc=disabled -Dtests=disabled -Dnls=disabled -Dcache-build=disabled -Dxml-backend=expat -Dtools=enabled')
r(50, 'glib', 'glib-2.90.2', r'''
ms -Dtests=false -Dintrospection=disabled -Dman-pages=disabled -Ddocumentation=false \
   -Dsysprof=disabled -Dnls=disabled -Dselinux=disabled -Dlibelf=disabled -Dglib_debug=disabled
''')
r(55, 'pixman', 'pixman-0.46.4', 'ms -Dtests=disabled -Ddemos=disabled -Dgtk=disabled -Dlibpng=disabled -Dopenmp=disabled')
r(60, 'cairo', 'cairo-1.18.6', r'''
ms -Dtests=disabled -Dxlib=disabled -Dxcb=disabled -Dxlib-xcb=disabled -Dquartz=disabled \
   -Dgtk2-utils=disabled -Dspectre=disabled -Dsymbol-lookup=disabled -Dtee=disabled \
   -Dzlib=enabled -Dpng=enabled -Dfontconfig=enabled -Dfreetype=enabled -Dglib=enabled
''')
r(65, 'fribidi', 'fribidi-1.0.18', 'ms -Ddocs=false -Dtests=false -Dbin=false')
r(70, 'pango', 'pango-1.58.3', r'''
ms -Dintrospection=disabled -Dbuild-testsuite=false -Dbuild-examples=false -Ddocumentation=false \
   -Dlibthai=disabled -Dxft=disabled -Dsysprof=disabled -Dfontconfig=enabled -Dcairo=enabled
''')
r(75, 'lcms2', 'lcms2-2.20', 'ac --without-jpeg --without-tiff')
r(80, 'libxml2', 'libxml2-2.15.4', 'ac --without-python --without-icu --without-history --without-readline')
r(85, 'libzip', 'libzip-1.11.4', r'''
cm -DBUILD_SHARED_LIBS=ON -DENABLE_GNUTLS=OFF -DENABLE_MBEDTLS=OFF -DENABLE_OPENSSL=OFF \
   -DBUILD_TOOLS=OFF -DBUILD_REGRESS=OFF -DBUILD_OSSFUZZ=OFF -DBUILD_EXAMPLES=OFF -DBUILD_DOC=OFF
''')
r(88, 'cargo-c', '', r'''
# cargo-c (vorgebaut, Pruefsumme in fetch-B.sh gegen GitHub geprueft): librsvg baut damit seine C-Bibliothek
install -d /tmp/cargoc
tar -xf /sources/cargo-c-0.10.28-x86_64-unknown-linux-musl.tar.gz -C /tmp/cargoc
install -m755 /tmp/cargoc/cargo-capi /tmp/cargoc/cargo-cbuild /tmp/cargoc/cargo-cinstall /tmp/cargoc/cargo-ctest /usr/bin/
rm -rf /tmp/cargoc
cargo cbuild --version
''')
r(90, 'librsvg', 'librsvg-2.63.4', r'''
ms -Dintrospection=disabled -Dpixbuf=disabled -Dpixbuf-loader=disabled -Ddocs=disabled \
   -Dvala=disabled -Dtests=false
rm -rf "$CARGO_HOME"
''')
r(95, 'iniparser', 'iniparser-4.3.2', 'cm -DBUILD_SHARED_LIBS=ON -DBUILD_DOCS=OFF -DBUILD_EXAMPLES=OFF')

# ------------------------------------------------------------------ DRM, Wayland, Eingabe
r(100, 'libdrm', 'libdrm-2.4.134', r'''
ms -Dintel=disabled -Dradeon=disabled -Damdgpu=disabled -Dnouveau=disabled -Dvmwgfx=disabled \
   -Dfreedreno=disabled -Dvc4=disabled -Detnaviv=disabled -Dexynos=disabled -Domap=disabled \
   -Dtegra=disabled -Dcairo-tests=disabled -Dman-pages=disabled -Dvalgrind=disabled \
   -Dudev=true -Dtests=false
''')
r(105, 'hwdata', 'hwdata-0.412', r'''
./configure --prefix=/usr --disable-blacklist
make install
''')
r(110, 'wayland', 'wayland-1.26.0', 'ms -Ddocumentation=false -Dtests=false -Ddtd_validation=false')
r(115, 'wayland-protocols', 'wayland-protocols-1.50', 'ms -Dtests=false')
r(120, 'xkeyboard-config', 'xkeyboard-config-2.49', r'''
ms -Dnls=false
ls /usr/share/X11/xkb/rules/evdev
''')
r(125, 'libxkbcommon', 'libxkbcommon-1.13.2', r'''
ms -Denable-docs=false -Denable-x11=false -Denable-tools=false -Denable-xkbregistry=false \
   -Denable-wayland=true -Denable-bash-completion=false
''')
r(130, 'libevdev', 'libevdev-1.14.0', 'ms -Dtests=disabled -Ddocumentation=disabled')
r(135, 'mtdev', 'mtdev-1.1.7', 'ac')
r(140, 'libinput', 'libinput-1.32.0',
  'ms -Dlibwacom=false -Ddebug-gui=false -Dtests=false -Ddocumentation=false -Dinstall-tests=false')
r(145, 'seatd', 'seatd-0.9.3', r'''
ms -Dlibseat-logind=systemd -Dlibseat-seatd=enabled -Dlibseat-builtin=enabled \
   -Dserver=enabled -Dman-pages=disabled -Dexamples=disabled
cat > /usr/lib/systemd/system/seatd.service <<'EOT'
[Unit]
Description=Seat management daemon
Documentation=man:seatd(1)

[Service]
Type=simple
ExecStart=/usr/bin/seatd -g video
Restart=always
RestartSec=1

[Install]
WantedBy=multi-user.target
EOT
getent group seat >/dev/null || groupadd -r seat
''')
r(150, 'libdisplay-info', 'libdisplay-info-0.3.0', 'ms')

# X11-Client-Bibliotheken (nur wegen libXcursor, das Hyprland fuer Cursor-Themes braucht; kein X-Server)
r(155, 'xorgproto', 'xorgproto-2026.1', 'ms')
r(160, 'xtrans', 'xtrans-1.6.0', 'ac')
r(161, 'libXau', 'libXau-1.0.12', 'ac --disable-docs')
r(162, 'libXdmcp', 'libXdmcp-1.1.5', 'ac --disable-docs')
r(163, 'xcb-proto', 'xcb-proto-1.17.0', 'ac')
r(164, 'libxcb', 'libxcb-1.17.0', 'ac --without-doxygen --disable-devel-docs')
r(165, 'libX11', 'libX11-1.8.14', 'ac --disable-specs --without-xmlto --without-fop --without-xsltproc')
r(166, 'libXrender', 'libXrender-0.9.13', 'ac')
r(167, 'libXfixes', 'libXfixes-6.0.2', 'ac')
r(168, 'libXcursor', 'libXcursor-1.2.3', 'ac')

# ------------------------------------------------------------------ LLVM + Mesa (der lange Teil)
r(170, 'llvm', 'llvm-project-23.1.5.src', r'''
# nur X86, nur libLLVM (fuer llvmpipe in Mesa); ohne Tests/Doku. Speicher: wenige Compile-Jobs.
export CXXFLAGS="$CXXFLAGS --param ggc-min-expand=20 --param ggc-min-heapsize=65536"
cmake -S llvm -B build -G Ninja -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_INSTALL_LIBDIR=lib -DLLVM_TARGETS_TO_BUILD=X86 \
  -DLLVM_BUILD_LLVM_DYLIB=ON -DLLVM_LINK_LLVM_DYLIB=ON -DLLVM_ENABLE_RTTI=OFF \
  -DLLVM_INCLUDE_TESTS=OFF -DLLVM_INCLUDE_EXAMPLES=OFF -DLLVM_INCLUDE_BENCHMARKS=OFF \
  -DLLVM_INCLUDE_DOCS=OFF -DLLVM_ENABLE_BINDINGS=OFF \
  -DLLVM_ENABLE_ZLIB=ON -DLLVM_ENABLE_ZSTD=ON -DLLVM_ENABLE_LIBXML2=OFF \
  -DLLVM_ENABLE_TERMINFO=OFF -DLLVM_ENABLE_FFI=OFF -DLLVM_ENABLE_LIBEDIT=OFF \
  -DLLVM_PARALLEL_COMPILE_JOBS=${LLVM_JOBS:-6} -DLLVM_PARALLEL_LINK_JOBS=2 -Wno-dev
ninja -C build
ninja -C build install
llvm-config --version; llvm-config --shared-mode
''')

r(175, 'mesa', 'mesa-26.3.1', r'''
# Wayland-only; Software-Rendering (llvmpipe) + virgl fuer virtio-gpu mit 3D-Beschleunigung im Host
ms -Dplatforms=wayland -Dgallium-drivers=llvmpipe,softpipe,virgl -Dvulkan-drivers= \
   -Dglx=disabled -Dgbm=enabled -Degl=enabled -Dgles1=disabled -Dgles2=enabled -Dopengl=true \
   -Dllvm=enabled -Dshared-llvm=enabled -Dcpp_rtti=false -Dglvnd=disabled -Dzstd=enabled \
   -Dvalgrind=disabled -Dlibunwind=disabled -Dlmsensors=disabled -Dbuild-tests=false \
   -Dgallium-va=disabled -Dgallium-vdpau=disabled -Dgallium-xa=disabled -Dgallium-opencl=disabled \
   -Dgallium-rusticl=false -Dxlib-lease=disabled -Dselinux=false -Dvideo-codecs=
ls /usr/lib/libEGL.so* /usr/lib/libgbm.so* /usr/lib/libGLESv2.so* /usr/lib/libgallium* /usr/lib/gbm/ 2>&1 | head -n 30 || true
''')

# ------------------------------------------------------------------ Hyprland-Abhaengigkeiten
r(180, 'abseil-cpp', 'abseil-cpp-20260817.0',
  'cm -DCMAKE_CXX_STANDARD=17 -DABSL_PROPAGATE_CXX_STD=ON -DABSL_BUILD_TESTING=OFF -DBUILD_SHARED_LIBS=ON -DABSL_ENABLE_INSTALL=ON')
r(185, 're2', 're2-2025-11-05', 'cm -DBUILD_SHARED_LIBS=ON -DRE2_BUILD_TESTING=OFF -DRE2_USE_ICU=OFF')
r(190, 'muparser', 'muparser-2.3.5', 'cm -DBUILD_SHARED_LIBS=ON -DENABLE_SAMPLES=OFF -DENABLE_OPENMP=OFF')
r(195, 'tomlplusplus', 'tomlplusplus-3.5.1', 'ms -Dbuild_tests=false -Dbuild_examples=false')
r(200, 'pugixml', 'pugixml-1.16', 'cm -DBUILD_SHARED_LIBS=ON -DPUGIXML_BUILD_TESTS=OFF')
r(205, 'lua', 'lua-5.5.1', r'''
make -C src -j"$J" linux MYCFLAGS="-fPIC"
make INSTALL_TOP=/usr install
cat > /usr/lib/pkgconfig/lua.pc <<'EOT'
prefix=/usr
libdir=${prefix}/lib
includedir=${prefix}/include

Name: Lua
Description: An Extensible Extension Language
Version: 5.5.1
Libs: -L${libdir} -llua -lm -ldl
Cflags: -I${includedir}
EOT
pkg-config --modversion lua
''')
r(210, 'libogg', 'libogg-1.3.6', 'ac')
r(211, 'libvorbis', 'libvorbis-1.3.7', 'ac')
r(212, 'libcanberra', 'libcanberra-0.30', r'''
ac --disable-oss --disable-alsa --disable-pulse --disable-gstreamer --disable-gtk --disable-gtk3 \
   --disable-udev --disable-tdb --disable-lynx
''')
r(215, 'libei', 'libei-1.6.0', 'ms -Dtests=disabled -Ddocumentation= -Dliboeffis=disabled')

# ------------------------------------------------------------------ Hyprland selbst
r(220, 'hyprwayland-scanner', 'hyprwayland-scanner-0.4.6', 'cm')
r(225, 'hyprutils', 'hyprutils-0.14.4', 'cm')
r(228, 'hyprwire', 'hyprwire-0.3.1', 'cm')   # hyprctl braucht hyprwire
r(230, 'hyprlang', 'hyprlang-0.6.8', 'cm')
r(235, 'hyprland-protocols', 'hyprland-protocols-0.8.0', 'cm')
r(240, 'hyprgraphics', 'hyprgraphics-0.7.0', 'cm')
r(245, 'hyprcursor', 'hyprcursor-0.1.14', 'cm')
r(250, 'aquamarine', 'aquamarine-0.16.0', 'cm')
# (hyprtoolkit/hyprtoolkit-lua: Hyprland 0.57.2 braucht sie nicht - nur die separaten GUI-Hilfsprogramme)
r(262, 'glslang', 'glslang-16.7.0',
  'cm -DENABLE_OPT=OFF -DBUILD_EXTERNAL=OFF -DENABLE_GLSLANG_BINARIES=OFF -DGLSLANG_TESTS=OFF -DBUILD_SHARED_LIBS=ON')
r(265, 'glaze', 'glaze-7.2.0', 'cm -Dglaze_DEVELOPER_MODE=OFF -Dglaze_BUILD_EXAMPLES=OFF')
r(270, 'hyprland', 'Hyprland-0.57.2', r'''
export J=6
cm -DNO_XWAYLAND=ON -DNO_UWSM=ON -DNO_HYPRPM=ON
ls -la /usr/bin/Hyprland /usr/bin/hyprctl /usr/bin/start-hyprland 2>&1 | head
''')

# ------------------------------------------------------------------ Icons, Schriften, Terminal
r(275, 'swaybg', 'swaybg-1.2.2', 'ms -Dman-pages=disabled -Dgdk-pixbuf=disabled')
r(280, 'hicolor-icon-theme', 'hicolor-icon-theme-0.18', 'ms')
r(285, 'fonts', '', r'''
rm -rf /tmp/nf; install -d /tmp/nf /usr/share/fonts/TTF
tar -xf /sources/dejavu-fonts-ttf-2.37.tar.bz2 -C /tmp/nf
t=/tmp/nf/dejavu-fonts-ttf-2.37/ttf
install -m644 $t/DejaVuSans{,-Bold,-Oblique,-BoldOblique}.ttf $t/DejaVuSansMono{,-Bold,-Oblique,-BoldOblique}.ttf \
        $t/DejaVuSerif{,-Bold}.ttf /usr/share/fonts/TTF/
rm -rf /tmp/nf; install -d /tmp/nf
tar -xf /sources/JetBrainsMono-nerd-3.5.1.tar.xz -C /tmp/nf
ls /tmp/nf | head -n 12
install -m644 /tmp/nf/JetBrainsMonoNerdFont-{Regular,Bold,Italic,BoldItalic}.ttf \
        /tmp/nf/JetBrainsMonoNerdFontMono-Regular.ttf /usr/share/fonts/TTF/
rm -rf /tmp/nf
fc-cache -f; fc-list | wc -l
''')
r(290, 'tllist', 'tllist-1.1.0', 'ms -Dtests=false')
r(291, 'fcft', 'fcft-3.3.3',
  'ms -Ddocs=disabled -Dgrapheme-shaping=disabled -Drun-shaping=disabled -Dsvg-backends= -Dexamples=false -Dtest-text-shaping=false')
r(292, 'foot', 'foot-1.28.0',
  'ms -Ddocs=disabled -Dtests=false -Dime=false -Dgrapheme-clustering=disabled -Dthemes=false')

# ------------------------------------------------------------------ schreiben
for f in glob.glob(os.path.join(HERE, 'B-[0-9][0-9][0-9]-*.sh')):
    os.remove(f)
for num in sorted(R):
    name, pkg, body = R[num]
    head = '#!/bin/bash\n' + ('# PKG: %s\n' % pkg if pkg else '') + 'source /recipes/stage3/lib-B.sh\n'
    with open(os.path.join(HERE, 'B-%03d-%s.sh' % (num, name)), 'w') as f:
        f.write(head + body + '\n')
print(len(R), 'Rezepte geschrieben')
