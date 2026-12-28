#!/bin/bash
# Laeuft IM Chroot nach dem Basissystem: PrivOS-Konfiguration (ersetzt Buch-Kap. 9/11)
set -euo pipefail

# Reste der Buch-Platzhalter aus Kap. 9.2 entfernen (wurden versehentlich mitgebaut)
rm -f /etc/systemd/network/99-default.link /etc/systemd/network/10-ether0.link \
      /etc/systemd/network/10-eth-static.network /etc/systemd/network/10-eth-dhcp.network
rm -f /etc/udev/rules.d/83-duplicate_devs.rules
: > /etc/machine-id   # jede VM-Instanz bekommt beim ersten Boot eine eigene ID
echo privos > /etc/hostname
cat > /etc/hosts <<EOT
127.0.0.1 localhost privos
::1       localhost ip6-localhost ip6-loopback
EOT

# --- Network: DHCP (the MAC stays the one the VM host gave the card: the tor-vm-kit recognises its gateway link by it). The DNS of DHCP is only recorded (networkctl), never applied to the system: there is
#     no systemd-resolved, /etc/resolv.conf stays on Tor's resolver. ---
mkdir -p /etc/systemd/network
cat > /etc/systemd/network/20-dhcp.network <<EOT
[Match]
Name=en* eth* wl*

[Network]
DHCP=ipv4
LLMNR=no
MulticastDNS=no
IPv6AcceptRA=no

[DHCPv4]
UseDNS=yes
UseNTP=no
UseHostname=no
UseDomains=no
SendHostname=no
# RFC 7844: the request for an address contains nothing that is always the same (without this: a number made from the machine-id, in every network,
# also when the network card has another address each time)
Anonymize=yes
EOT
echo "nameserver 127.0.0.1" > /etc/resolv.conf

# --- Locale / Konsole (US-Tastatur, einheitliche en_US-Locale) ---
echo "LANG=en_US.UTF-8" > /etc/locale.conf
cat > /etc/vconsole.conf <<EOT
KEYMAP=us
FONT=Lat2-Terminus16
EOT
ln -sfv /usr/share/zoneinfo/UTC /etc/localtime
cat > /etc/adjtime <<EOT
0.0 0 0.0
0
UTC
EOT

# --- Profile (book 9.7, extended): language selection and the first-start flow ---
cat > /etc/profile <<'EOT'
# Begin /etc/profile (PrivOS)
# Language: system default in /etc/locale.conf, personal choice in ~/.config/locale.conf (see privos-lang)
for i in $(locale); do unset ${i%=*}; done
[ -r /etc/locale.conf ] && . /etc/locale.conf
[ -r "$HOME/.config/locale.conf" ] && . "$HOME/.config/locale.conf"
for i in $(locale); do
  key=${i%=*}
  if [[ -v $key ]]; then export $key; fi
done
export HISTFILE=/dev/null HISTSIZE=0
export PS1='\u@\h:\w\$ '
# The two-line prompt of terminal windows, also after "su -" (the text console and the serial line keep the plain one)
[ -r /usr/lib/privos/prompt ] && . /usr/lib/privos/prompt
# First start: an account with an empty password (status NP) must set a password now (English, no questions about language)
[ -r /usr/lib/privos/first-login ] && . /usr/lib/privos/first-login
# The system summary (fastfetch + logo) once per login; terminal windows get it from ~/.bashrc
[ -r /usr/lib/privos/fetch-hook ] && . /usr/lib/privos/fetch-hook
# End /etc/profile
EOT
for r in 09-08 09-09; do bash /recipes/$r-*.sh; done   # inputrc, shells

# --- os-release ---
cat > /etc/os-release <<EOT
NAME="PrivOS"
VERSION="0.1.0"
VERSION_ID="0.1.0"
ID=privos
PRETTY_NAME="PrivOS 0.1.0 (LFS 13.1 systemd)"
HOME_URL="about:blank"
LOGO=privos
ANSI_COLOR="0;38;2;115;63;229"
EOT
echo "PrivOS 0.1.0" > /etc/issue

# --- fstab ---
cat > /etc/fstab <<EOT
LABEL=privos  /     ext4   defaults,noatime  0 1
tmpfs         /tmp  tmpfs  nosuid,nodev,noexec,mode=1777,size=512M  0 0
EOT

# --- Haertung + Leichtgewicht ---
# (a leading '-' = no warning when this kernel does not have the knob: it has no BPF JIT, kexec, io_uring or IPv6 at all)
cat > /etc/sysctl.d/99-privos.conf <<EOT
kernel.kptr_restrict=2
kernel.dmesg_restrict=1
kernel.unprivileged_bpf_disabled=1
-net.core.bpf_jit_harden=2
kernel.yama.ptrace_scope=2
-kernel.kexec_load_disabled=1
kernel.randomize_va_space=2
kernel.perf_event_paranoid=3
kernel.sysrq=0
vm.swappiness=100
vm.page-cluster=0
vm.mmap_min_addr=65536
fs.protected_symlinks=1
fs.protected_hardlinks=1
fs.protected_fifos=2
fs.protected_regular=2
fs.suid_dumpable=0
-kernel.io_uring_disabled=2
net.ipv4.conf.all.rp_filter=1
net.ipv4.conf.all.accept_redirects=0
net.ipv4.conf.all.send_redirects=0
net.ipv4.conf.all.accept_source_route=0
net.ipv4.tcp_timestamps=0
net.ipv4.tcp_syncookies=1
-net.ipv6.conf.all.disable_ipv6=1
-net.ipv6.conf.default.disable_ipv6=1
EOT
mkdir -p /etc/systemd/journald.conf.d /etc/systemd/coredump.conf.d
cat > /etc/systemd/journald.conf.d/privos.conf <<EOT
[Journal]
Storage=volatile
RuntimeMaxUse=16M
ForwardToSyslog=no
EOT
cat > /etc/systemd/coredump.conf.d/privos.conf <<EOT
[Coredump]
Storage=none
ProcessSizeMax=0
EOT
cat > /etc/security-limits-note <<EOT
core dumps off, journal in RAM, no swap on disk
EOT
rm -f /etc/security-limits-note
mkdir -p /etc/systemd/system.conf.d
cat > /etc/systemd/system.conf.d/privos.conf <<EOT
[Manager]
DefaultTimeoutStartSec=20s
DefaultTimeoutStopSec=10s
DefaultLimitCORE=0
EOT
# unnoetige/leakende Dienste aus
for u in systemd-oomd.socket systemd-userdbd.socket systemd-resolved-monitor.socket systemd-resolved-varlink.socket \
         systemd-timesyncd.service systemd-resolved.service systemd-networkd-wait-online.service \
         systemd-homed.service systemd-userdbd.service systemd-oomd.service systemd-hibernate-resume.service \
         remote-fs.target; do systemctl mask $u 2>/dev/null || true; done
systemctl enable systemd-networkd.service
systemctl set-default multi-user.target   # Erststart: Text-Terminal, Desktop spaeter von Hand
mkdir -p /etc/systemd/system/getty@tty1.service.d
printf '[Service]\nTTYVTDisallocate=no\n' > /etc/systemd/system/getty@tty1.service.d/noclear.conf
mkdir -p /etc/modprobe.d
cat > /etc/modprobe.d/privos.conf <<EOT
install bluetooth /bin/false
install uvcvideo /bin/false
install firewire-core /bin/false
install thunderbolt /bin/false
# Hardware watchdog timers are not used here: nothing on a desktop feeds them, and the timer a virtual machine emulates resets the
# machine a minute after it wakes from sleep. (modprobe iTCO_wdt loads one by hand, if you want it.)
blacklist iTCO_wdt
blacklist sp5100_tco
blacklist wdat_wdt
blacklist i6300esb
EOT
# root-Passwort leer = Erststart-Zwang (siehe /etc/profile); Login nur ueber Konsole
sed -i 's/^root:[^:]*:/root::/' /etc/shadow
echo "stage2 config fertig"
