#!/bin/bash
# PKG: seatd-0.9.3
source /recipes/stage3/lib-B.sh
ms -Dlibseat-logind=systemd -Dlibseat-seatd=enabled -Dlibseat-builtin=enabled \
   -Dserver=enabled -Dman-pages=disabled -Dexamples=disabled
cat > /usr/lib/systemd/system/seatd.service <<'EOT'
[Unit]
Description=Seat management daemon
Documentation=man:seatd(1)

[Service]
Type=simple
ExecStart=/usr/bin/seatd -g video
Restart=always
RestartSec=1

[Install]
WantedBy=multi-user.target
EOT
getent group seat >/dev/null || groupadd -r seat
