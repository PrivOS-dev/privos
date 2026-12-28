#!/bin/bash
source /recipes/stage3/lib-B.sh
rm -rf /tmp/nf; install -d /tmp/nf /usr/share/fonts/TTF
tar -xf /sources/dejavu-fonts-ttf-2.37.tar.bz2 -C /tmp/nf
t=/tmp/nf/dejavu-fonts-ttf-2.37/ttf
install -m644 $t/DejaVuSans{,-Bold,-Oblique,-BoldOblique}.ttf $t/DejaVuSansMono{,-Bold,-Oblique,-BoldOblique}.ttf \
        $t/DejaVuSerif{,-Bold}.ttf /usr/share/fonts/TTF/
rm -rf /tmp/nf; install -d /tmp/nf
tar -xf /sources/JetBrainsMono-nerd-3.5.1.tar.xz -C /tmp/nf
ls /tmp/nf | head -n 12
install -m644 /tmp/nf/JetBrainsMonoNerdFont-{Regular,Bold,Italic,BoldItalic}.ttf \
        /tmp/nf/JetBrainsMonoNerdFontMono-Regular.ttf /usr/share/fonts/TTF/
rm -rf /tmp/nf
fc-cache -f; fc-list | wc -l
