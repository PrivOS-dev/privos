#!/usr/bin/env python3
"""Kleine Fernsteuerung fuer PrivOS-Tests in QEMU (ohne Fenster): serielle Konsole per PTY + QEMU-Monitor.

    from vmdrive import VM
    vm = VM('/pfad/kopie.img', outdir)      # IMMER eine Kopie des Images nehmen, nie das echte privos.img
    vm.boot(); vm.login_root(testpw)        # throwaway password, only for this copy
    vm.sh('uname -r'); vm.shot('a.png'); vm.key('meta_l-ret'); vm.close()

Direkt-Kernel-Boot (wie run-vm.sh), Bildschirm = std-VGA, Screenshots ueber 'screendump' des Monitors.
"""
import atexit, codecs, os, pty, re, select, shutil, socket, subprocess, sys, tempfile, time

LFS = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'rootfs'))
ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[()][0-9A-B]')


OVMF = '/usr/share/edk2/x64'       # UEFI firmware of the host (edk2-ovmf): read-only code + a private copy of the variables


class VM:
    def __init__(self, image, outdir, mem='2G', cpus=2, append_extra='', vga='std', nics=None, direct=True, extra=None,
                 firmware='bios', bus='virtio', cpu=None, vars_file=None, bootindex=True, tpm=None):
        """nics: Liste von QEMU-Argumenten fuer die Netzkarten (Standard: eine User-Net-Karte mit restrict=on, die nichts nach draussen laesst).
        direct=False: wie ein echter PC (Firmware -> GRUB -> Kernel -> initramfs), sonst Direkt-Kernel-Boot (-kernel/-initrd).
        firmware: 'bios' (SeaBIOS), 'uefi' (OVMF) or 'secure' (OVMF that knows Secure Boot; without keys it is in setup mode); only for direct=False.
        tpm: a folder with the state of a TPM 2.0 chip that the VM gets (swtpm on this computer, or SWTPM=its path; an empty folder is a new chip).
        vars_file: UEFI only: keep the variables (boot entries) in this file between VM runs (made from the template if missing); default = a fresh copy in outdir.
        bus: how the disk is attached: 'virtio' | 'nvme' | 'ahci' | 'usb' (xHCI stick) | 'scsi' (virtio-scsi) | 'sata'= ahci | 'cd': a DVD drive, for the ISO
        (an image whose name ends in .iso goes into one by itself, so every test can be run with the ISO, too).
        bootindex: False = no `bootindex=0` on the disk. With it QEMU hands OVMF a boot order that makes OVMF drop boot entries it cannot
        match to a device (the installer's "PrivOS" entry among them): leave it False when the disk is the only one and the NVRAM entries are the test.
        extra: weitere QEMU-Argumente, z.B. ['-device', 'virtio-tablet-pci'] fuer eine Maus mit absoluten Koordinaten (click())."""
        self.outdir = outdir; os.makedirs(outdir, exist_ok=True)
        if image.endswith('.iso') and bus == 'virtio':
            bus, direct = 'cd', False
        self.mon_path = os.path.join(outdir, 'mon.sock')
        if len(os.path.abspath(self.mon_path).encode()) > 100:            # the path of a socket may have at most 107 bytes
            self.mon_path = os.path.join(tempfile.mkdtemp(prefix='privos-vm-'), 'mon.sock')
            atexit.register(shutil.rmtree, os.path.dirname(self.mon_path), True)
        self.buf = ''
        self.serial_log = os.environ.get('VMDRIVE_SERIAL_LOG')            # a file that gets everything the serial console prints (for hangs)
        self._dec = codecs.getincrementaldecoder('utf-8')('replace')      # a character (u-umlaut) can arrive in two reads
        initrd = [f for f in (LFS + '/boot/ucode.img', LFS + '/boot/initramfs-privos.img') if os.path.exists(f)]
        if len(initrd) > 1:                # QEMU takes ONE initrd file for a Linux kernel: the kernel reads archives that are glued together
            glued = os.path.join(outdir, 'initrd-glued.img')
            with open(glued, 'wb') as out:
                for f in initrd:
                    with open(f, 'rb') as src:
                        out.write(src.read())
            initrd = [glued]
        boot = (['-machine', 'vmport=off', *(['-cpu', cpu] if cpu else ['-cpu', 'host']), '-kernel', LFS + '/boot/vmlinuz-privos',
                 *(['-initrd', ','.join(initrd)] if initrd else []),
                 '-append', 'root=PARTLABEL=PrivOS rw console=tty0 console=ttyS0 loglevel=4 ipv6.disable=1 ' + append_extra]
                if direct else ['-machine', 'q35,vmport=off' + (',smm=on' if firmware == 'secure' else ''), '-cpu', cpu or 'max'])
        # vmport=off: QEMU's emulated PC answers the VMware backdoor by default. The kernel then takes the mouse for a VMware one (driver
        # MOUSE_PS2_VMMOUSE: absolute pointer, right for VMware and for a QEMU window) and QEMU drops the RELATIVE moves that the monitor's
        # mouse_move sends (move_to/click_at below): the pointer would never move. A plain PS/2 mouse is what most real computers have.
        if not direct and firmware in ('uefi', 'secure'):
            vars_copy = vars_file or os.path.join(outdir, 'OVMF_VARS.fd')
            if not (vars_file and os.path.exists(vars_file)):
                with open(OVMF + '/OVMF_VARS.4m.fd', 'rb') as src, open(vars_copy, 'wb') as dst: dst.write(src.read())
            boot += ['-drive', 'if=pflash,format=raw,unit=0,readonly=on,file=' + OVMF + ('/OVMF_CODE.secboot.4m.fd' if firmware == 'secure' else '/OVMF_CODE.4m.fd'),
                     '-drive', 'if=pflash,format=raw,unit=1,file=' + vars_copy, *(['-global', 'driver=cfi.pflash01,property=secure,value=on'] if firmware == 'secure' else [])]
        self.tpm, self.chip = tpm, None
        if tpm:
            self.tpm_path = os.path.join(tempfile.mkdtemp(prefix='privos-tpm-'), 'sock')
            atexit.register(shutil.rmtree, os.path.dirname(self.tpm_path), True)
            boot += ['-chardev', 'socket,id=chrtpm,path=' + self.tpm_path, '-tpmdev', 'emulator,id=tpm0,chardev=chrtpm', '-device', 'tpm-crb,tpmdev=tpm0']
        bi = ',bootindex=0' if bootindex else ''
        disk = {'virtio': ['-drive', 'file=%s,if=virtio,format=raw' % image],
                'nvme': ['-drive', 'file=%s,if=none,id=d0,format=raw' % image, '-device', 'nvme,drive=d0,serial=privos0' + bi],
                'ahci': ['-drive', 'file=%s,if=none,id=d0,format=raw' % image, '-device', 'ich9-ahci,id=ahci',
                         '-device', 'ide-hd,drive=d0,bus=ahci.0' + bi],
                'usb': ['-drive', 'file=%s,if=none,id=d0,format=raw' % image, '-device', 'qemu-xhci,id=xhci',
                        '-device', 'usb-storage,drive=d0,bus=xhci.0,id=medium' + bi],        # (monitor('device_del medium') pulls the stick out)
                'cd': ['-drive', 'file=%s,if=none,id=d0,format=raw,media=cdrom,readonly=on' % image, '-device', 'ide-cd,drive=d0' + bi],
                'scsi': ['-drive', 'file=%s,if=none,id=d0,format=raw' % image, '-device', 'virtio-scsi-pci,id=scsi0',
                         '-device', 'scsi-hd,drive=d0,bus=scsi0.0' + bi]}
        disk['sata'] = disk['ahci']
        if not direct:      # several disks (installer tests): the firmware must start from THIS one, not from the first it finds
            disk['virtio'] = ['-drive', 'file=%s,if=none,id=d0,format=raw' % image, '-device', 'virtio-blk-pci,drive=d0' + bi]
        self.cmd = ['qemu-system-x86_64', '-enable-kvm', '-smp', str(cpus), '-m', mem, *boot,
                    *disk[bus],
                    *(nics if nics is not None else ['-nic', 'user,model=virtio-net-pci,restrict=on']),   # hermetic: nothing reaches the real network
                    '-device', 'virtio-rng-pci', *(extra or []),
                    '-vga', vga, '-display', 'none', '-serial', 'stdio',
                    '-monitor', 'unix:%s,server,nowait' % self.mon_path]
        self.m = None; self.p = None; self.mon = None

    # ---- Prozess
    def boot(self):
        self.start()
        return self.expect(r'privos login:', 120)

    def start(self):
        """Start QEMU and connect the monitor, without waiting for the serial login prompt."""
        if self.p and self.p.poll() is None: raise RuntimeError('this VM runs already (after a reset from inside: expect() the login)')
        if os.path.exists(self.mon_path): os.remove(self.mon_path)   # stale socket of a killed QEMU
        if self.tpm:                                                 # (it ends with the QEMU that it belongs to)
            os.makedirs(self.tpm, exist_ok=True)
            self.chip = subprocess.Popen([os.environ.get('SWTPM', 'swtpm'), 'socket', '--tpm2', '--tpmstate', 'dir=' + self.tpm, '--ctrl', 'type=unixio,path=' + self.tpm_path, '--terminate'],
                                         stdin=subprocess.DEVNULL)
            for _ in range(100):
                if os.path.exists(self.tpm_path): break
                time.sleep(0.05)
        m, s = pty.openpty()
        self.p = subprocess.Popen(self.cmd, stdin=s, stdout=s, stderr=s, close_fds=True); os.close(s)
        self.m = m
        for _ in range(100):
            if os.path.exists(self.mon_path): break
            time.sleep(0.1)
        self.mon = socket.socket(socket.AF_UNIX); self.mon.connect(self.mon_path); self.mon.settimeout(3)
        try: self.mon.recv(4096)
        except Exception: pass

    def close(self):
        try: self.send('poweroff\r'); time.sleep(4)
        except Exception: pass
        if self.p and self.p.poll() is None: self.p.kill()
        if self.p: self.p.wait()
        if self.chip:
            try: self.chip.wait(5)
            except subprocess.TimeoutExpired: self.chip.kill()

    # ---- serielle Konsole
    def _read(self, t):
        end = time.time() + t
        while time.time() < end:
            r, _, _ = select.select([self.m], [], [], 0.2)
            if r:
                try: text = self._dec.decode(os.read(self.m, 65536))
                except OSError: return
                self.buf += text
                if self.serial_log:
                    with open(self.serial_log, 'a') as f: f.write(text)

    def expect(self, pat, timeout=30, tail=0):
        """tail: look only at so many characters at the end (for a pattern that ends the text, like a prompt): searching megabytes of
        output again and again for it takes longer than the output does, and meanwhile the machine waits for its serial line."""
        end = time.time() + timeout
        while time.time() < end:
            self._read(0.4)
            if re.search(pat, self.buf[-tail:] if tail else self.buf): return True
        return False

    def send(self, s): os.write(self.m, s.encode())

    def clean(self, s=None): return ANSI.sub('', (self.buf if s is None else s)).replace('\r', '')

    def sh(self, cmd, timeout=60, prompt=r'\S+@privos:[^\n]*[#$] $'):
        """Befehl auf der Konsole ausfuehren, Ausgabe (ohne Echo) zurueckgeben."""
        self.buf = ''
        self.send(cmd + '\r')
        self.expect(prompt, timeout, tail=2000)
        out = self.clean()
        lines = out.split('\n')
        return '\n'.join(lines[1:-1]) if len(lines) > 2 else out

    def run(self, cmd, timeout=60, prompt=r'(?:root|user)@privos:[^\n]*[#$] $'):
        """Like sh(), but robust: the echo of the command is cut off wherever it wrapped, and output that does not end in a
        newline (`... | tr "\\n" ";"`) is kept - the prompt is stripped from the END of the text, not whole lines."""
        self.buf = ''
        self.send(cmd + '\r')
        self.expect(prompt, timeout, tail=2000)
        out = re.sub(prompt, '', self.clean())
        tail = cmd[-24:]
        i = out.find(tail)
        if i >= 0:
            out = out[i + len(tail):]
        return out.strip('\n').strip()

    def login_root(self, pw):
        """First login (empty password -> forced password, in English; no language question), or a later one. pw is a throwaway
        test password of the image copy."""
        began = time.time()
        new, later = r'[Nn]ew password|Neues Passwort', r'\n(?:Password|Passwort): ?$'
        self.buf = ''; self.send('root\r')
        if not self.expect(r'first start|%s|%s' % (new, later), 25) and re.search(r'(^|login:)\s*$', self.clean()):
            self.buf = ''; self.send('root\r')                # (typed while the console was still being set up: it got lost)
            self.expect(r'first start|%s|%s' % (new, later), 25)
        if re.search(later, self.buf):                       # a later login. Many tests count on a system that has settled by now (login itself gives up after 60 seconds)
            time.sleep(max(0, began + 30 - time.time()))
            self.buf = ''; self.send(pw + '\r')
            return self.expect(r'root@privos:', 20)
        if 'first start' in self.buf:
            self.first_start_text = self.clean()
        if self.expect(new, 25):
            self.buf = ''; self.send(pw + '\r'); self.expect(r'Re-enter|erneut', 10)
            self.buf = ''; self.send(pw + '\r')
        return self.expect(r'root@privos:', 20)

    # ---- QEMU-Monitor
    def monitor(self, cmd, wait=0.4):
        self.mon.send((cmd + '\n').encode()); time.sleep(wait)
        try: return self.mon.recv(65536).decode('utf-8', 'replace')
        except Exception: return ''

    def key(self, k, wait=0.4): return self.monitor('sendkey ' + k, wait)

    def type(self, text, fast=False, layout='us'):
        """Type text with real key presses. The monitor sends scancodes of a US keyboard: layout='de' translates the text for a
        console that already runs the German layout (z<->y, - on the slash key, ...). fast=True: about 8 keys per second instead of 2."""
        names = {' ': 'spc', '\n': 'ret', '.': 'dot', '-': 'minus', '/': 'slash', '_': 'shift-minus', ':': 'shift-semicolon',
                 ',': 'comma', '=': 'equal', '+': 'shift-equal', '!': 'shift-1', '@': 'shift-2', '#': 'shift-3'}
        if layout == 'de':
            names.update({'ä': 'apostrophe', 'ö': 'semicolon', 'ü': 'bracket_left', 'ß': 'minus', 'y': 'z', 'z': 'y', '-': 'slash', '_': 'shift-slash', '?': 'shift-minus', '+': 'bracket_right', '#': 'backslash',
                          '*': 'shift-bracket_right', "'": 'shift-backslash', ':': 'shift-dot', ';': 'shift-comma', '"': 'shift-2',
                          '&': 'shift-6', '/': 'shift-7', '(': 'shift-8', ')': 'shift-9', '=': 'shift-0', '!': 'shift-1', '$': 'shift-4',
                          '%': 'shift-5', '@': 'alt_r-q', '<': 'less', '>': 'shift-less', '|': 'alt_r-less'})
        for ch in text:
            k = names.get(ch)
            if k is None:
                k = 'shift-' + names.get(ch.lower(), ch.lower()) if ch.isupper() else ch
            if fast: self.key(k, 0.02); time.sleep(0.1)
            else: self.key(k); time.sleep(0.05)

    def move_to(self, x, y, cursor, tries=40):
        """Pointer to the pixel (x, y). The monitor can only send RELATIVE moves (to the PS/2 mouse), so this goes in steps of at most
        60 px and reads the position back with cursor() -> (x, y) | None (for instance `hyprctl cursorpos`). -> True when it is there."""
        for _ in range(tries):
            c = cursor()
            if not c:
                return False
            dx, dy = x - c[0], y - c[1]
            if abs(dx) <= 3 and abs(dy) <= 3:
                return True
            self.monitor('mouse_move %d %d' % (max(-60, min(60, dx)), max(-60, min(60, dy))), 0.2)
        return False

    def click_at(self, x, y, cursor):
        """Left click at (x, y) (see move_to). -> True when the pointer was really there."""
        there = self.move_to(x, y, cursor)
        self.monitor('mouse_button 1', 0.15)
        self.monitor('mouse_button 0', 0.8)
        return there

    def wheel(self, notches):
        """turn the wheel where the pointer is: > 0 shows what is further down"""
        for _ in range(abs(notches)):
            self.monitor('mouse_move 0 0 %d' % (-1 if notches > 0 else 1), 0.12)
        time.sleep(0.6)

    def shot(self, name, device=None):
        """Screenshot (PNG in outdir). device = the id of a second display card (-device bochs-display,id=disp2): its picture."""
        from PIL import Image
        ppm = os.path.join(self.outdir, name + '.ppm'); png = os.path.join(self.outdir, name + '.png')
        try:
            os.remove(ppm)                                 # a picture left over from an earlier call must not pass for this one
        except OSError:
            pass
        self.monitor('screendump %s -f ppm%s' % (ppm, (' ' + device) if device else '')); time.sleep(0.6)
        # QEMU writes the picture on its own time: on a busy host (an installer copying the system, other test VMs, a desktop in use) that
        # can take longer than the pause above. Wait until the file is there and has stopped growing.
        t0, last = time.time(), -1
        while time.time() - t0 < 30:
            try:
                size = os.path.getsize(ppm)
            except OSError:
                size = -1
            if size > 0 and size == last:
                break
            last = size
            time.sleep(0.3)
        Image.open(ppm).save(png); os.remove(ppm)
        return png
