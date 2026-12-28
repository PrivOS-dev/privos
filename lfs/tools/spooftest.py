#!/usr/bin/env python3
"""spooftest.py - "Hardware Spoof" (docs/HARDWARE-SPOOF.md): the tables, the root side, the kernel.

    python3 -I tools/spooftest.py --host                       the tables and the root side, in a made-up root folder (no VM, no root)
    python3 -I tools/spooftest.py IMAGE OUTDIR [--cards TAR]   in a VM with invented hardware (a COPY of the image is written to):
                                                               an Intel processor (its CPUID instruction can be answered), a mainboard, disks of four
                                                               kinds, a network card. TAR: tools/screensmod.py's card with monitors

The way the name gets into an AMD processor (its name registers) cannot be tested in a VM: only a real one has them."""
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SPOOF = os.path.join(HERE, '..', 'branding', 'spoof')
total, bad = 0, []


def check(what, ok, show=''):
    global total
    total += 1
    print('%-5s %s%s' % ('ok' if ok else 'FAIL', what, '' if ok else '   [%s]' % str(show)[:700]), flush=True)
    if not ok:
        bad.append(what)


# ---- without a VM ------------------------------------------------------------------------------------------------------------------------------------------

CPUINFO = '''processor\t: %d
vendor_id\t: %s
cpu family\t: %d
model\t\t: %d
model name\t: %s
stepping\t: 2
cpu cores\t: %d
flags\t\t: fpu vme %s
'''


class Root:
    """a computer that is only files"""
    def __init__(self, cpu='AMD Ryzen 7 5800X 8-Core Processor', vendor='AuthenticAMD', family=25, model=33, threads=16, l3=32768, ram=16300000, cpuid='name',
                 board=('Gigabyte Technology Co., Ltd.', 'B550 GAMING X V2', '3'), cards=(('0x1002', '0x7550'),), gl='', vk='', flags=''):
        self.d = tempfile.mkdtemp(prefix='spooftest-')
        self.put('/proc/cpuinfo', '\n'.join(CPUINFO % (i, vendor, family, model, cpu, threads // 2, flags) for i in range(threads)))
        self.put('/proc/meminfo', 'MemTotal:       %d kB\nMemFree:  1000 kB\n' % ram)
        self.put('/proc/cmdline', 'root=/dev/sda2 quiet\n')
        if cpuid:
            self.put('/proc/privos_spoof', 'on=0\ncpuid=%s\nram.kb=%d\n' % (cpuid, ram))
        for i in range(threads):
            self.put('/sys/devices/system/cpu/cpu%d/cache/index3/size' % i, '%dK\n' % l3)
            self.put('/sys/devices/system/cpu/cpu%d/cache/index3/shared_cpu_list' % i, '0-%d\n' % (threads - 1))
        self.put('/sys/devices/system/cpu/cpufreq/policy0/cpuinfo_max_freq', '4700000\n', 0o444)
        self.put('/proc/zoneinfo', 'x', 0o444)
        for k, v in dict(board_vendor=board[0], board_name=board[1], bios_vendor='American Megatrends', bios_version='F15', bios_date='01/02/2024', product_name=board[1],
                         chassis_type=board[2], sys_vendor=board[0]).items():
            self.put('/sys/class/dmi/id/' + k, v + '\n')
        for i, (v, m) in enumerate(cards):
            for k, t in (('vendor', v), ('device', m), ('class', '0x030000')):
                self.put('/sys/bus/pci/devices/0000:%02x:00.0/%s' % (i + 1, k), t + '\n')
        self.put('/etc/privos/netmode.conf', "GW_MAC='52:54:00:aa:bb:01'\nSSH_MAC=52:54:00:aa:bb:02\n")
        self.put('/run/privos/graphics.json', json.dumps({'cards': [{'render': 'renderD128', 'result': 'ok'}]}))
        self.put('/look', '#!/bin/sh\n[ $# = 0 ] && echo \'{"cpu": "%s"}\' || echo \'{"cpu": "%s", "gl": "%s", "vk": [%s]}\'\n' % (cpu, cpu, gl, '"%s"' % vk if vk else ''), 0o755)
        self.lib = os.path.join(self.d, 'lib')
        os.mkdir(self.lib)
        for f in ('look.py', 'parts.py'):
            shutil.copy(os.path.join(SPOOF, f), self.lib)
        with open(os.path.join(self.lib, 'rootpw.py'), 'w') as f:
            f.write("class Wrong(Exception): pass\ndef check(p):\n    if p != 'right': raise Wrong('bad-password')\n")
        self.env = {'PATH': '/usr/bin', 'PRIVOS_ROOT': self.d, 'PRIVOS_SPOOF_LIB': self.lib, 'PRIVOS_HWLOOK': self.d + '/look', 'HOME': self.d}

    def put(self, path, text, mode=0o644):
        p = self.d + path
        os.makedirs(os.path.dirname(p), exist_ok=True)
        if os.path.exists(p):
            os.chmod(p, 0o644)
        with open(p, 'w') as f:
            f.write(text)
        os.chmod(p, mode)

    def read(self, path):
        try:
            with open(self.d + path) as f:
                return f.read()
        except OSError:
            return ''

    def json(self, path):
        return json.loads(self.read(path) or '{}')

    def run(self, *args, text=None):
        r = subprocess.run([sys.executable, '-I', '-B', os.path.join(SPOOF, 'spoof'), *args], env=self.env, input=text, capture_output=True, text=True, timeout=60)
        return r

    def ask(self, *reqs):
        r = self.run('session', text=''.join(json.dumps(q) + '\n' for q in reqs))
        return [json.loads(x) for x in r.stdout.split('\n') if x] or [r.stderr]

    def close(self):
        shutil.rmtree(self.d, ignore_errors=True)


def tables():
    sys.path.insert(0, SPOOF)
    sys.dont_write_bytecode = True
    import parts
    names = [c['name'] for g in parts.CPUS for c in g]
    check('processors: every name once, none longer than what fits into a processor', len(names) == len(set(names)) and all(len(n) <= 47 and n.isascii() for n in names))
    wrong = []
    for g in parts.CPUS:
        for me in g:
            for asked in ('all', 'name'):
                fit, best = parts.cpu_choices(me['name'], asked, me['l3'])
                for c in fit:
                    if c['l3'] > me['l3'] or c['name'] == me['name'] or (asked == 'name' and c['l3'] != me['l3']):
                        wrong.append((me['name'], c['name']))
                if fit and (best is None or best not in fit):
                    wrong.append((me['name'], 'best'))
    check('processors: never more cache than there is, and the same when the processor tells the truth about it', not wrong, wrong[:5])
    wrong = [c['id'] for line in parts.GPUS for c in line if sum(parts._has(c['id'] + ' (RADV X)', o['id']) for l in parts.GPUS for o in l) != 1]
    check('graphics cards: every one is found, and only itself', not wrong, wrong[:5])
    wrong = []
    for line in parts.GPUS:
        for i, me in enumerate(line):
            vk = me['id'] + (' (NVK %s)' % me['chip'] if 'NVIDIA' in me['id'] else ' (RADV %s)' % me['chip'] if 'AMD' in me['id'] else ' (%s)' % me['chip'])
            fit, best = parts.gpu_choices('', vk)
            if [c['id'] for c in fit] != [c['id'] for c in line[i + 1:]] or any(me['id'] in c['vk'].replace(c['id'], '') or (me['chip'] != o['chip'] and me['chip'] in c['vk'])
                                                                              for c, o in zip(fit, line[i + 1:])):
                wrong.append((me['id'], [c['vk'] for c in fit][:2]))
    check('graphics cards: only weaker ones of the same generation, and nothing of the real one is left in the text', not wrong, wrong[:3])
    gl = 'AMD Radeon RX 9070 XT (radeonsi, navi48, ACO, DRM 3.64, 7.1.8-privos)'
    check('... in the text of OpenGL as well', parts.gpu_choices(gl, '')[1]['gl'] == gl.replace(' XT', ''), parts.gpu_choices(gl, '')[1])
    kinds = {}
    for b in parts.BOARDS:
        f = parts.board_fields(b)
        kinds.setdefault(b['maker'], set()).add(tuple(sorted(f)))
        if not all(f[k].isascii() and f[k].isprintable() and f[k] for k in f) or not re.match(r'\d\d/\d\d/20\d\d\Z', f['bios_date']):
            wrong.append(b['id'])
    ids = [b['id'] for b in parts.BOARDS]
    check('mainboards: complete, every one once', not wrong and len(ids) == len(set(ids)) and len({k for v in kinds.values() for k in v}) == 1, (wrong[:3], kinds))
    sockets = {b['socket'] for b in parts.BOARDS}
    lost = [n for n in names if parts.socket_of(n) and not parts.board_choices({'board_name': 'x', 'board_vendor': 'y', 'chassis_type': '3'}, n)[1]]
    check('... and there is one for every desktop processor in the table', not lost and {parts.socket_of(n) for n in names} - {''} == sockets, (lost[:5], sockets))
    r = [parts.ram_choices(t) for t in (16300000, 32000000, 8000000, 7600000, 65000000, 2000000)]
    check('memory: the usual sizes, never more than there is', [b and b['name'] for _, b in r] == ['16 GB', '32 GB', '8 GB', '8 GB', '64 GB', '2 GB']
          and all(c['kb'] <= t for (fit, _), t in zip(r, (16300000, 32000000, 8000000, 7600000, 65000000, 2000000)) for c in fit), [b for _, b in r])


def numbers():
    ns = {'__name__': 'spoof'}
    sys.path.insert(0, SPOOF)
    with open(os.path.join(SPOOF, 'spoof')) as f:
        exec(compile(f.read(), 'spoof', 'exec'), ns)
    check('SipHash: the example of its authors', ns['siphash'](bytes(range(15)), bytes(range(16))) == 0xa129ca6149be45e5, hex(ns['siphash'](bytes(range(15)), bytes(range(16)))))
    key, other, ser = bytes(range(16)), bytes(range(1, 17)), ns['spoof_serial']
    a = ser('S6P7NX0T123456A', key)
    check('serial numbers: the same shape, always the same, another one with another key', re.match(r'[A-Z]\d[A-Z]\d[A-Z]{2}\d[A-Z]\d{6}[A-Z]\Z', a) and a != 'S6P7NX0T123456A' and a == ser('S6P7NX0T123456A', key)
          and a != ser('S6P7NX0T123456A', other), a)
    out = {t: ser(t, key) for t in ('eui.0025385b21404321', 'naa.5000c500a1b2c3d4', '0x5000c500a1b2c3d4', 't10.ATA     Samsung SSD 860 EVO     S3Z8NB0K', '0000:00:14.0', '', '0000000', 'uuid.0a1b2c3d-1111')}
    check('... what is not part of the number stays', out['eui.0025385b21404321'][:4] == 'eui.' and re.match(r'naa\.[0-9a-f]{16}\Z', out['naa.5000c500a1b2c3d4']) and out['0x5000c500a1b2c3d4'][:2] == '0x'
          and out['t10.ATA     Samsung SSD 860 EVO     S3Z8NB0K'].startswith('t10.ATA     Samsung SSD 860 EVO     ') and not out['t10.ATA     Samsung SSD 860 EVO     S3Z8NB0K'].endswith('S3Z8NB0K')
          and out['0000:00:14.0'] == '0000:00:14.0' and out[''] == '' and out['0000000'] == '0000000' and out['uuid.0a1b2c3d-1111'][13] == '-', out)
    # ata_id and scsi_id, replaced
    r = Root()
    try:
        r.put('/var/lib/privos/spoof.json', json.dumps({'v': 1, 'numbers': {'id': 'new', 'key': key.hex()}}))
        r.put('/usr/lib/udev/ata_id', '#!/bin/sh\ncat <<E\nID_ATA=1\nID_MODEL=WDC_WD40EFAX-68JH4N1\nID_SERIAL=WDC_WD40EFAX-68JH4N1_WD-WX12D3456789\nID_SERIAL_SHORT=WD-WX12D3456789\nID_WWN=0x50014ee2bc123456\nE\n', 0o755)
        r.put('/usr/lib/udev/scsi_id', '#!/bin/sh\nexit 1\n', 0o755)
        os.makedirs(r.d + '/sys/class/block')
        got = dict(x.split('=', 1) for x in r.run('serial', '/dev/sda').stdout.split('\n') if x)
        n = ser('WD-WX12D3456789', key)
        check('a SATA disk: the number is another one everywhere, the rest stays', got == {'ID_ATA': '1', 'ID_MODEL': 'WDC_WD40EFAX-68JH4N1', 'ID_SERIAL': 'WDC_WD40EFAX-68JH4N1_' + n, 'ID_SERIAL_SHORT': n,
              'ID_WWN': ser('0x50014ee2bc123456', key)}, got)
        bad_names = [r.run('serial', x).returncode for x in ('/dev/sda1; id', '/dev/nvme0n1', '../sda', 'sda')]
        check('... only for the disks that are meant', bad_names == [1] * 4, bad_names)
    finally:
        r.close()


CARD = 'AMD Radeon RX 9070 XT (RADV NAVI48)'
GL = 'AMD Radeon RX 9070 XT (radeonsi, navi48, ACO, DRM 3.64, 7.1.8-privos)'


def root_side():
    r = Root(gl=GL, vk=CARD)
    try:
        # ---- nothing chosen
        s = r.ask({'do': 'state'})[0]
        p = s.get('real', {})
        check('nothing chosen: the real hardware, and what fits', s['ok'] and s['can'] and not s['on'] and not s['restart'] and s['open'] and p['cpu']['real'].startswith('AMD Ryzen 7 5800X 8-Core')
              and p['cpu']['best'] == 'AMD Ryzen 7 5700X 8-Core Processor' and p['gpu']['real'] == CARD and p['gpu']['best'] == 'AMD Radeon RX 9070' and p['ram']['best'] == '16'
              and p['board']['best'].startswith('B550') and p['board']['real'] == 'Gigabyte Technology Co., Ltd. B550 GAMING X V2', s)
        want = {k: p[k]['best'] for k in p}
        a = r.ask({'do': 'set', 'parts': want}, {'do': 'set', 'parts': want, 'password': 'wrong'}, {'do': 'unlock'})
        check('changing something takes root\'s password', [x.get('error') for x in a] == ['bad-password'] * 3 and not r.read('/var/lib/privos/spoof.json'), a)
        a = r.ask({'do': 'set', 'parts': want | {'cpu': 'AMD Ryzen 9 5950X 16-Core Processor'}, 'password': 'right'}, {'do': 'set', 'parts': {'ram': '64'}}, {'do': 'set', 'parts': {'gpu': 'AMD Radeon RX 7900 XTX'}},
                  {'do': 'set', 'parts': {'x': 'y'}}, {'do': 'set', 'parts': 'y'}, {'do': 'eat'})
        check('never more than there is, nothing that is not offered', [x.get('error') for x in a] == ['choice'] * 4 + ['what'] * 2 and not r.read('/var/lib/privos/spoof.json'), a)
        a = r.ask({'do': 'set', 'parts': want, 'password': 'right'})[0]
        conf = r.json('/var/lib/privos/spoof.json')
        mode = os.stat(r.d + '/var/lib/privos/spoof.json').st_mode & 0o777
        check('the recommended values: chosen, a restart is needed, only root can read the file', a['ok'] and a['restart'] and not a['on'] and a['set'] == want and mode == 0o600 and set(conf) == {'v', *want}, (a, oct(mode)))
        # ---- the next start
        o = r.run('load')
        st, k = r.json('/run/privos/spoof.json'), r.read('/proc/privos_spoof')
        lines = dict(x.split('=', 1) for x in k.strip().split('\n'))
        check('the next start: the kernel gets the values', o.returncode == 0 and lines.get('cpu.name') == want['cpu'] and lines.get('ram.kb') == '16252928' and lines.get('mac') == '1'
              and re.match(r'[0-9a-f]{32}\Z', lines.get('key', '')) and lines.get('dmi.board_name') and 'cpu.l3' not in lines, (o.stderr, k))
        check('... only fields of the mainboard that this computer has', {x[4:] for x in lines if x.startswith('dmi.')} == {'board_vendor', 'board_name', 'bios_vendor', 'bios_version', 'bios_date', 'product_name', 'chassis_type', 'sys_vendor'}, lines)
        check('... the state is written down, without the real values', st['on'] and st['why'] == '' and sorted(st['parts']) == sorted(want) and st['left'] == [] and '5800X 8-Core' not in json.dumps(st)
              and os.stat(r.d + '/run/privos/spoof.json').st_mode & 0o777 == 0o640 and os.stat(r.d + '/run/privos/spoof-real.json').st_mode & 0o777 == 0o600, st)
        d = r.read('/run/privos/drirc')
        check('... OpenGL and Vulkan', 'force_gl_renderer" value="AMD Radeon RX 9070 (radeonsi, navi48' in d and 'force_vk_devicename" value="AMD Radeon RX 9070 (RADV NAVI48)' in d
              and r.read('/run/privos/spoof-apps').split('\n')[1] == 'force_vk_devicename=AMD Radeon RX 9070 (RADV NAVI48)', d)
        n = r.d + '/run/systemd/network/'
        check('... network cards: another address, but not for those of a gateway VM', '52:54:00:aa:bb:01 52:54:00:aa:bb:02' in open(n + '04-privos-gateway.link').read() and 'random' in open(n + '05-privos-spoof.link').read()
              and 'ID_NET_NAME_MAC' in r.read('/run/udev/rules.d/76-privos-spoof.rules'))
        check('... files that would give it away are closed', os.stat(r.d + '/proc/zoneinfo').st_mode & 0o077 == 0 and os.stat(r.d + '/sys/devices/system/cpu/cpufreq/policy0/cpuinfo_max_freq').st_mode & 0o077 == 0)
        check('... and until the services run, this start is a try', os.path.exists(r.d + '/var/lib/privos/spoof-trying') and r.run('settled').returncode == 0 and not os.path.exists(r.d + '/var/lib/privos/spoof-trying'))
        # ---- while it is in force (the files tell something else now)
        r.put('/proc/privos_spoof', 'on=1\ncpuid=name\ntold=1\nram.kb=16300000\n')
        r.put('/proc/cpuinfo', '\n'.join(CPUINFO % (i, 'AuthenticAMD', 25, 33, want['cpu'], 8, '') for i in range(16)))
        r.put('/proc/meminfo', 'MemTotal:       16252928 kB\n')
        a = r.ask({'do': 'state'}, {'do': 'unlock', 'password': 'wrong'}, {'do': 'unlock', 'password': 'right'}, {'do': 'set', 'parts': want}, {'do': 'set', 'parts': want | {'ram': '8'}})
        check('in force: what is really there takes the password', a[0]['on'] and not a[0]['restart'] and 'real' not in a[0] and '5800X 8-Core' not in json.dumps(a[0]) and a[1].get('error') == 'bad-password'
              and a[2]['real']['cpu']['real'].startswith('AMD Ryzen 7 5800X 8-Core') and a[2]['real']['gpu']['real'] == CARD and a[2]['real']['ram']['real'] == 16300000, a[:3])
        check('... the same again changes nothing, something else takes a restart', not a[3]['restart'] and a[4]['restart'] and r.json('/var/lib/privos/spoof.json')['ram']['id'] == '8'
              and r.json('/var/lib/privos/spoof.json')['numbers']['key'] == conf['numbers']['key'], a[3:])
        a = r.ask({'do': 'off', 'password': 'right'})[0]
        check('switched off: the file is gone, a restart is needed', a['ok'] and a['restart'] and a['set'] == {} and not os.path.exists(r.d + '/var/lib/privos/spoof.json'), a)
    finally:
        r.close()

    # ---- starts that go wrong
    def started(conf_of, change=lambda r: None, **kw):
        r = Root(**({'gl': GL, 'vk': CARD} | kw))
        try:
            r.put('/var/lib/privos/spoof.json', json.dumps(conf_of))
            change(r)
            r.run('load')
            return r.json('/run/privos/spoof.json'), r.read('/proc/privos_spoof'), os.path.exists(r.d + '/var/lib/privos/spoof-trying'), r.ask({'do': 'state'}, {'do': 'set', 'password': 'right', 'parts': {'mac': 'new'}})
        finally:
            r.close()

    st, k, trying, a = started(conf, lambda r: r.put('/var/lib/privos/spoof-trying', ''))
    check('the last start did not get through: this one is without the values', not st['on'] and st['why'] == 'unfinished' and k.startswith('on=0') and a[0]['why'] == 'unfinished' and not a[0]['restart'], (st, a[0]))
    check('... until it is chosen again', a[1]['restart'], a[1])
    st, k, trying, a = started(conf, lambda r: r.put('/proc/cmdline', 'root=/dev/sda2 nomodeset\n'))
    check('safe graphics in the boot menu: without the values, and that is no failure', not st['on'] and st['why'] == 'safe' and not trying, st)
    st, k, trying, a = started(conf, cpuid='')
    check('a kernel that cannot do it: said, and nothing half', not st['on'] and st['why'] == 'kernel' and not a[0]['can'] and a[1].get('error') == 'kernel', (st, a))
    st, k, trying, a = started(conf, cpu='AMD Ryzen 5 5600X 6-Core Processor', threads=12, l3=32768, ram=8000000, board=('ASRock', 'B450M Pro4', '3'), cards=(('0x10de', '0x2d05'),))
    check('the disk in another computer: only what fits everywhere', st['on'] and sorted(st['left']) == ['board', 'cpu', 'gpu', 'ram'] and st['parts'] == ['numbers', 'mac'] and 'cpu.name' not in k and 'dmi' not in k and 'ram' not in k, (st, k))
    st, k, trying, a = started({'v': 1, 'cpu': 5, 'ram': {}})
    check('a damaged file: the real hardware, no crash', not st['on'] and st['why'] == 'refused' and not trying, st)

    # ---- other hardware
    def offers(**kw):
        r = Root(**kw)
        try:
            return r.ask({'do': 'state'})[0]['real']
        finally:
            r.close()

    p = offers(cpu='12th Gen Intel(R) Core(TM) i7-12700K', vendor='GenuineIntel', family=6, model=151, threads=20, l3=25600, cpuid='all', board=('Micro-Star International Co., Ltd.', 'PRO Z690-A DDR4(MS-7D25)', '3'))
    check('an Intel processor: the same generation and number of cores', p['cpu']['best'] == '12th Gen Intel(R) Core(TM) i7-12700' and all('i7-127' in c['id'] for c in p['cpu']['choices']) and 'MSI' in p['board']['choices'][0]['name'], p['cpu'])
    p = offers(cpu='AMD Ryzen 7 5800X 8-Core Processor', cpuid='no', flags='hypervisor')
    check('a virtual machine: the processor stays, and it says why', p['cpu']['choices'] == [] and p['cpu']['best'] == '' and p['cpu']['why'] == 'vm' and p['gpu']['why'] == 'soft', p)
    p = offers(cpu='Strange CPU 9000', board=('LENOVO', '21HM', '10'), vk='AMD Radeon RX 9060 (RADV NAVI44)')
    check('nothing fits: it stays real, and it says why', [p[k]['why'] for k in ('cpu', 'board', 'gpu')] == ['unknown', 'laptop', 'last'] and p['numbers']['best'] == 'new', p)


def host():
    tables()
    numbers()
    root_side()


# ---- in the VM ---------------------------------------------------------------------------------------------------------------------------------------------

SERIALS = {'virtio': 'VRT9A7K31B', 'sata': 'WD-WX12D3456789', 'nvme': 'S6P7NX0T123456A', 'usb': '4C530001234567891011'}
MODEL = 'Intel(R) Core(TM) i7-6700K CPU @ 4.00GHz'
MACS = ('52:54:00:5a:11:22',)


def in_vm(image, out, tar):
    import vmdesk
    from vmdesk import Desk, PW
    os.makedirs(out, exist_ok=True)
    if not tar:
        import screensmod
        tar = screensmod.build(os.path.join(out, 'card'), 'testcard') or ''
        if not tar:
            print('without the kernel tree the image was built from (rootfs/sources/linux-VERSION) the monitors and the card names are left out')
    disks = []
    for k in ('sata', 'nvme', 'usb', 'virtio'):
        p = os.path.join(out, k + '.raw')
        with open(p, 'wb') as f:
            f.truncate(8 << 20)
        disks.append(p)
    extra = ['-smbios', 'type=0,vendor=American Megatrends Inc.,version=1.J0,date=07/05/2018,release=5.11', '-smbios', 'type=1,manufacturer=MSI,product=MS-7977,version=2.0,serial=REAL-SYS-12345,uuid=11111111-2222-3333-4444-555555555555',
             '-smbios', 'type=2,manufacturer=MSI,product=Z170A GAMING M7 (MS-7976),version=2.0,serial=REAL-BOARD-777', '-smbios', 'type=3,manufacturer=MSI,version=2.0,serial=REAL-CASE-888',
             '-smbios', 'type=17,manufacturer=Samsung,serial=REALMEM1,part=M378A1K43CB2',
             '-drive', 'file=%s,if=none,id=sata1,format=raw' % disks[0], '-device', 'ide-hd,drive=sata1,bus=ide.1,serial=%s,wwn=0x50014ee2bc123456,model=WDC-WD40EFAX' % SERIALS['sata'],
             '-drive', 'file=%s,if=none,id=nvme1,format=raw' % disks[1], '-device', 'nvme,drive=nvme1,serial=' + SERIALS['nvme'],
             '-drive', 'file=%s,if=none,id=usb1,format=raw' % disks[2], '-device', 'qemu-xhci,id=xhci', '-device', 'usb-storage,bus=xhci.0,drive=usb1,serial=%s,removable=on' % SERIALS['usb'],
             '-drive', 'file=%s,if=none,id=virt1,format=raw' % disks[3], '-device', 'virtio-blk-pci,drive=virt1,serial=' + SERIALS['virtio'],
             '-nic', 'user,model=e1000e,restrict=on,mac=' + MACS[0]]
    if tar:
        extra += ['-drive', 'file=%s,if=none,id=card1,format=raw,readonly=on' % tar, '-device', 'virtio-blk-pci,drive=card1,serial=CARD']
    d = Desk(image, out, extra=extra, mem='3G', cpu='Skylake-Client,vendor=GenuineIntel,model-id=' + MODEL)
    run, user = d.run, lambda s, **kw: d.user(s, show=False, **kw)

    def ask(*reqs):
        """as the desktop user, through the socket"""
        d.put('/tmp/ask.py', 'import json,socket,sys\ns=socket.socket(socket.AF_UNIX); s.settimeout(60); s.connect("/run/privos/spoof.sock"); f=s.makefile("rw")\n'
              'for q in json.loads(open("/tmp/ask.json").read()):\n    f.write(json.dumps(q)+"\\n"); f.flush(); print("ANSWER"+f.readline().strip())\n')
        d.put('/tmp/ask.json', json.dumps(reqs))
        text = run('su user -c "python3 /tmp/ask.py" 2>&1', timeout=150)
        return [json.loads(x) for x in re.findall(r'^ANSWER(\{.*\})\s*$', text, re.M)] or [{'text': text}]

    def look():
        m = re.search(r'^(\{.*\})\s*$', run('su user -c "privos-hardware --json"', timeout=60), re.M)
        return json.loads(m[1]) if m else {}

    def everything():
        """whatever a user can read about the hardware, as text"""
        d.put('/tmp/all.sh', r'''
cat /proc/cpuinfo /proc/meminfo /proc/zoneinfo /proc/swaps /proc/bus/input/devices 2>/dev/null
cat /sys/class/dmi/id/* /sys/class/dmi/id/uevent /sys/block/*/device/* /sys/block/*/serial /sys/block/*/wwid /sys/block/*/device/wwid 2>/dev/null | tr -d '\0'
cat /sys/bus/usb/devices/*/serial /sys/bus/usb/devices/*/uevent /sys/class/net/*/address /sys/class/net/*/uevent 2>/dev/null
cat /run/udev/data/* 2>/dev/null
ls -l /dev/disk/by-id
ip -d link 2>/dev/null
for f in /sys/class/drm/*/edid; do base64 $f; done
''', '755')
        return run('su user -c "sh /tmp/all.sh" 2>/dev/null', timeout=120)

    def restart():
        d.vm.buf = ''
        d.vm.send('systemctl reboot\r')
        ok = d.vm.expect(r'privos login:', 180) and d.vm.login_root(PW)
        run('stty cols 4000')
        return bool(ok)

    real_words = [MODEL, 'Z170A GAMING M7', 'REAL-SYS', 'REAL-BOARD', 'REAL-CASE', 'REALMEM1', '11111111-2222', *SERIALS.values(), *MACS, MACS[0].replace(':', ''), '50014ee2bc123456']
    try:
        check('the VM starts', d.boot())
        run('stty cols 4000')
        run('echo "user:%s" | chpasswd' % PW)
        ram = int(re.search(r'MemTotal:\s+(\d+)', run('head -1 /proc/meminfo'))[1])
        text = everything()
        missing = [w for w in real_words if w not in text]
        check('without the spoof everybody can read all of that', set(missing) <= {'REALMEM1', 'REAL-SYS', 'REAL-BOARD', 'REAL-CASE', '11111111-2222'}, missing)
        check('... except the serial numbers of the memory, which nobody here needs', 'REALMEM1' in missing)
        s = look()
        check('privos-hardware: sees it too', s.get('cpu', {}).get('name') == MODEL and s['asked'].get('cpu') == MODEL and s['board'].get('board_name') == 'Z170A GAMING M7 (MS-7976)'
              and {n['number'] for n in s['numbers']} >= {SERIALS['sata'], SERIALS['nvme'], SERIALS['usb'], SERIALS['virtio']}, s)
        check('off from the beginning', '0' in run('grep on= /proc/privos_spoof') and 'inactive' in run('systemctl is-active privos-spoof.service') and 'enied' in run('su user -c "cat /proc/privos_spoof" 2>&1'))
        a = ask({'do': 'state'})[0]
        p = a.get('real', {})
        check('the settings: measured, and something that fits for every part', a.get('can') and a.get('cpuid') == 'all' and not a['on'] and p['cpu']['best'].startswith('Intel(R) Core(TM) i7-6700 ') and p['board']['best'].startswith('Z170')
              and p['ram']['best'] and p['gpu']['why'] in ('soft', 'unknown'), a)
        out2 = run('su guest -s /bin/sh -c "python3 /tmp/ask.py" 2>&1; su nobody -s /bin/sh -c "python3 /tmp/ask.py" 2>&1')
        check('... not for the guest of the Private session and for strangers', out2.count('PermissionError') == 2, out2)
        want = {k: p[k]['best'] for k in p if p[k]['best']} | {'ram': '1'}
        want['ram'] = p['ram']['choices'][-1]['id'] if p['ram']['choices'] else ''
        a = ask({'do': 'set', 'parts': want}, {'do': 'set', 'parts': want, 'password': 'no'}, {'do': 'set', 'parts': want, 'password': PW})
        check('root\'s password is needed, then it is chosen', [x.get('error') for x in a[:2]] == ['bad-password'] * 2 and a[2].get('ok') and a[2]['restart'] and a[2]['set'] == {k: v for k, v in want.items() if v}, a)
        key = json.loads(re.search(r'\{.*\}', run('python3 -c "import json; print(json.dumps(json.load(open(\'/var/lib/privos/spoof.json\'))))"'))[0])['numbers']['key']

        if tar:                                                # the names of a card for OpenGL and Vulkan: no VM has a card in the table, so this is written by hand
            d.put('/tmp/gpu.py', 'import json,sys\nsys.path.insert(0, "/usr/lib/privos/spooflib")\nimport look\np="/var/lib/privos/spoof.json"; c=json.load(open(p))\n'
                  'c["gpu"]={"id":"AMD Radeon RX 9070","for":look.cards(),"real":["%s","%s"],"gl":"%s","vk":"AMD Radeon RX 9070 (RADV NAVI48)"}\njson.dump(c,open(p,"w"))\nprint(look.cards())\n' % (GL, CARD, GL.replace(' XT', '')))
            print(run('python3 -I /tmp/gpu.py'))

        # ---- the next start
        check('the next start', restart())
        st = run('systemctl is-active privos-spoof.service privos-spoof-settled.service; systemctl --failed --no-legend; journalctl -b -u privos-spoof.service -u privos-spoof-settled.service --no-pager | tail -n 8; ls /var/lib/privos')
        check('... the values are in force, the start has got through', 'spoof: cpu, ' in st and 'spoof-trying' not in st.split('spoof: cpu')[1] and 'failed' not in st, st)
        kern = run('cat /proc/privos_spoof')
        check('... the kernel says so', 'on=1' in kern and 'told=1' in kern and abs(int(re.search(r'ram.kb=(\d+)', kern)[1]) - ram) < 64, kern)
        check('... and takes nothing more', 'not permitted' in run('echo mac=1 > /proc/privos_spoof'))
        s = look()
        check('the processor: every way of asking gives the other name', s['cpu']['name'] == want['cpu'] and s['asked']['cpu'] == want['cpu'] and s['cpu']['trap'], (s['cpu'], s['asked']))
        check('... and a cache that belongs to it', s['cpu']['l3'] == s['asked'].get('l3') and s['cpu']['l3'] <= 16384, (s['cpu'], s['asked']))
        board = s['board']
        check('the mainboard', want['board'] == board['board_name'] and 'REAL' not in json.dumps(board) and board['bios_version'] != '1.J0', board)
        fake = {n['kind'] + n['name']: n['number'] for n in s['numbers']}
        check('the serial numbers: all another one', len(s['numbers']) >= 4 and not {n['number'] for n in s['numbers']} & set(SERIALS.values()), s['numbers'])
        ns = {'__name__': 'spoof'}
        sys.path.insert(0, SPOOF)
        with open(os.path.join(SPOOF, 'spoof')) as f:
            exec(compile(f.read(), 'spoof', 'exec'), ns)
        k = bytes.fromhex(key)
        told = {n['number'] for n in s['numbers']}
        check('... the kernel and the device manager make the same ones', {ns['spoof_serial'](v, k) for v in SERIALS.values()} <= told, ({ns['spoof_serial'](v, k) for v in SERIALS.values()}, told))
        text = everything()
        left = [w for w in real_words if w in text]
        check('nothing of the real hardware is left in all that a user can read', not left, left)
        for w in left:
            i = text.index(w)
            print('      ... %s: %r' % (w, text[max(0, i - 120):i + 60]))
        check('... the disks are still found by their names', len(re.findall(r'/dev/disk/by-id|-> \.\./\.\./(sd|nvme|vd)', text)) >= 3, text[-900:])
        mem = int(re.search(r'MemTotal:\s+(\d+)', run('head -1 /proc/meminfo'))[1])
        free = run('free -k; swapon --show --bytes --noheadings; cat /proc/zoneinfo 2>&1 | head -2; su user -c "cat /proc/zoneinfo /proc/buddyinfo /proc/vmstat" 2>&1 | head -4')
        check('the memory: less is told, everywhere', mem < ram and mem == s['asked']['ram'] and free.count('ermission denied') == 3 and mem < ram * 0.9, (ram, mem, s['asked']['ram'], free))
        m = re.search(r'Mem:\s+(\d+)\s+(\d+)\s+(\d+)', free)
        check('... and it is a sum that is right', m and int(m[2]) + int(m[3]) <= int(m[1]) == mem, free)
        net = [n['address'] for n in s['net']]
        check('the network cards: an invented address that says so', len(net) == 2 and all(int(a[:2], 16) & 3 == 2 for a in net) and not set(net) & set(MACS), net)
        addr = run('networkctl --no-pager --no-legend; ip -4 -o addr; ip -d link | grep -c permaddr; cat /run/udev/rules.d/*privos-spoof*; cat /run/systemd/network/*.link | head -30')
        check('... and the network still works', len(re.findall(r'inet 10\.0\.2\.\d+/24', addr)) == 2 and 'permaddr' not in addr, addr)
        # a program that knows the trick with the hardware address of the card (ethtool)
        d.put('/tmp/perm.py', 'import array,fcntl,socket,struct,os\nfor n in os.listdir("/sys/class/net"):\n    b=array.array("B",struct.pack("II",0x20,32)+b"\\0"*32); a,_=b.buffer_info()\n    s=socket.socket()\n'
              '    try: fcntl.ioctl(s,0x8946,struct.pack("16sP",n.encode(),a)); print(n,bytes(b[8:14]).hex())\n    except OSError as e: print(n,e)\n')
        perm = run('su user -c "python3 /tmp/perm.py"')
        check('... the built-in address is not told', MACS[0].replace(':', '') not in perm and 'enp' in perm + 'enp', perm)
        speed = run('su user -c "/usr/lib/privos/hwlook"; python3 - <<E\nimport subprocess,time\nt=time.time()\nfor i in range(20): subprocess.run([\'/usr/lib/privos/hwlook\'],stdout=-3)\nprint(\'ms\',(time.time()-t)*50)\nE')
        check('... programs that ask the processor still run', '"cpu"' in speed and re.search(r'ms \d', speed), speed)
        a = ask({'do': 'state'}, {'do': 'unlock', 'password': PW})
        check('the settings: in force; what is really there takes root\'s password', a[0]['on'] and 'real' not in a[0] and not a[0]['restart'] and a[1]['real']['cpu']['real'] == MODEL and abs(a[1]['real']['ram']['real'] - ram) < 64
              and a[1]['real']['board']['real'].endswith('(MS-7976)'), a)
        who = run('ls -l /run/privos/spoof*.json /var/lib/privos/spoof.json; su nobody -s /bin/sh -c "cat /run/privos/spoof.json /run/privos/spoof-real.json" 2>&1')
        check('... only for the desktop user', who.count('ermission denied') == 2, who)

        # ---- the desktop
        d.start_desktop(env='')
        n = user('sleep 3; cat /proc/cpuinfo | grep -m1 "model name"; quickshell -p /usr/share/privos/shell ipc --any-display call -- settings open spoof 2>&1; sleep 4')
        d.shot('desktop-spoof')
        check('the desktop runs with it', want['cpu'] in n, n)

        # ---- a card with monitors, and what its drivers call it
        if tar:
            run('mkdir -p /run/screens && tar -xf $(readlink -f /dev/disk/by-id/virtio-* | while read d; do [ "$(blockdev --getsize64 $d)" = %d ] && echo $d; done | head -1) -C /run/screens && sh /run/screens/setup.sh 0 1 2 3; sleep 3' % os.path.getsize(tar))
            seen = {n['number'] for n in look()['numbers'] if n['kind'] == 'monitor'}
            check('the monitors: another number, made in the same way', {ns['spoof_text']('T000000%d' % i, k) for i in (1, 2, 3, 4)} <= seen and not any('T000000' in x for x in seen), seen)
            sums = run("python3 -c \"import glob; print([sum(open(p,'rb').read()[i:i+128]) & 255 for p in glob.glob('/sys/class/drm/card*-*/edid') for i in range(0, len(open(p,'rb').read()), 128)])\"")
            check('... and what they say about themselves is still valid', re.search(r'^\[(0(, )?)+\]', sums, re.M), sums)
            names = user('hyprctl monitors all -j | grep serial', timeout=30)
            check('... the desktop sees the same', 'T000000' not in names, names)
            node = re.search(r'renderD\d+', run('ls -t /dev/dri; ls -d /sys/class/drm/card*-DP-1/device/device/drm/renderD* | tail -1'))
            gl = run('ls -l /etc/drirc; cat /etc/drirc; su user -c "LIBGL_ALWAYS_SOFTWARE=1 /usr/lib/privos/hwlook /dev/dri/%s" 2>&1' % (node[0] if node else 'renderD128'))
            check('OpenGL calls the card by the other name', '"gl": "AMD Radeon RX 9070 (radeonsi, navi48' in gl, gl)
            box = run('su user -c "privos-box --profile viewer --profile gpu -- cat /etc/drirc" 2>&1; su user -c "privos-box --profile viewer -- cat /etc/drirc" 2>&1')
            check('... also in a box, whether it may use the card or not', box.count('force_gl_renderer') == 2 and 'enied' not in box, box)

        # ---- a start that does not get through
        run('touch /var/lib/privos/spoof-trying; sync')
        run('systemctl mask --runtime privos-spoof-settled.service')
        check('a start after one that did not get through', restart())
        s, st = look(), run('cat /run/privos/spoof.json; journalctl -b -u privos-spoof.service --no-pager | tail -3')
        check('... has the real hardware, and says why', s['cpu']['name'] == MODEL and '"unfinished"' in st, st)
        a = ask({'do': 'set', 'parts': want, 'password': PW})[0]
        check('... chosen again: the next start tries it', a.get('ok') and a['restart'], a)
        check('and that one', restart())
        check('... has the other values again, the same as before', {n['kind'] + n['name']: n['number'] for n in look()['numbers']} == fake)
        a = ask({'do': 'off', 'password': PW})[0]
        check('switched off', a.get('ok') and a['restart'] and a['set'] == {}, a)
        check('... the next start', restart())
        s = look()
        check('... has the real hardware', s['cpu']['name'] == MODEL and s['asked']['cpu'] == MODEL and s['board']['board_name'] == 'Z170A GAMING M7 (MS-7976)' and MACS[0] in [n['address'] for n in s['net']], s)
        check('the kernel has nothing to complain about', not re.search(r'BUG:|WARNING:|Oops|Call Trace', run('dmesg')), run('dmesg | grep -A20 -E "BUG:|WARNING:|Oops|Call Trace" | head -40'))
    finally:
        d.close()


def main():
    args = sys.argv[1:]
    if '--host' in args:
        host()
    elif len(args) < 2 or args[0].startswith('-'):
        print(__doc__)
        return 2
    else:
        in_vm(args[0], os.path.abspath(args[1]), args[args.index('--cards') + 1] if '--cards' in args else '')
    print('spooftest: %d checks, %s' % (total, 'all ok' if not bad else '%d FAILED: %s' % (len(bad), '; '.join(bad))))
    return min(len(bad), 100)


if __name__ == '__main__':
    sys.exit(main())
