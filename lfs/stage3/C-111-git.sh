#!/bin/bash
# PKG: git-2.98.0
source /recipes/stage3/lib-B.sh
cat > config.mak <<'EOT'
prefix = /usr
sysconfdir = /etc
NO_RUST = 1
NO_PERL = 1
NO_PYTHON = 1
NO_TCLTK = 1
NO_GETTEXT = 1
NO_EXPAT = 1
EOT
make -j"$J" all
make install
git --version
