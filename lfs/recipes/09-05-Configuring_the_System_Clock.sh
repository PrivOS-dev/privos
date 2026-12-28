#!/bin/bash
# Configuring the System Clock
# PKG: 
cat > /etc/adjtime << "EOF"
0.0 0 0.0
0
LOCAL
EOF

timedatectl set-local-rtc 1

timedatectl set-time YYYY-MM-DD HH:MM:SS

timedatectl set-timezone TIMEZONE

timedatectl list-timezones
