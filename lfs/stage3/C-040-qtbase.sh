#!/bin/bash
# PKG: qtbase-everywhere-src-6.12.1
source /recipes/stage3/lib-B.sh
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
