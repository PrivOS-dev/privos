#!/bin/bash
# PKG: simde-amalgamated-0.8.4
source /recipes/stage3/lib-B.sh
rm -rf /usr/include/simde; install -d /usr/include/simde
cp -a . /usr/include/simde/
find /usr/include/simde -type f ! -name '*.h' -delete
ls /usr/include/simde | head -n 6
