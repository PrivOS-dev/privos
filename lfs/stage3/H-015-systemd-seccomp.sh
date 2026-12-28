#!/bin/bash
# PKG: systemd-261.2
# systemd once more, now that libseccomp is there (the LFS book builds it without). Only with it do these lines of a service do anything:
# SystemCallFilter, SystemCallArchitectures, RestrictAddressFamilies, RestrictNamespaces, RestrictRealtime, RestrictSUIDSGID,
# LockPersonality, MemoryDenyWriteExecute. Without it systemd ignores them and says nothing. All the rest is as in recipes/08-77: what meson
# would find in addition by now (the libraries of the desktop) stays off, and /etc, which is ours, is left alone.
sed -e 's/GROUP="render"/GROUP="video"/' -e 's/GROUP="sgx", //' -i rules.d/50-udev-default.rules.in
off=$(systemctl --version | grep -oE '(^| )-[A-Z0-9_]+' | tr -d ' ' | tr '\n' ' ')
echo "off before: $off"
o=()
for f in pam audit selinux apparmor gcrypt gnutls libcurl elfutils libfido2 libidn2 libcryptsetup libcryptsetup-plugins pwquality passwdqc p11kit qrencode \
         tpm2 bpf-framework xkbcommon libarchive microhttpd glib; do
  grep -q "^option('$f'" meson_options.txt && o+=(-D "$f=disabled")
done
mkdir -p build && cd build
meson setup .. --prefix=/usr --buildtype=release -D default-dnssec=no -D firstboot=false -D install-tests=false -D ldconfig=false -D sysusers=false \
  -D rpmmacrosdir=no -D homed=disabled -D man=disabled -D mode=release -D pamconfdir=no -D dev-kvm-mode=0660 -D nobody-group=nogroup \
  -D sysupdate=disabled -D ukify=disabled -D docdir=/usr/share/doc/systemd-261.2 -D seccomp=enabled "${o[@]}" > setup.log
ninja > ninja.log
rm -rf /tmp/systemd-new
DESTDIR=/tmp/systemd-new ninja install > install.log
(cd /tmp/systemd-new && find usr -not -type d | LC_ALL=C sort) | while read -r f; do [ -e "/$f" ] || [ -L "/$f" ] || echo "new file: /$f"; done | head -n 40
now=$(LD_LIBRARY_PATH=/tmp/systemd-new/usr/lib/systemd:/tmp/systemd-new/usr/lib /tmp/systemd-new/usr/bin/systemctl --version | grep -oE '(^| )-[A-Z0-9_]+' | tr -d ' ' | tr '\n' ' ')
echo "off now:    $now"
[ "$now" = "${off/-SECCOMP /}" ]
cp -a --remove-destination /tmp/systemd-new/usr/. /usr/
rm -rf /tmp/systemd-new
systemctl --version | grep -o '+SECCOMP'
