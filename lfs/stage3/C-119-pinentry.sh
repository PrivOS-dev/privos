#!/bin/bash
# PKG: pinentry-1.3.3
source /recipes/stage3/lib-B.sh
ac --enable-pinentry-curses --enable-fallback-curses --disable-pinentry-gtk2 --disable-pinentry-gnome3 \
   --disable-pinentry-qt --disable-pinentry-qt5 --disable-pinentry-tqt --disable-pinentry-fltk \
   --disable-pinentry-efl --disable-libsecret --disable-inside-emacs
[ -e /usr/bin/pinentry ] || ln -sv pinentry-curses /usr/bin/pinentry
ls -l /usr/bin/pinentry*
