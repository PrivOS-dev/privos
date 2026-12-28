#!/bin/bash
# PKG: alsa-topology-conf-1.2.5.1
set -e
install -d /usr/share/alsa
cp -a topology /usr/share/alsa/
install -Dm644 LICENSE /usr/share/licenses/alsa-topology-conf/LICENSE
