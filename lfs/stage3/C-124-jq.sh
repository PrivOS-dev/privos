#!/bin/bash
# PKG: jq-1.8.2
source /recipes/stage3/lib-B.sh
ac --with-oniguruma=builtin --disable-docs --disable-valgrind --disable-maintainer-mode
jq --version
