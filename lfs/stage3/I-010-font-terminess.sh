#!/bin/bash
source /recipes/stage3/lib-B.sh
# Terminess Nerd Font Mono (SIL OFL 1.1), regular and bold: the font of the terminals and of the cards on the desktop
cd /sources && sha256sum -c I-sources.sha256
install -d -m755 /usr/share/fonts/TTF /usr/share/licenses/terminess-nerd-font
for v in Regular Bold; do install -m644 /sources/TerminessNerdFontMono-3.5.1-$v.ttf /usr/share/fonts/TTF/TerminessNerdFontMono-$v.ttf; done
install -m644 /sources/Terminess-3.5.1-LICENSE.txt /usr/share/licenses/terminess-nerd-font/LICENSE.txt
fc-cache -f; fc-list | grep Terminess
