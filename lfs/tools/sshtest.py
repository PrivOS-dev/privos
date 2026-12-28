#!/usr/bin/env python3
"""sshd test: boots a PrivOS TEST image (never the real privos.img!) with the two tor-vm-kit network cards (gateway
stand-in + ssh0 with a forwarded host port), installs a throwaway public key for "user" and logs in from the host.

    python3 -u -I tools/sshtest.py IMAGE OUTDIR
"""
import os, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM

IMG, OUT = sys.argv[1], sys.argv[2]
PORT = 22251                         # not 22228: that one belongs to a real tor-vm-kit VM
PW = 'privos-test-only-1'            # throwaway password of this disposable image
nics = ['-netdev', 'user,id=gw,restrict=on', '-device', 'virtio-net-pci,netdev=gw,mac=52:54:00:7a:00:0b',
        '-netdev', 'user,id=ssh0,restrict=on,net=10.0.2.0/24,hostfwd=tcp:127.0.0.1:%d-:22' % PORT,
        '-device', 'virtio-net-pci,netdev=ssh0,mac=52:54:00:7a:00:0c']
vm = VM(IMG, OUT, mem='2G', cpus=2, direct=False, nics=nics)
tmp = tempfile.mkdtemp(prefix='privos-sshtest-')
key = os.path.join(tmp, 'id')
subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', key, '-C', 'privos-test-key'], check=True)
pub = open(key + '.pub').read().strip()


def run(cmd, timeout=60):
    print('$', cmd[:200]); out = vm.sh(cmd, timeout=timeout); print(out); print(); return out


def ssh(*extra, who='user', cmd='id; hostname; cat /run/privos/mode'):
    base = ['ssh', '-p', str(PORT), '-o', 'StrictHostKeyChecking=no', '-o', 'UserKnownHostsFile=/dev/null',
            '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', '-o', 'LogLevel=ERROR']
    r = subprocess.run(base + list(extra) + ['%s@127.0.0.1' % who, cmd], capture_output=True, text=True, timeout=90)
    print('ssh %s rc=%d\n%s%s' % (' '.join(extra), r.returncode, r.stdout, r.stderr)); return r


try:
    print('boot:', vm.boot()); print('login:', vm.login_root(PW))
    run('cat /run/privos/mode; ls /run/privos; ip -br addr | cut -c1-90')
    run('ls -la /etc/ssh/ | cut -c1-80; systemctl is-enabled sshd.socket; systemctl status sshd.socket --no-pager 2>&1 | head -n 6; ss -ltn')
    run('echo "user:%s" | chpasswd' % PW)
    run("install -d -m700 -o user -g user /home/user/.ssh && printf '%%s\\n' '%s' > /home/user/.ssh/authorized_keys && chown user:user /home/user/.ssh/authorized_keys && chmod 600 /home/user/.ssh/authorized_keys && echo key-installed" % pub)
    ssh('-i', key)                                                       # must work
    ssh('-o', 'PreferredAuthentications=password', '-o', 'PubkeyAuthentication=no')   # must be refused
    ssh('-i', key, who='root')                                           # must be refused
    run('ls -la /etc/ssh/ssh_host_* | cut -c1-90; journalctl -b --no-pager -u "sshd@*" -u privos-sshkeys 2>&1 | tail -n 12 | cut -c1-170')
    run('privos-check | sed -n "/^Network/,/^Accounts/p"')
finally:
    vm.close()
