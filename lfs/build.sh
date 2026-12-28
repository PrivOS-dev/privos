#!/bin/bash
# LFS-Build rootless (User-Namespace mit subuid-Mapping, kein sudo).
#   fetch | toolchain | chroot-prep | system [von] [bis] | shell
set -euo pipefail
cd "$(dirname "$0")"; HERE=$PWD; source config.env
R=$HERE/recipes
ns() {
  unshare --map-root-user --map-auto --mount --pid --uts --fork --kill-child --mount-proc="$LFS/proc" bash -c '
    set -e
    python3 -I -c "import socket,sys; socket.sethostname(sys.argv[1])" "${PRIVOS_BUILD_HOST:?}"   # own UTS namespace: not the name of the build PC
    mount --rbind /dev "$0/dev"; mount --rbind /sys "$0/sys"; mount -t tmpfs tmpfs "$0/run"
    mkdir -p "$0/dev/shm"; mount -t tmpfs -o nosuid,nodev tmpfs "$0/dev/shm" 2>/dev/null || true
    exec chroot "$0" /usr/bin/env -i HOME=/root TERM="${TERM:-xterm}" PATH=/usr/bin:/usr/sbin \
      MAKEFLAGS="-j$(nproc)" LC_ALL=POSIX "$@"' "$LFS" "$@"
}
case "${1:-}" in
  fetch) ./fetch.sh ;;
  toolchain)
    mkdir -p "$LFS/tools"
    for r in $R/04-02-*.sh $R/05-*.sh $R/06-*.sh; do
      env -i HOME=$HOME TERM=${TERM:-xterm} LFS=$LFS LC_ALL=POSIX LFS_TGT=$(uname -m)-lfs-linux-gnu \
        PATH=$LFS/tools/bin:/usr/bin CONFIG_SITE=$LFS/usr/share/config.site MAKEFLAGS="$MAKEFLAGS" \
        /bin/bash --norc --noprofile -c "umask 022; set +h; '$HERE/run-recipe.sh' '$r' '$LFS/sources'"
    done ;;
  chroot-prep)
    mkdir -p "$LFS"/{dev,proc,sys,run} "$LFS/recipes"; cp "$R"/*.sh "$HERE/run-recipe.sh" "$LFS/recipes/"
    ns /usr/bin/bash -ec 'bash /recipes/07-05-*.sh; bash /recipes/07-06-*.sh' < /dev/null ;;
  system)
    from=${2:-07-07}; to=${3:-99-99}
    cp "$R"/*.sh "$HERE/run-recipe.sh" "$LFS/recipes/"
    for r in $(cd "$R"; ls | sort); do
      n=${r:0:5}; [[ "$n" < 07-07 || "$n" < "$from" || "$n" > "$to" ]] && continue
      [[ "$n" == 07-15 || "$n" == 08-02 ]] && continue
      ns /usr/bin/bash /recipes/run-recipe.sh "/recipes/$r" /sources < /dev/null
    done ;;
  shell) ns /usr/bin/bash --login ;;
  *) sed -n 2,3p "$0"; exit 1 ;;
esac
