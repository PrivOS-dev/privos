#!/usr/bin/env python3
"""Writes the recipes stage3/G-NNN-name.sh: the web browser (Zen Browser, its own prebuilt Linux build), the PulseAudio client
library for sound (with libsndfile), the emoji and CJK fonts and the GTK 3 stack that the browser's binary is linked against.

    python3 -I stage3/gen-G.py

Why GTK: the browser's libxul.so (Gecko, like Mozilla's own builds) needs libgtk-3, libgdk-3, libatk-1.0, libgdk_pixbuf-2.0 and a handful of X11 client libraries
(libXext, libXi, libXrandr, libXcomposite, libXdamage) even when it runs on Wayland. The image had none of them (it has glib,
cairo, pango, fontconfig, freetype, harfbuzz, libX11, libxcb, Wayland, xkbcommon, D-Bus, ALSA and Mesa already).
The numbers are fixed (dependency order, gaps for later additions); a recipe runs once (marker in rootfs/.state).
Every recipe gets "# PKG: <tarball without .tar.*>" (run-recipe.sh unpacks it and changes into it) and loads stage3/lib-B.sh
(ms = meson, cm = cmake, ac = autotools). The sources come from stage3/fetch-G.sh.
"""
import glob, os
HERE = os.path.dirname(os.path.abspath(__file__))
R = {}


def r(num, name, pkg, body):
    assert num not in R, num
    R[num] = (name, pkg, body.strip('\n'))


# ------------------------------------------------------------------ X11 client libraries that GTK 3 and the browser link against
# (no X server: Hyprland is built without XWayland; these are only client-side libraries, like libXcursor in group B)
XOPTS = '--disable-specs --without-xmlto --without-fop --without-xsltproc'
r(10, 'libXext', 'libXext-1.3.7', 'ac ' + XOPTS)
r(11, 'libXi', 'libXi-1.8.4', 'ac ' + XOPTS)
r(12, 'libXrandr', 'libXrandr-1.5.5', 'ac')
r(13, 'libXcomposite', 'libXcomposite-0.4.7', 'ac')
r(14, 'libXdamage', 'libXdamage-1.1.7', 'ac')
r(15, 'libXinerama', 'libXinerama-1.1.6', 'ac')

# ------------------------------------------------------------------ GTK 3 and what it needs
r(16, 'cairo-xlib', 'cairo-1.18.6', r'''
# cairo again, now with the Xlib surface: GTK 3's X11 back end draws through it, and the browser's libxul needs that back end's
# symbols (it is linked with -z now) even when it runs on Wayland. Same options as stage3/B-060-cairo.sh except xlib=enabled;
# same version and ABI, the library only gets more symbols (and needs libX11/libXrender/libXext, which the image has now).
ms -Dtests=disabled -Dxlib=enabled -Dxcb=disabled -Dxlib-xcb=disabled -Dquartz=disabled \
   -Dgtk2-utils=disabled -Dspectre=disabled -Dsymbol-lookup=disabled -Dtee=disabled \
   -Dzlib=enabled -Dpng=enabled -Dfontconfig=enabled -Dfreetype=enabled -Dglib=enabled
pkg-config --modversion cairo-xlib
''')
r(20, 'libepoxy', 'libepoxy-1.5.10', r'''
# OpenGL function loader of GTK 3. GLX is switched on only because GTK 3's X11 back end includes <epoxy/glx.h>: epoxy loads
# libGL lazily when something asks for GLX, and nothing does here (Mesa has no GLX and no libGL; the Wayland back end uses EGL)
ms -Dtests=false -Ddocs=false -Dglx=yes -Degl=yes -Dx11=true
pkg-config --modversion epoxy
''')
r(25, 'at-spi2-core', 'at-spi2-core-2.62.2', r'''
# libatk-1.0 and libatk-bridge-2.0 (GTK 3 links against both) and the accessibility bus. No X11 part, no systemd user units,
# the bus is the plain dbus-daemon. The session starts no accessibility bus launcher; the browser wrapper sets GTK_A11Y=none.
ms -Dx11=disabled -Dintrospection=disabled -Ddocs=false -Dgtk2_atk_adaptor=false \
   -Ddefault_bus=dbus-daemon -Ddbus_daemon=/usr/bin/dbus-daemon -Duse_systemd=false
pkg-config --modversion atk atk-bridge-2.0 atspi-2
''')
r(30, 'shared-mime-info', 'shared-mime-info-2.4', r'''
# the file type database of GIO/GTK (update-mime-database builds /usr/share/mime/mime.cache); gdk-pixbuf's build wants it
ms -Dupdate-mimedb=true -Dbuild-tests=false -Dbuild-translations=false
ls -la /usr/share/mime/mime.cache
''')
r(35, 'gdk-pixbuf', 'gdk-pixbuf-2.44.8', r'''
# PNG, JPEG and GIF are built into the library (no loaders.cache, no loader modules); no TIFF, no glycin, no weak loaders.
# SVG icons would need librsvg's pixbuf loader (not built here: it needs the Rust crates again).
ms -Dpng=enabled -Djpeg=enabled -Dgif=enabled -Dtiff=disabled -Dglycin=disabled -Dandroid=disabled -Dothers=disabled \
   -Dbuiltin_loaders=all -Dintrospection=disabled -Dman=false -Dtests=false -Dinstalled_tests=false \
   -Dthumbnailer=disabled -Dgtk_doc=false -Ddocumentation=false -Dgio_sniffing=true
pkg-config --modversion gdk-pixbuf-2.0
''')
r(40, 'gtk3', 'gtk-3.24.52', r'''
# X11 and Wayland back ends (the browser picks Wayland itself when WAYLAND_DISPLAY is set); file printing only (no CUPS),
# no demos/tests/docs/introspection, no cloud providers/tracker
ms -Dx11_backend=true -Dwayland_backend=true -Dbroadway_backend=false -Dxinerama=yes \
   -Dprint_backends=file -Dcolord=no -Dcloudproviders=false -Dtracker3=false -Dprofiler=false \
   -Dintrospection=false -Dgtk_doc=false -Dman=false -Ddemos=false -Dexamples=false -Dtests=false \
   -Dinstalled_tests=false -Dbuiltin_immodules=backend
glib-compile-schemas /usr/share/glib-2.0/schemas
gtk-query-immodules-3.0 --update-cache || true
ldconfig
pkg-config --modversion gtk+-3.0
echo "--- libraries that libgtk-3 cannot find (must be empty):"; ldd /usr/lib/libgtk-3.so.0 | grep "not found" || echo none
''')

# ------------------------------------------------------------------ sound: the PulseAudio client library (and libsndfile, which its build wants)
# Browsers built from Mozilla's code play sound on Linux only through the PulseAudio client library: the audio code (cubeb) opens
# libpulse.so.0 and has no other back end here (measured with Firefox ESR 153 on 2026-12-25: without the library the page tone never
# reached the sound card). The server is PipeWire's pipewire-pulse (started by privos-audio); this library only speaks its protocol.
r(42, 'libsndfile', 'libsndfile-1.2.2', r"""
# PulseAudio's meson.build asks for libsndfile >= 1.0.20 even when only the client library is built. No FLAC, Vorbis, Opus or MPEG
# back ends (--disable-external-libs): WAV, AIFF and the other built-in formats are all that anything here reads.
# libsndfile 1.2.2's ALAC code declares its own enum "bool" with the constants false/true: GCC 15 compiles C as C23 by default, where those are keywords
CFLAGS="$CFLAGS -std=gnu17" ac --disable-external-libs --disable-mpeg --disable-sqlite --disable-alsa --disable-full-suite --disable-octave --disable-bow-docs
pkg-config --modversion sndfile
""")
r(44, 'pulseaudio-client', 'pulseaudio-17.0', r"""
# Only the client libraries (libpulse, libpulse-simple) and the small command line tools (pactl, pacat, ...): -Ddaemon=false builds no
# sound server (no modules, no libltdl, no tdb database). Every optional feature is off: the library then needs libc, libm and its own
# libpulsecommon, nothing else.
ms -Ddaemon=false -Dclient=true -Ddoxygen=false -Dman=false -Dtests=false \
   -Dasyncns=disabled -Davahi=disabled -Dbluez5=disabled -Dbluez5-gstreamer=disabled -Dconsolekit=disabled -Ddbus=disabled \
   -Delogind=disabled -Dfftw=disabled -Dglib=disabled -Dgsettings=disabled -Dgstreamer=disabled -Dgtk=disabled -Djack=disabled \
   -Dlirc=disabled -Dopenssl=disabled -Dorc=disabled -Doss-output=disabled -Dsoxr=disabled -Dspeex=disabled -Dsystemd=disabled \
   -Dtcpwrap=disabled -Dudev=disabled -Dvalgrind=disabled -Dx11=disabled -Dwebrtc-aec=disabled
# a client that cannot reach a server must not try to start one (there is no pulseaudio program here; PipeWire is the server)
if [ -e /etc/pulse/client.conf ]; then
  grep -q '^autospawn' /etc/pulse/client.conf && sed -i 's/^;\? *autospawn *=.*/autospawn = no/' /etc/pulse/client.conf || echo 'autospawn = no' >> /etc/pulse/client.conf
fi
ldconfig
pkg-config --modversion libpulse
ls -la /usr/lib/libpulse.so.0
echo "--- libraries that libpulse cannot find (must be empty):"; ldd /usr/lib/libpulse.so.0 | grep "not found" || echo none
""")

# ------------------------------------------------------------------ fonts: colour emoji and CJK (without them the browser draws empty boxes)
r(46, 'fonts-noto', None, r"""
# Noto Color Emoji (SIL OFL 1.1, release v2.051, the bitmap flavour: FreeType draws it through libpng) and Noto Sans CJK Regular (SIL OFL 1.1,
# release Sans2.004, one .ttc with the Japanese, Korean, Simplified and Traditional Chinese faces). The files come from stage3/fetch-G.sh.
install -d -m755 /usr/share/fonts/noto
install -m644 /sources/NotoColorEmoji-v2.051.ttf /usr/share/fonts/noto/NotoColorEmoji.ttf
install -m644 /sources/NotoSansCJK-Regular-Sans2.004.ttc /usr/share/fonts/noto/NotoSansCJK-Regular.ttc
fc-cache -f /usr/share/fonts
fc-list | grep -i noto | cut -d: -f1-2
echo "--- bitmap font rules of fontconfig (an emoji font is a bitmap font):"; ls /etc/fonts/conf.d | grep -i bitmap
# The OFL wants the copyright notice and the licence to go with the fonts: the notice lists what the fonts say about themselves (the strings in
# their own "name" tables), and the licence text is the copy that the systemd sources bring (it is the same standard text).
install -d -m755 /usr/share/licenses/noto-fonts
python3 -I - /usr/share/fonts/noto/NotoColorEmoji.ttf /usr/share/fonts/noto/NotoSansCJK-Regular.ttc > /usr/share/licenses/noto-fonts/NOTICE <<'PY'
import struct, sys

def names(data, base):
    nt = struct.unpack('>H', data[base + 4:base + 6])[0]
    out = {}
    for i in range(nt):
        tag, _, off, ln = struct.unpack('>4sIII', data[base + 12 + 16 * i:base + 28 + 16 * i])
        if tag != b'name':
            continue
        fmt, cnt, so = struct.unpack('>HHH', data[off:off + 6])
        for r in range(cnt):
            p, e, l, nid, ln2, o = struct.unpack('>6H', data[off + 6 + 12 * r:off + 18 + 12 * r])
            raw = data[off + so + o:off + so + o + ln2]
            s = raw.decode('utf-16-be', 'replace') if p in (0, 3) else raw.decode('mac-roman', 'replace') if p == 1 else ''
            if s and (nid not in out or (p == 3 and l == 0x409)):
                out[nid] = s
    return out

print("Noto Color Emoji and Noto Sans CJK (in /usr/share/fonts/noto/)\n")
print("Both fonts are free software under the SIL Open Font License, Version 1.1 (the text is in OFL-1.1.txt next to this file).")
print("What the fonts say about themselves (copied from their own name tables):\n")
for path in sys.argv[1:]:
    data = open(path, 'rb').read()
    offs = struct.unpack('>%dI' % struct.unpack('>I', data[8:12])[0], data[12:12 + 4 * struct.unpack('>I', data[8:12])[0]]) if data[:4] == b'ttcf' else (0,)
    seen = set()
    for o in offs:
        nm = names(data, o)
        key = (nm.get(0), nm.get(14))
        if key in seen:
            continue
        seen.add(key)
        print("%s\n  copyright: %s\n  licence:   %s\n" % (path.rsplit('/', 1)[-1], nm.get(0, '?'), nm.get(14, '?')))
PY
cp "$(find /usr/share/doc -name OFL-1.1.txt | head -n 1)" /usr/share/licenses/noto-fonts/OFL-1.1.txt
chmod 644 /usr/share/licenses/noto-fonts/*
head -n 12 /usr/share/licenses/noto-fonts/NOTICE; wc -l /usr/share/licenses/noto-fonts/OFL-1.1.txt
""")

# ------------------------------------------------------------------ Zen itself
r(50, 'zen', 'zen-1.28b', r"""
# Zen Browser's own build for Linux x86_64 (the tarball of its GitHub release 1.28b, Gecko 162.0.2). There is NO signature and no build
# attestation for it: stage3/fetch-G.sh only checks the SHA-256 that GitHub's API shows for the file. It is installed as it is: PrivOS does
# not patch or rebuild it. The settings (policies, autoconfig, launcher, wrapper) come from stage2/93-browser.sh.
# Cwd is the unpacked "zen" directory.
rm -rf /usr/lib/zen
install -d -m755 /usr/lib/zen
cp -a --no-preserve=ownership . /usr/lib/zen/
chown -R 0:0 /usr/lib/zen; chmod -R go-w,a+rX /usr/lib/zen
# Not needed (and not wanted) in an OS that is updated as a whole and sends nothing to the browser's makers:
#   updater    the in-place updater (updates are switched off by policy; the OS is replaced as a whole)
#   pingsender sends the telemetry "shutdown ping" (telemetry is off)
rm -f /usr/lib/zen/updater /usr/lib/zen/pingsender
# The browser that Zen replaced (Firefox ESR, until 2026-12-25): nothing of it stays in the image
rm -rf /usr/lib/firefox
rm -f /usr/bin/firefox /usr/share/applications/firefox.desktop /usr/share/icons/hicolor/*/apps/firefox.png \
      /etc/privos/box/browser.d/20-firefox.conf /recipes/stage3/G-050-firefox.sh /.state/G-050-firefox.sh.done
du -sh /usr/lib/zen
echo "--- libraries that Zen cannot find (must be empty):"
for f in /usr/lib/zen/zen-bin /usr/lib/zen/*.so /usr/lib/zen/gmp-clearkey/0.1/*.so /usr/lib/zen/gfxtest; do
  # (the browser's own libraries - NSS, NSPR, libmozgtk ... - sit next to the program and are loaded from there in the order of
  # dependentlibs.list, so ldd on a single library lists them as "not found": they are not the missing ones)
  ldd "$f" 2>&1 | sed -n 's/^[[:space:]]*\(.*\) => not found$/\1/p' | while read -r n; do
    [ -e "/usr/lib/zen/$n" ] || echo "MISSING for $f: $n"
  done
done
echo "--- end"
""")

# ------------------------------------------------------------------ write
for f in glob.glob(os.path.join(HERE, 'G-[0-9][0-9][0-9]-*.sh')):
    os.remove(f)
for num in sorted(R):
    name, pkg, body = R[num]
    head = '#!/bin/bash\n' + ('# PKG: %s\n' % pkg if pkg else '') + 'source /recipes/stage3/lib-B.sh\n'
    with open(os.path.join(HERE, 'G-%03d-%s.sh' % (num, name)), 'w') as f:
        f.write(head + body + '\n')
print(len(R), 'recipes written')
