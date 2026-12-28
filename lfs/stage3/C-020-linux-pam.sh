#!/bin/bash
# PKG: Linux-PAM-1.7.4
source /recipes/stage3/lib-B.sh
ms -Ddocs=disabled -Daudit=disabled -Dlogind=disabled -Delogind=disabled -Dselinux=disabled -Dnis=disabled \
   -Di18n=disabled -Deconf=disabled -Dopenssl=disabled -Dexamples=false -Dxtests=false \
   -Dpam_userdb=disabled -Dpam_lastlog=disabled
# pam_unix prueft Passwoerter als normaler Benutzer ueber diesen setuid-Helfer
find /usr -name unix_chkpwd -exec chmod 4755 {} +
find /usr -name unix_chkpwd -exec ls -l {} +
ls /usr/lib/security | head -n 30 || true
