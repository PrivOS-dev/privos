#!/bin/bash
# Stufe 3: Zusatzpakete (Tor/Firewall, spaeter Grafik/Hyprland). usage: ./stage3.sh A
set -euo pipefail
cd "$(dirname "$0")"; HERE=$PWD; source config.env
# Haertung fuer alles ab Stufe 3B (Stufe A ist schon gebaut): Fortify 3, Stack-Clash, CET, Full RELRO
export HARDEN_C="-O2 -pipe -fno-plt -Wp,-D_FORTIFY_SOURCE=3 -Wformat -fstack-clash-protection -fcf-protection"
export HARDEN_L="-Wl,-O1 -Wl,--sort-common -Wl,--as-needed -Wl,-z,relro -Wl,-z,now"
ns() {
  unshare --map-root-user --map-auto --mount --pid --uts --fork --kill-child --mount-proc="$LFS/proc" bash -c '
    set -e
    python3 -I -c "import socket,sys; socket.sethostname(sys.argv[1])" "${PRIVOS_BUILD_HOST:?}"   # own UTS namespace: not the name of the build PC
    mount --rbind /dev "$0/dev"; mount --rbind /sys "$0/sys"; mount -t tmpfs tmpfs "$0/run"
    [ -e /etc/resolv.conf ] && mount --bind /etc/resolv.conf "$0/etc/resolv.conf"   # Netz fuer cargo/pip beim Bauen
    exec chroot "$0" /usr/bin/env -i HOME=/root TERM="${TERM:-xterm}" PATH=/usr/bin:/usr/sbin \
      MAKEFLAGS="-j$(nproc)" LC_ALL=POSIX CFLAGS="$HARDEN_C" CXXFLAGS="$HARDEN_C" LDFLAGS="$HARDEN_L" ${J:+J=$J} "$@"' "$LFS" "$@" < /dev/null
}
set_name="${1:?usage: $0 <A|B|...>}"
mkdir -p "$LFS/recipes/stage3"; cp run-recipe.sh "$LFS/recipes/"; cp stage3/*.sh stage3/*.patch "$LFS/recipes/stage3/"
for r in $(cd stage3; ls ${set_name}-[0-9]*.sh | LC_ALL=C sort); do
  ns /usr/bin/bash /recipes/run-recipe.sh "/recipes/stage3/$r" /sources
done
