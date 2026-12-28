#!/bin/bash
# PKG: htop-3.5.3
source /recipes/stage3/lib-B.sh
ac --enable-unicode --disable-hwloc --disable-delayacct --disable-sensors
htop --version
