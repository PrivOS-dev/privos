#!/bin/bash
# privos private (runs in the chroot, idempotent): the "Private" entry of the start screen = a guest session whose home
# lives in RAM and is erased when it ends. Tool: branding/private/private.py (see its header for what it guarantees).
set -euo pipefail
B=/recipes/branding

for g in render seat; do getent group $g >/dev/null || groupadd -r $g; done
# same groups as "user" (graphics, sound, input), but no other privileges: no gatewayctl/power, no password
getent passwd guest >/dev/null || useradd -M -u 1001 -U -G video,audio,input,render,seat -s /bin/bash -c "PrivOS guest (private session)" guest
usermod -p '!' guest                       # locked: no password login anywhere; only the start screen lets it in (login -f)
# the home on the disk stays an empty directory owned by root: without the RAM mount the guest cannot write anything
install -d -m755 -o root -g root /home/guest

install -Dm755 $B/private/private.py /usr/lib/privos/private

# after a crash or a power cut: erase what a Private session may have left on the disk (also run by the start screen)
cat > /etc/systemd/system/privos-private-cleanup.service <<'EOC'
[Unit]
Description=PrivOS: erase leftovers of a Private (guest) session
DefaultDependencies=no
After=local-fs.target
Before=sysinit.target getty@tty1.service
Conflicts=shutdown.target

[Service]
Type=oneshot
ExecStart=/usr/lib/privos/private cleanup

[Install]
WantedBy=sysinit.target
EOC
systemctl enable privos-private-cleanup.service

# the wallpaper of the Private session (hyprland.lua picks it for the guest)
if ls $B/wallpaper-private-*.png >/dev/null 2>&1; then
  install -dm755 /usr/share/backgrounds/privos
  install -m644 $B/wallpaper-private-*.png /usr/share/backgrounds/privos/
  ln -sf wallpaper-private-2560x1440.png /usr/share/backgrounds/privos/private.png
fi
echo "private: ok (guest uid $(id -u guest), home /home/guest = RAM while a session runs)"
