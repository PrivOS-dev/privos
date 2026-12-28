#!/bin/bash
# PKG: aquamarine-0.16.0
source /recipes/stage3/lib-B.sh
# several screens without a graphics driver in Mesa: new screens, a second graphics card (what and why: at the top of the patch)
patch -Np1 -i /recipes/stage3/aquamarine-0.16.0-privos.patch
cm
