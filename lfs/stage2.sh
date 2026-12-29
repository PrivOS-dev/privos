#!/bin/bash
# Stufe 2 (nach dem Basissystem): Kernel, PrivOS-Config, Aufraeumen, Image.
#   ./stage2.sh kernel | config | finalize | image | all
set -euo pipefail
cd "$(dirname "$0")"; HERE=$PWD; source config.env
ns() {
  unshare --map-root-user --map-auto --mount --pid --uts --fork --kill-child --mount-proc="$LFS/proc" bash -c '
    set -e
    python3 -I -c "import socket,sys; socket.sethostname(sys.argv[1])" "${PRIVOS_BUILD_HOST:?}"   # own UTS namespace: not the name of the build PC
    mount --rbind /dev "$0/dev"; mount --rbind /sys "$0/sys"; mount -t tmpfs tmpfs "$0/run"
    exec chroot "$0" /usr/bin/env -i HOME=/root TERM="${TERM:-xterm}" PATH=/usr/bin:/usr/sbin \
      MAKEFLAGS="-j$(nproc)" LC_ALL=POSIX "$@"' "$LFS" "$@" < /dev/null
}
# Firewall-Regelwerke mit dem Host-nft in einem Wegwerf-Netzwerk-Namensraum auf Syntax pruefen (ein Fehler dort = Boot ohne Netz)
check_nft() {
  command -v nft >/dev/null || { echo "WARNUNG: kein nft auf dem Host, Regelwerke nicht geprueft" >&2; return 0; }
  local t=$HERE/tmp-nftcheck v r k=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=
  mkdir -p "$t/etc/privos" "$t/usr/share/privos"; cp "$LFS"/usr/share/privos/nft-*.conf "$t/usr/share/privos/"
  unshare --map-root-user --net nft -c -f "$t/usr/share/privos/nft-lockdown.conf" || { echo "FEHLER: nft-Syntax in nft-lockdown.conf" >&2; return 1; }
  # die Regeln so, wie vpn-net sie macht: ohne VPN, mit VPN, mit kaputter VPN-Datei
  for v in '' "ON=yes ENDPOINT=192.0.2.1 PORT=51820 ADDRESS=10.0.0.2 PEER=$k KEY=$k" 'ON=yes'; do
    printf '%s\n' $v > "$t/etc/privos/vpn.conf"
    PRIVOS_ROOT=$t "$HERE/branding/vpn/vpn-net" rules > "$t/rules" && ! grep -q '@[A-Z]' "$t/rules" &&
      unshare --map-root-user --net nft -c -f "$t/rules" || { echo "FEHLER: nft-Regeln (VPN: ${v:-keins})" >&2; return 1; }
  done
  echo "nft: Regelwerke syntaktisch ok"
}
# Dateien nur schreiben, wenn sich der Inhalt unterscheidet: ein gerade laufendes Rezept/Skript (bash liest
# inkrementell) wird so nie ueberschrieben, auch wenn parallel ein Stufe-3-Build laeuft.
cpd() { cmp -s "$1" "$2" 2>/dev/null || cp "$1" "$2"; }
sync_files() {
  mkdir -p "$LFS/recipes/stage2" "$LFS/recipes/branding"
  local f; for f in recipes/*.sh run-recipe.sh; do cpd "$f" "$LFS/recipes/$(basename "$f")"; done
  for f in stage2/*; do cpd "$f" "$LFS/recipes/stage2/$(basename "$f")"; done
  rm -rf "$LFS/recipes/branding/shell"      # the shell is copied as a whole: a file that was deleted or renamed must not stay behind
  cp -au branding/. "$LFS/recipes/branding/"
}
case "${1:-}" in
  kernel)  sync_files; ns /usr/bin/bash /recipes/stage2/10-kernel.sh ;;
  run)     sync_files; ns /usr/bin/bash "/recipes/stage2/$2" ;;   # einzelnes stage2-Skript im chroot, z.B. ./stage2.sh run 12-kernel-install.sh
  config)  sync_files
    for s in 20-config 25-selftest 30-branding 50-boot 55-initramfs 60-netmode; do ns /usr/bin/bash /recipes/stage2/$s.sh; done
    check_nft
    for s in 70-growfs 72-i18n; do ns /usr/bin/bash /recipes/stage2/$s.sh; done
    if [ -e "$LFS/usr/bin/Hyprland" ]; then ns /usr/bin/bash /recipes/stage2/40-session.sh; fi
    for s in 74-hardening 76-zram 78-tools 79-power 80-terminal 81-apps 82-start 83-gateway 84-private 85-install 86-hwtools 87-gfxwatch 88-laptop 89-audio 90-wifi 91-clock 94-box 94-vpn 92-pkg 93-browser 96-flatpak 95-timesync 97-files 97-portal 97-share 97-update 97-spoof 97-keystick 97-zenup 97-memguard 97-secureboot; do ns /usr/bin/bash /recipes/stage2/$s.sh; done
    # the very last step: what the build PC left in the tree (its name, its kernel release) is replaced; the runner passes both because the
    # chroot has a host name of its own and cannot see them (the step fails, and with it the build, when something is still there)
    ns /usr/bin/env BUILD_PC_NAME="$(uname -n)" BUILD_PC_KERNEL="$(uname -r)" /usr/bin/bash /recipes/stage2/98-neutral.sh ;;
  clean)   # Buch 8.85 sicher nachgebaut
    ns /usr/bin/bash -ec 'find /tmp -mindepth 1 -delete; find /usr/lib /usr/libexec -name \*.la -delete;
      find /usr -depth -name x86_64-lfs-linux-gnu\* | xargs rm -rf; userdel -r tester 2>/dev/null || true' ;;
  stage)   # Image-Baum: rootfs ohne Build-Ballast, ELF gestrippt (rootfs bleibt zum Weiterbauen intakt)
    [ -e stage ] && unshare --map-root-user --map-auto rm -rf stage
    mkdir -p stage
    unshare --map-root-user --map-auto bash -c "tar -C '$LFS' --exclude=./opt/rust --exclude=./opt/go --exclude=./opt/slang --exclude=./opt/gfx-build --exclude='./usr/bin/cargo*' --exclude=./usr/bin/rustc --exclude=./usr/bin/rustdoc --exclude='./usr/lib/libLLVM*.a' --exclude=./usr/lib/cmake/llvm --exclude=./usr/lib/cmake/mlir --exclude=./usr/include/llvm --exclude=./usr/include/llvm-c --exclude='./usr/bin/llvm-*' --exclude=./usr/bin/opt --exclude=./usr/bin/llc --exclude=./usr/bin/lli --exclude=./usr/bin/bugpoint --exclude=./usr/bin/dsymutil --exclude=./usr/bin/sancov --exclude=./usr/bin/verify-uselistorder --exclude=./usr/bin/FileCheck --exclude=./usr/bin/yaml2obj --exclude=./usr/bin/obj2yaml --exclude=./tmp/* --exclude=./sources --exclude=./usr/lib/locale/locale-archive --exclude='./usr/share/locale/[!d]*' --exclude='./usr/share/locale/d[!e]*' --exclude='./usr/share/locale/de_*' --exclude=./usr/share/i18n --exclude='./usr/share/man/??' --exclude='./usr/share/man/??.*' --exclude='./usr/share/man/??_??' --exclude='./usr/share/man/man2*' --exclude='./usr/share/man/man3*' --exclude=./usr/lib/libasan.a --exclude=./usr/lib/libtsan.a --exclude=./usr/lib/liblsan.a --exclude=./usr/lib/libubsan.a --exclude=./usr/lib/python3.14/test --exclude=./usr/lib/python3.14/idlelib --exclude=./recipes --exclude=./.state --exclude=./tools --exclude=./proc/* --exclude=./sys/* --exclude=./dev/* --exclude=./run/* -cf - . | tar -C stage -xpf -"
    # (Zen Browser in /usr/lib/zen is left alone: byte for byte what its release holds, and stripped already)
    # A program with several names (git has 140) is taken once: two strips at the same file would read what the other one has half written
    find stage/usr -path stage/usr/lib/zen -prune -o -type f \( -perm -u+x -o -name '*.so*' \) -printf '%i\t%p\0' | sort -z -u -t$'\t' -k1,1n | cut -z -f2- | xargs -0 -P"$(nproc)" -n50 sh -c 'for f; do
      case "$(head -c4 "$f" 2>/dev/null | od -An -c | tr -d " ")" in "177ELF") strip -p --strip-unneeded "$f" 2>/dev/null || true;; esac; done' sh
    rm -rf stage/usr/share/doc stage/usr/share/info stage/usr/share/gtk-doc stage/usr/lib/debug
    mkdir -p stage/{proc,sys,dev,run,tmp,mnt}
    # which version this is, and its /etc as it is delivered: by this list the next privos-update tells what somebody has changed
    # The label of its file system has the number too (mkimage.sh takes it from grub.cfg): an older PrivOS that has this image as a second disk or
    # stick does not take it for its own disk.
    unshare --map-root-user --map-auto bash -ec 'install -m644 stage/usr/share/privos/build-epoch stage/etc/privos/build
      sed -i "s/LABEL=privos[0-9]*/LABEL=privos$(cat stage/etc/privos/build)/" stage/etc/fstab stage/boot/grub/grub.cfg
      python3 -I -B branding/update/privos-update list stage/etc > stage/usr/share/privos/etc.list; chmod 644 stage/usr/share/privos/etc.list'
    unshare --map-root-user --map-auto du -sh stage ;;
  image)   ./mkimage.sh "${2:-6G}" ;;
  *) sed -n 2,3p "$0"; exit 1 ;;
esac
