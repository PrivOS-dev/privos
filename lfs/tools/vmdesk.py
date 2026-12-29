#!/usr/bin/env python3
"""Helpers for tests that need the desktop of a PrivOS TEST image: boot, log in on the serial console (throwaway password,
only for the disposable copy), start the Hyprland session of `user` on VT2 like a user would, run commands as that user with the
session environment (Wayland, D-Bus, Hyprland socket), take screenshots, and fetch files out of the VM.

    from vmdesk import Desk
    d = Desk(image_copy, outdir, extra=[...])
    d.boot(); d.start_desktop(role='gateway' | None)
    print(d.user('hyprctl monitors -j')); d.shot('a'); d.close()

Run it on a disposable copy only (cp --reflink=always)."""
import base64, os, re, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vmdrive import VM

PW = 'privos-test-only-1'
ENV_CMD = ("pid=$(pgrep -u user -n quickshell); tr '\\0' '\\n' < /proc/$pid/environ | "
           "grep -E '^(DBUS_SESSION_BUS_ADDRESS|WAYLAND_DISPLAY|XDG_RUNTIME_DIR|HYPRLAND_INSTANCE_SIGNATURE)=' | "
           "sed \"s/^/export /;s/=/='/;s/\\$/'/\" > /tmp/qsenv; chmod 644 /tmp/qsenv; wc -l < /tmp/qsenv")


class Desk:
    def __init__(self, image, outdir, **kw):
        kw.setdefault('mem', '2G')
        kw.setdefault('cpus', 2)
        kw.setdefault('direct', False)
        self.vm = VM(image, outdir, **kw)
        self.outdir = outdir
        self.log = True

    # ---- plain console
    def run(self, cmd, timeout=60, show=True):
        if show and self.log:
            print('$', cmd[:200], flush=True)
        out = self.vm.sh(cmd, timeout=timeout)
        if show and self.log:
            print(out, flush=True)
        return out

    def put(self, path, data, mode='644'):
        if isinstance(data, str):
            data = data.encode()
        b = base64.b64encode(data).decode()
        self.run('rm -f /tmp/put.b64', show=False)
        for i in range(0, len(b), 600):
            self.run("printf '%%s' '%s' >> /tmp/put.b64" % b[i:i + 600], show=False)
        self.run("base64 -d /tmp/put.b64 > '%s' && chmod %s '%s'" % (path, mode, path), show=False)

    def get(self, path, timeout=120):
        """File out of the VM (base64 over the serial console) -> bytes, b'' if there is none"""
        for _ in range(3):                                             # (the kernel writes to this console, too: a message in the middle of the file, and it has to come once more)
            out = self.vm.sh("echo BEGIN-OF''-FILE; base64 -w0 '%s'; echo; echo END-OF''-FILE" % path, timeout=timeout)   # (the console also shows the command)
            m = re.search(r'BEGIN-OF-FILE\s+([A-Za-z0-9+/=]*)\s*END-OF-FILE', out)
            if m:
                return base64.b64decode(m.group(1))
            if 'No such file' in out:
                break
            print('      (%s did not come through the console: %s)' % (path, ' '.join(l for l in out.splitlines() if len(l) < 200)[-300:]), flush=True)
        return b''

    # ---- boot, login, desktop
    def boot(self, password=PW):
        ok = self.vm.boot() and self.vm.login_root(password)
        self.run('echo "user:%s" | chpasswd' % password, show=False)
        return ok

    def start_desktop(self, role=None, wait=16, env='', login=False):
        """role='gateway': choose the Gateway role first (what the start screen's Gateway card does). env: variables for the session
        ('NAME=value NAME=value'), for instance AQ_DRM_DEVICES to choose the graphics card. login=True: as the start screen does it, through login
        (su takes the text console away from what it starts, login does not); there is no /tmp/desktop.log then."""
        if role == 'gateway':
            self.run('/usr/lib/privos/role start gateway; cat /run/privos/role')
        # (-f: after a first session the console still counts as used, and openvt would do nothing at all)
        if login:
            self.run('openvt -f -s -c 2 -- env PRIVOS_START=desktop %s /bin/login -p -f user; sleep %d; echo started' % (env, wait))
        else:
            self.run("openvt -f -s -c 2 -- sh -c 'su - user -c \"%s\" > /tmp/desktop.log 2>&1'; sleep %d; echo started" % (('env %s ' % env if env else '') + 'privos-desktop', wait))
        for _ in range(30):
            out = self.run("pgrep -u user -x Hyprland >/dev/null && pgrep -u user -x quickshell >/dev/null && echo UP || echo down", 15, show=False)
            if 'UP' in out:
                break
            time.sleep(2)
        time.sleep(3)
        self.run(ENV_CMD, show=False)

    def user(self, script, show=True, timeout=60):
        """Run a small shell script as `user` with the session environment; -> its output"""
        self.put('/tmp/u.sh', '. /tmp/qsenv\n' + script + '\n', '755')
        return self.run("su user -c 'sh /tmp/u.sh' 2>&1", timeout=timeout, show=show)

    def hyprctl(self, args, show=True):
        return self.user('hyprctl ' + args, show=show)

    def eval(self, lua, show=True):
        """Run a Lua string in Hyprland (hyprctl eval)"""
        self.put('/tmp/e.lua', lua)
        return self.user('hyprctl eval "$(cat /tmp/e.lua)"', show=show)

    # ---- pictures
    def shot(self, name, **kw):
        return self.vm.shot(name, **kw)

    def grim(self, name, output=None, scale=None, region=None):
        """Screenshot of ONE output, or of a part of the desktop ('x,y WxH'), made inside the VM (grim) -> path of the PNG on the host"""
        opt = ('-o %s ' % output if output else '') + ('-s %s ' % scale if scale else '') + ('-g "%s" ' % region if region else '')
        self.user('grim %s/tmp/g.png' % opt, show=False)
        data = self.get('/tmp/g.png')
        path = os.path.join(self.outdir, name + '.png')
        with open(path, 'wb') as f:
            f.write(data)
        return path

    def close(self):
        try:
            self.vm.close()
        except Exception:
            pass
