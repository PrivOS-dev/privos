#!/bin/bash
# PKG: Hyprland-0.57.2
source /recipes/stage3/lib-B.sh
[ "$J" -le 6 ] || export J=6        # (each job needs up to 1 GB of memory)
# the processor draws although the card has a driver (why: at the top of the patch)
patch -Np1 -i /recipes/stage3/Hyprland-0.57.2-privos.patch
cm -DNO_XWAYLAND=ON -DNO_UWSM=ON -DNO_HYPRPM=ON
ls -la /usr/bin/Hyprland /usr/bin/hyprctl /usr/bin/start-hyprland 2>&1 | head
