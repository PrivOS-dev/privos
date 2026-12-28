#!/usr/bin/env python3
"""screensmod.py OUTDIR - builds a test module: a graphics card with four monitors that exist only inside the kernel.

QEMU's own second graphics card stays black with Hyprland, and a Hyprland "headless" output skips what a real monitor needs: the kernel
that reports a connector, the monitor's description (EDID: maker, model, sizes, refresh rates) and the message that something was plugged
in or out. The kernel has a driver for exactly that (vkms, Virtual Kernel Mode Setting), but the PrivOS kernel does not contain it, and
should not. So this builds it from the kernel's own source tree (LFS/sources/linux-VERSION, which must still be there after the kernel
was built), signed with the key of that build, for a test machine only: no image ever holds it. Two things are changed in the copy: the
connectors are called DP-1, HDMI-A-1, DP-2 and HDMI-A-2 as on a real card, and each one describes a monitor (SCREENS below). The bits
of /sys/module/vkms/parameters/test_other exchange monitors: bit 1 = the monitor at HDMI-A-1 is the next one of the list (that of DP-2).

    from screensmod import build, SCREENS, SETUP
    build(outdir)            -> path of a tar file with vkms.ko and setup.sh (give it to the test machine as a second disk)
    build(outdir, 'NAME')    the same card, but it has a drawing part of its own, too (a render node, as every real card has), and its driver calls itself
                             NAME. Mesa knows no such card: this is what a computer looks like whose graphics card has no driver for drawing (gfxdrawtest.py)
"""
import os
import re
import struct
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)

# connector, model name, serial number, millimetres, [(width, height, refresh, blanking: h total extra, h front, h sync, v extra, v front, v sync)]: the first is the
# one the monitor prefers. Invented monitors ("TST"); the timings are the usual ones (CVT with reduced blanking, and the old VESA ones).
SCREENS = [
    ('DP-1', 'Test 24', 'T0000001', (531, 299), [(1920, 1080, 60, 160, 48, 32, 31, 3, 5), (1920, 1080, 144, 160, 48, 32, 77, 3, 5)]),
    ('HDMI-A-1', 'Test 27', 'T0000002', (597, 336), [(2560, 1440, 60, 160, 48, 32, 41, 3, 5)]),
    ('DP-2', 'Test 19', 'T0000003', (376, 301), [(1280, 1024, 60, 408, 48, 112, 42, 1, 3), (1280, 1024, 75, 408, 16, 144, 42, 1, 3)]),
    ('HDMI-A-2', 'Test 32', 'T0000004', (708, 398), [(3840, 2160, 60, 160, 48, 32, 62, 3, 5)]),
]
TYPES = {'DP': 'DRM_MODE_CONNECTOR_DisplayPort', 'HDMI-A': 'DRM_MODE_CONNECTOR_HDMIA'}


def edid(model, serial, size, modes):
    """the 128 bytes in which a monitor describes itself (EDID 1.4)"""
    def timing(w, h, hz, hb, hf, hs, vb, vf, vs):
        return struct.pack('<H', round((w + hb) * (h + vb) * hz / 10000)) + bytes([
            w & 255, hb & 255, (w >> 8) << 4 | hb >> 8, h & 255, vb & 255, (h >> 8) << 4 | vb >> 8,
            hf & 255, hs & 255, (vf & 15) << 4 | vs & 15, (hf >> 8) << 6 | (hs >> 8) << 4 | (vf >> 4) << 2 | vs >> 4,
            size[0] & 255, size[1] & 255, (size[0] >> 8) << 4 | size[1] >> 8, 0, 0, 0x1A])

    def text(kind, value):
        return bytes([0, 0, 0, kind, 0]) + (value.encode() + b'\n').ljust(13)[:13]

    maker = [ord(c) - 64 for c in 'TST']
    b = bytes.fromhex('00ffffffffffff00') + struct.pack('>H', maker[0] << 10 | maker[1] << 5 | maker[2])
    b += struct.pack('<HI', int(model.split()[1]), int(serial[1:])) + bytes([1, 2024 - 1990, 1, 4, 0xA5, size[0] // 10, size[1] // 10, 120, 0x06])
    b += bytes.fromhex('ee91a3544c99260f5054') + bytes([0x21, 0x08, 0]) + b'\x01\x01' * 8
    parts = [timing(*m) for m in modes[:2]] + [text(0xFC, model), text(0xFF, serial)]
    while len(parts) < 4:
        parts.append(bytes([0, 0, 0, 0x10, 0]) + bytes(13))
    b += b''.join(parts) + b'\0'
    return b + bytes([-sum(b) & 255])


SETUP = r"""#!/bin/sh
# makes the graphics card with four connectors; the arguments are the numbers (0 to 3) of those that have a monitor from the start
set -e
modprobe configfs
mountpoint -q /sys/kernel/config || mount -t configfs none /sys/kernel/config
insmod "$(dirname "$0")/vkms.ko" create_default_dev=0 test_other=${OTHER:-0}
D=/sys/kernel/config/vkms/test
mkdir $D
for i in 0 1 2 3; do
  mkdir $D/crtcs/k$i $D/planes/p$i $D/planes/c$i $D/encoders/e$i $D/connectors/n$i
  echo 1 > $D/planes/p$i/type
  echo 2 > $D/planes/c$i/type
  ln -s $D/crtcs/k$i $D/planes/p$i/possible_crtcs/k$i
  ln -s $D/crtcs/k$i $D/planes/c$i/possible_crtcs/k$i
  ln -s $D/crtcs/k$i $D/encoders/e$i/possible_crtcs/k$i
  ln -s $D/encoders/e$i $D/connectors/n$i/possible_encoders/e$i
  echo 2 > $D/connectors/n$i/status
done
for i; do echo 1 > $D/connectors/n$i/status; done
echo 1 > $D/enabled
sleep 1
for c in /sys/class/drm/card*-DP-1; do basename "$c" | sed 's/-.*//'; done
"""


def patched(src):
    """the driver's connector file -> with our names and monitors"""
    def edit(old, new):
        nonlocal src
        if src.count(old) != 1:
            sys.exit('vkms_connector.c looks different in this kernel: %r' % old[:60])
        src = src.replace(old, new)
    edit('static int vkms_conn_get_modes(struct drm_connector *connector)\n{\n\tint count;\n',
         '#include <linux/moduleparam.h>\nstatic const u8 test_edid[][128] = {\n%s};\nstatic const int test_type[] = { %s };\n'
         'static unsigned int test_other;\nmodule_param(test_other, uint, 0644);\n\n'
         'static int vkms_conn_get_modes(struct drm_connector *connector)\n{\n\tint count;\n'
         '\tunsigned int nr = connector->index + (test_other >> connector->index & 1);\n'
         '\tconst struct drm_edid *edid = drm_edid_alloc(test_edid[nr %% ARRAY_SIZE(test_edid)], 128);\n\n'
         '\tdrm_edid_connector_update(connector, edid);\n\tcount = drm_edid_connector_add_modes(connector);\n\tdrm_edid_free(edid);\n'
         '\tif (count)\n\t\treturn count;\n'
         % (''.join('\t{ %s },\n' % ', '.join('0x%02x' % v for v in edid(*s[1:])) for s in SCREENS),
            ', '.join(TYPES[re.sub(r'-\d+$', '', s[0])] for s in SCREENS)))
    edit('\tstruct vkms_connector *connector;\n\tint ret;\n', '\tstruct vkms_connector *connector;\n\tstatic unsigned int made;\n\tint ret;\n')
    edit('DRM_MODE_CONNECTOR_VIRTUAL, NULL', 'test_type[made++ % ARRAY_SIZE(test_type)], NULL')
    return src


BUILD = r"""
set -e
S=/sources/$KERNEL
mount --rbind /dev "$ROOT/dev"; mount -t tmpfs tmpfs "$ROOT/run"
mkdir "$ROOT/run/vkms"; cp "$ROOT$S"/drivers/gpu/drm/vkms/*.[ch] "$ROOT/run/vkms/"; cp "$OUT/vkms_connector.c" "$OUT/vkms_drv.c" "$ROOT/run/vkms/"
grep -v KUNIT "$ROOT$S/drivers/gpu/drm/vkms/Makefile" | sed 's/\$(CONFIG_DRM_VKMS)/m/' > "$ROOT/run/vkms/Makefile"
chroot "$ROOT" /usr/bin/env -i HOME=/root PATH=/usr/bin:/usr/sbin LC_ALL=POSIX S=$S /usr/bin/bash -ec '
  make -j4 -C $S M=/run/vkms modules; cd /run/vkms; strip -g vkms.ko
  $S/scripts/sign-file sha512 $S/certs/signing_key.pem $S/certs/signing_key.x509 vkms.ko'
cp "$ROOT/run/vkms/vkms.ko" "$OUT/vkms.ko"
"""


def build(out, card=None):
    """-> OUT/screens.tar, or None when this computer has no built kernel tree"""
    os.makedirs(out, exist_ok=True)
    out = os.path.abspath(out)
    root = os.path.join(LFS, 'rootfs')
    trees = [d for d in (os.listdir(os.path.join(root, 'sources')) if os.path.isdir(os.path.join(root, 'sources')) else [])
             if re.fullmatch(r'linux-[\d.]+', d) and os.path.exists(os.path.join(root, 'sources', d, 'Module.symvers'))]
    if not trees:
        return None
    with open(os.path.join(root, 'sources', trees[-1], 'drivers/gpu/drm/vkms/vkms_connector.c'), encoding='utf-8') as f:
        src = patched(f.read())
    with open(os.path.join(out, 'vkms_connector.c'), 'w', encoding='utf-8') as f:
        f.write(src)
    with open(os.path.join(root, 'sources', trees[-1], 'drivers/gpu/drm/vkms/vkms_drv.c'), encoding='utf-8') as f:
        src = f.read()
    if card:
        for old, new in (('DRIVER_MODESET | DRIVER_ATOMIC | DRIVER_GEM,', 'DRIVER_MODESET | DRIVER_ATOMIC | DRIVER_GEM | DRIVER_RENDER,'), ('= DRIVER_NAME,', '= "%s",' % card)):
            if src.count(old) != 1:
                sys.exit('vkms_drv.c looks different in this kernel: %r' % old)
            src = src.replace(old, new)
    with open(os.path.join(out, 'vkms_drv.c'), 'w', encoding='utf-8') as f:
        f.write(src)
    r = subprocess.run(['unshare', '--map-root-user', '--map-auto', '--mount', '--pid', '--fork', '--kill-child', '--mount-proc=' + root + '/proc',
                        'bash', '-c', BUILD], env=dict(os.environ, ROOT=root, OUT=out, KERNEL=trees[-1]), capture_output=True, text=True)
    if r.returncode:
        sys.exit('the test module could not be built:\n' + (r.stdout + r.stderr)[-3000:])
    with open(os.path.join(out, 'setup.sh'), 'w', encoding='utf-8') as f:
        f.write(SETUP)
    tar = os.path.join(out, 'screens.tar')
    with tarfile.open(tar, 'w', format=tarfile.USTAR_FORMAT) as t:
        for n in ('vkms.ko', 'setup.sh'):
            t.add(os.path.join(out, n), n, filter=lambda i: (setattr(i, 'uname', ''), setattr(i, 'gname', ''), setattr(i, 'uid', 0), setattr(i, 'gid', 0), i)[-1])
    return tar


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(build(sys.argv[1]) or 'no built kernel tree in rootfs/sources: nothing done')
