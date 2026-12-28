# Part of the initramfs (stage2/initramfs-init): see branding/update/DESIGN.md.
# use_build ROOT NUMBER: /usr and /etc are those of this build; the ones of the other build wait in /.privos-other. Each tree says itself
# which build it is, so this is right whatever happened before, also after a power cut in the middle: what is right stays, what is wrong is
# exchanged, one step per tree.
use_build() {
  local r=$1 o=$1/.privos-other want=$2 t f
  case $want in ''|*[!0-9]*) return 0 ;; esac
  for t in usr:share/privos/build-epoch etc:privos/build; do
    f=${t#*:}; t=${t%%:*}
    [ "$(cat "$r/$t/$f" 2>/dev/null)" = "$want" ] && continue
    [ "$(cat "$o/$t/$f" 2>/dev/null)" = "$want" ] || continue
    echo "PrivOS: /$t of build $want"
    mv --exchange --no-target-directory "$o/$t" "$r/$t" || return 1
  done
  # what root installed by hand belongs to no version
  if [ ! -e "$r/usr/local" ] && [ -e "$o/usr/local" ]; then mv --no-target-directory "$o/usr/local" "$r/usr/local"; fi
  sync
}
