#!/bin/bash
# PKG: alsa-utils-1.2.16
# alsamixer, amixer, aplay, speaker-test, alsactl (restores the mixer settings of the sound chips at boot)
source /recipes/stage3/lib-B.sh
ac --disable-alsaconf --disable-bat --disable-xmlto --disable-rst2man --disable-nls --disable-alsaloop \
   --with-systemdsystemunitdir=/usr/lib/systemd/system
ls /usr/bin/aplay /usr/bin/amixer /usr/bin/alsamixer /usr/sbin/alsactl
