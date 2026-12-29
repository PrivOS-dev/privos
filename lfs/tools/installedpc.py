"""A computer for tests of the start: PrivOS, put on an encrypted disk by the installer of an image. Every start is one of a real computer: firmware, GRUB, initramfs.

    from installedpc import Pc
    pc = Pc(IMAGE, OUTDIR, firmware='secure', tpm=True)
    pc.install(); d = pc.start('1'); pc.up(d); d.run('uname -r'); d.close()

While it is switched off, the test is whoever has the computer in their hands: flip(), boot_cat(), boot_write(), esp_put() change its disk from outside, copy() keeps a state to
come back to. The question for the passphrase is on the serial line, where the test can read it."""
import json
import os
import re
import shutil
import subprocess
import time

import installtest as IT
from vmdesk import Desk, PW

ASK, WRONG, OPENED = IT.ASKS['en'][0], IT.ASKS['en'][2], IT.ASKS['en'][3]
CLIENT = """import json, socket, sys
s = socket.socket(socket.AF_UNIX)
s.settimeout(200)
s.connect('/run/privos/%s.sock' % sys.argv[1])
f = s.makefile('rwb')
for x in sys.argv[2:]:
    f.write(x.encode() + b'\\n')
    f.flush()
    print('ANSWER ' + f.readline().decode().strip(), flush=True)
"""


def two_versions(a):
    """[IMAGE, OUTDIR, --update IMAGE2] -> what is installed, what comes as its update, the folder. Without IMAGE2 an older copy of IMAGE is installed, and IMAGE is the update."""
    image, out = os.path.abspath(a[0]), os.path.abspath(a[1])
    if '--update' in a:
        return image, os.path.abspath(a[a.index('--update') + 1]), out
    import updatetest
    return updatetest.older(image, out), image, out


class Pc:
    PHRASE, CODE = 'disk-test-only-1', '2345-6789-bcde-fghj-knpr-stvx'

    def __init__(self, image, out, firmware='secure', tpm=False, mem='3G'):
        self.image, self.out, self.firmware, self.mem, self.problem = os.path.abspath(image), os.path.abspath(out), firmware, mem, ''
        os.makedirs(self.out, exist_ok=True)
        self.disk = os.path.join(os.path.dirname(self.image), 'pc-%d.img' % os.getpid())
        self.vars, self.tpm = self.out + '/OVMF_VARS.fd', self.out + '/tpm' if tpm else None
        self.copies = []

    # ---- made
    def install(self, menu=0, **plan):
        """menu: the boot menu is shown for so many seconds"""
        live = os.path.join(os.path.dirname(self.image), 'pc-%d-live.img' % os.getpid())
        for f in (self.vars, self.disk):
            if os.path.exists(f):
                os.unlink(f)
        if self.tpm:
            shutil.rmtree(self.tpm, ignore_errors=True)
        subprocess.run(['cp', '--reflink=always', self.image, live], check=True)
        with open(self.disk, 'wb') as f:
            f.truncate(12 << 30)
        plan = dict(layout='wipe', disk='/dev/nvme0n1', encrypt=True, passphrase=self.PHRASE, language='en', keymap='us', kb_layout='us', kb_variant='', timezone='UTC', hostname='privos', root_password=PW,
                    user_password=PW) | plan
        IT.payload(self.out + '/payload.tar', plan)
        d = Desk(live, self.out + '/live', firmware=self.firmware, vars_file=self.vars, mem=self.mem, tpm=self.tpm,
                 extra=[*IT.extra_drive(self.disk, 't0', 'nvme', 'target0'), *IT.extra_drive(self.out + '/payload.tar', 'pl', 'virtio', 'payload', True)])
        try:
            if not (d.vm.boot() and d.vm.login_root(PW)):
                self.problem = d.vm.clean()[-800:]
                return False
            box = IT.Box(d.vm)
            box.sh('stty cols 250')
            box.sh('tar -xf /dev/%s -C /' % IT.find_target(box).get('payload'))
            ok, lines, secs = IT.run_install(box)
            self.problem = lines[-5:]
            print('     (installed in %d s)' % secs, flush=True)
        finally:
            d.close()
            os.unlink(live)
        if not ok:
            return False
        cfg = self.boot_cat('/grub/grub.cfg')
        new = cfg.replace('console=ttyS0,115200 console=tty0', 'console=tty0 console=ttyS0,115200')
        if menu:
            new = re.sub(r'(?m)^set timeout_style=\S+$', 'set timeout_style=menu', re.sub(r'(?m)^set timeout=\S+$', 'set timeout=%d' % menu, new))
        self.boot_write('/grub/grub.cfg', new)
        return new != cfg and self.boot_cat('/grub/grub.cfg') == new

    def copy(self, name):
        """-> the same computer once more, as it is now (its disk, its UEFI, its chip)"""
        other = Pc(self.image, self.out + '/' + name, self.firmware, bool(self.tpm), self.mem)
        other.disk = self.disk[:-4] + '-' + name + '.img'
        subprocess.run(['cp', '--reflink=always', self.disk, other.disk], check=True)
        shutil.copyfile(self.vars, other.vars)
        if self.tpm:
            shutil.rmtree(other.tpm, ignore_errors=True)
            shutil.copytree(self.tpm, other.tpm)
        self.copies.append(other)
        return other

    def gone(self):
        for f in [c.disk for c in self.copies + [self]] + [self.out + '/older.img']:       # (the last one: two_versions)
            if os.path.exists(f):
                os.unlink(f)

    # ---- switched on
    def start(self, name, **kw):
        d = Desk(kw.pop('disk', self.disk), os.path.join(self.out, name), **dict(dict(firmware=self.firmware, bus='nvme', vars_file=self.vars, bootindex=False, mem=self.mem, tpm=self.tpm), **kw))
        d.vm.start()
        return d

    def up(self, d, phrase=None, wait=240):
        """answers the question for the passphrase, and logs root in"""
        if not d.vm.expect(ASK, wait):
            return False
        d.early = d.vm.clean()
        d.vm.buf = ''
        time.sleep(0.5)
        d.vm.send((phrase or self.PHRASE) + '\r')
        return self.in_(d)

    def in_(self, d):
        ok = d.vm.expect(r'privos login:', 300) and IT.Box(d.vm).login('root', PW)
        if ok:
            d.put('/tmp/client.py', CLIENT)
        return ok

    def ask(self, d, who, *reqs):
        """what the settings ask a root side (/run/privos/WHO.sock), as the user of the desktop -> the answers"""
        t = d.run("su user -c \"python3 -I /tmp/client.py %s %s\" 2>&1 | cut -c1-3500" % (who, ' '.join("'%s'" % json.dumps(r).replace('"', '\\"') for r in reqs)), 240, show=False)
        got = []
        for l in t.replace('\n', '').split('ANSWER ')[1:]:
            try:
                got.append(json.loads(l))
            except ValueError:
                got.append({'broken': l})
        return got or [{'broken': t}]

    # ---- in somebody else's hands
    def _spec(self):
        return '%s?offset=%d' % (self.disk, IT.table(self.disk)[2]['start'] * 512)

    def _debugfs(self, what):
        return subprocess.run(['debugfs', '-R', what, self._spec()], capture_output=True).stdout

    def boot_get(self, path):
        return self._debugfs('cat ' + path)

    def boot_cat(self, path):
        return self.boot_get(path).decode('utf-8', 'replace')

    def boot_list(self, path='/'):
        return re.findall(r'^\s*\d+\s+\d+\s+\(\d+\)\s+\d+\s+\d+\s+\d+\s+\S+\s+\S+\s+(\S+)', self._debugfs('ls -l ' + path).decode(), re.M)

    def boot_write(self, path, data):
        """data: a text or bytes; None: the file is deleted"""
        tmp = self.disk + '.file'
        if data is not None:
            with open(tmp, 'wb') as f:
                f.write(data if isinstance(data, bytes) else data.encode())
        subprocess.run(['debugfs', '-w', '-f', '/dev/stdin', self._spec()], input='rm %s\n' % path + ('' if data is None else 'write %s %s\n' % (tmp, path)), capture_output=True, text=True)
        if data is not None:
            os.unlink(tmp)

    def flip(self, path):
        """one bit in the middle of a file of the boot partition is another one"""
        size = int(re.search(rb'Size: (\d+)', self._debugfs('stat ' + path)).group(1))
        block = int(re.search(rb'^Block size:\s+(\d+)', self._debugfs('stats'), re.M).group(1))
        n = int(self._debugfs('bmap %s %d' % (path, size // 2 // block)).split()[0])
        with open(self.disk, 'r+b') as f:
            f.seek(IT.table(self.disk)[2]['start'] * 512 + n * block + 7)
            b = f.read(1)
            f.seek(-1, 1)
            f.write(bytes([b[0] ^ 4]))

    def esp_put(self, path, data):
        """a file on the EFI partition"""
        part = '%s@@%d' % (self.disk, IT.table(self.disk)[1]['start'] * 512)
        env, tmp = dict(os.environ, MTOOLS_SKIP_CHECK='1'), self.disk + '.file'
        for i in range(1, path.count('/') + 1):
            subprocess.run(['mmd', '-D', 's', '-i', part, '::' + '/'.join(path.split('/')[:i])], env=env, capture_output=True)
        with open(tmp, 'wb') as f:
            f.write(data)
        subprocess.run(['mcopy', '-o', '-i', part, tmp, '::' + path], check=True, env=env, capture_output=True)
        os.unlink(tmp)

    def esp_get(self, path):
        return subprocess.run(['mtype', '-i', '%s@@%d' % (self.disk, IT.table(self.disk)[1]['start'] * 512), '::' + path], env=dict(os.environ, MTOOLS_SKIP_CHECK='1'), capture_output=True).stdout
