#!/bin/bash
# PKG: alsa-ucm-conf-1.2.16.1
# Use-case manager profiles: they tell the sound server which switches of a laptop's sound chip make the speakers, the headphones
# and the microphones work (without them most laptops of the last ten years stay silent or lose their microphone).
set -e
install -d /usr/share/alsa
cp -a ucm2 /usr/share/alsa/
[ -d ucm ] && cp -a ucm /usr/share/alsa/ || true
install -Dm644 LICENSE /usr/share/licenses/alsa-ucm-conf/LICENSE
test -d /usr/share/alsa/ucm2/conf.d && echo "ucm: $(ls /usr/share/alsa/ucm2/conf.d | wc -l) driver directories"
