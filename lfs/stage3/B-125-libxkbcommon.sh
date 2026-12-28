#!/bin/bash
# PKG: libxkbcommon-1.13.2
source /recipes/stage3/lib-B.sh
ms -Denable-docs=false -Denable-x11=false -Denable-tools=false -Denable-xkbregistry=false \
   -Denable-wayland=true -Denable-bash-completion=false
