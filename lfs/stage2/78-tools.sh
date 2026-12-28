#!/bin/bash
# Everyday tools: configuration (runs in the chroot, idempotent; skips what is not installed).
set -euo pipefail

# ---- OpenSSH: key-only login for the account "user". sshd is not a running daemon: systemd listens on the
# ssh0 card of the tor-vm-kit (10.0.2.15) and starts "sshd -i" per connection. That socket exists only in
# gateway mode (/run/privos/ssh-ok, written by netmode). The host key is made on the first boot of each VM.
if [ -x /usr/sbin/sshd ]; then
  getent group sshd >/dev/null || groupadd -r sshd
  getent passwd sshd >/dev/null || useradd -r -g sshd -d /var/empty -s /usr/sbin/nologin -c 'sshd privilege separation' sshd
  install -d -m755 /etc/ssh/sshd_config.d
  cat > /etc/ssh/sshd_config <<'EOT'
# PrivOS: key-only logins for the account "user" (put your public key into ~user/.ssh/authorized_keys).
# Changes: drop-in files in /etc/ssh/sshd_config.d/ (the first value of a keyword wins, so they come first).
Include /etc/ssh/sshd_config.d/*.conf
HostKey /etc/ssh/ssh_host_ed25519_key
PermitRootLogin no
AllowUsers user
PubkeyAuthentication yes
AuthorizedKeysFile .ssh/authorized_keys
PasswordAuthentication no
KbdInteractiveAuthentication no
AllowAgentForwarding no
X11Forwarding no
PermitTunnel no
LoginGraceTime 20
MaxAuthTries 3
PrintMotd no
Subsystem sftp /usr/libexec/sftp-server
EOT
  # client defaults: hash known_hosts (a stolen file does not list the servers you talk to), no agent forwarding
  if ! grep -q '^# PrivOS' /etc/ssh/ssh_config; then
    cat >> /etc/ssh/ssh_config <<'EOT'

# PrivOS
Host *
    HashKnownHosts yes
    ForwardAgent no
EOT
  fi
  # the address of ssh0 comes from /etc/privos/netmode.conf (SSH_ADDR); the unit needs a fixed one
  . /etc/privos/netmode.conf
  cat > /etc/systemd/system/sshd.socket <<EOT
[Unit]
Description=OpenSSH server socket (gateway mode only: the ssh0 card of the tor-vm-kit)
After=privos-netmode.service
Wants=privos-netmode.service
ConditionPathExists=/run/privos/ssh-ok

[Socket]
ListenStream=${SSH_ADDR%/*}:22
FreeBind=yes
Accept=yes
MaxConnections=4

[Install]
WantedBy=sockets.target
EOT
  cat > /etc/systemd/system/sshd@.service <<'EOT'
[Unit]
Description=OpenSSH server (one connection)
After=privos-sshkeys.service
Requires=privos-sshkeys.service

[Service]
ExecStart=-/usr/sbin/sshd -i
StandardInput=socket
EOT
  cat > /etc/systemd/system/privos-sshkeys.service <<'EOT'
[Unit]
Description=Create the SSH host key of this VM (first start only)
ConditionPathExists=!/etc/ssh/ssh_host_ed25519_key

[Service]
Type=oneshot
ExecStart=/usr/bin/ssh-keygen -q -t ed25519 -N '' -f /etc/ssh/ssh_host_ed25519_key
EOT
  rm -f /etc/ssh/ssh_host_*
  # systemd-ssh-generator would add sshd-unix-local.socket (sshd for every local user on a unix socket): not wanted
  install -d /etc/systemd/system-generators
  ln -sf /dev/null /etc/systemd/system-generators/systemd-ssh-generator
  systemctl enable sshd.socket
fi

# ---- the authorities whose certificates count: one list for everybody. OpenSSL, and with it Python (updates, the set-up of the VPN), looks for it
# under the name /etc/ssl/cert.pem; without that name it finds nobody it can trust and every encrypted connection fails
ln -sfn certs/ca-bundle.crt /etc/ssl/cert.pem
python3 -I -c '
import ssl, sys
n = ssl.create_default_context().cert_store_stats()["x509_ca"]
sys.exit(0 if n > 50 else "78-tools: Python finds %d certificates in /etc/ssl/cert.pem" % n)'

# ---- git, wget, nano: defaults
if [ -x /usr/bin/git ]; then
  printf '[init]\n\tdefaultBranch = main\n[http]\n\tsslCAInfo = /etc/ssl/certs/ca-bundle.crt\n' > /etc/gitconfig
fi
if [ -x /usr/bin/wget ] && ! grep -q '^ca_certificate' /etc/wgetrc 2>/dev/null; then
  printf '\nca_certificate = /etc/ssl/certs/ca-bundle.crt\n' >> /etc/wgetrc
fi
# ---- htop: its scalable SVG renders as a thin dashed line at launcher size; use the PNG from hicolor instead
if [ -f /usr/share/pixmaps/htop.png ]; then
  install -Dm644 /usr/share/pixmaps/htop.png /usr/share/icons/hicolor/128x128/apps/htop.png
  rm -f /usr/share/icons/hicolor/scalable/apps/htop.svg
fi
echo "tools: ok"
