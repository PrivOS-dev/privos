#!/bin/bash
# Perl-5.44.0
# PKG: Perl-5.44.0
# PrivOS: myuname and osvers are set here because Configure would record `uname -a` / `uname -r` of the PC that builds
# (Config.pm, Config_heavy.pl, config.h); the host name is neutral anyway (build runners: own UTS namespace, config.env)
export BUILD_ZLIB=False
export BUILD_BZIP2=0

sh Configure -des                                          \
             -D prefix=/usr                                \
             -D vendorprefix=/usr                          \
             -D privlib=/usr/lib/perl5/5.44/core_perl      \
             -D archlib=/usr/lib/perl5/5.44/core_perl      \
             -D sitelib=/usr/lib/perl5/5.44/site_perl      \
             -D sitearch=/usr/lib/perl5/5.44/site_perl     \
             -D vendorlib=/usr/lib/perl5/5.44/vendor_perl  \
             -D vendorarch=/usr/lib/perl5/5.44/vendor_perl \
             -D man1dir=/usr/share/man/man1                \
             -D man3dir=/usr/share/man/man3                \
             -D pager="/usr/bin/less -isR"                 \
             -D useshrplib                                 \
             -D usethreads                                 \
             -D myuname='linux privos'                     \
             -D osvers=0

make

make install
unset BUILD_ZLIB BUILD_BZIP2
