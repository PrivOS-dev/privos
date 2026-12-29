#!/usr/bin/env python3
"""The installer through its real screens: QEMU boots the installation image (BIOS or UEFI), this test presses keys like a
person would (on the German layout it has just chosen!), installs onto a blank second disk and then boots ONLY that disk.

    python3 -I tools/installuitest.py IMAGE OUTDIR [scenario ...]

scenarios:  wipe-de          BIOS, German, whole disk, passwords typed on the German layout (they contain y, z and -)
            wipe-en-uefi     UEFI, English, US layout
            manual-uefi      UEFI, partitions made beforehand (sfdisk), "by hand": cfdisk hand-over, roles page, root + ESP
            stick-de         BIOS, German, encrypted: a USB stick that is plugged in on its page becomes the key, its files stay; the emergency code is read
                             off the screen, and it opens the disk when the stick is gone
            pulled-uefi      only with the ISO as IMAGE: UEFI, English, started from a USB stick. The stick is pulled out before the restart, as the last page says;
                             the computer has to restart all the same, and PrivOS has to come up from the disk

IMAGE may be the ISO, too: it lies in a DVD drive then (except in pulled-uefi).

Screens that can be compared exactly are compared pixel by pixel with the same scene rendered on the host from
branding/ui; every step leaves a screenshot in OUTDIR/<scenario>/. IMAGE should be a throw-away dev image: the test works on
reflink copies next to it and deletes them. Hermetic: the VM's network is QEMU "restrict=on"."""
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from vmdrive import VM
import installtest as IT
UIDIR = os.path.normpath(os.path.join(HERE, '..', 'branding', 'ui'))
sys.path.insert(0, UIDIR)
import fbui
fbui.DATA = os.path.join(UIDIR, 'data')
import start
import install_ui as I
from PIL import Image, ImageChops, ImageDraw

W, H = 1280, 800
FONT = fbui.Font()


# ----------------------------------------------------------------------------------------------- host renderings
def host_ui(lang):
    fb = fbui.FakeFB(W, H, FONT)
    ui = start.UI(fb, None, lang)
    ui.can_install = True
    return ui, fb


def render(ui, fb, scene):
    scene.draw()
    return fb.image()


def differs(got, exp, ignore=()):
    d = ImageChops.difference(got, exp).convert('L').point(lambda v: 255 if v > 8 else 0)
    dr = ImageDraw.Draw(d)
    for r in ignore:
        dr.rectangle(r, fill=0)
    return d.getbbox()


class Run:
    """One scenario: the VM, the screenshots, the checks."""

    def __init__(self, outdir, name):
        self.dir = os.path.join(outdir, name)
        os.makedirs(self.dir, exist_ok=True)
        self.n = 0
        self.res = {'scenario': name, 'ok': False, 'problems': [], 'pages': {}}
        self.vm = None
        self.layout = 'us'

    def problem(self, text):
        self.res['problems'].append(text)
        print('   PROBLEM: ' + text, flush=True)

    def shot(self, label):
        self.n += 1
        return self.vm.shot('%02d-%s' % (self.n, label))

    def page(self, label, exp=None, tries=40, wait=0.7, ignore=()):
        """Waits until the screen shows the page (exp = host rendering) - or, without exp, until the screen stops changing.
        Leaves a screenshot. -> True / False"""
        last, same = None, 0
        for _ in range(tries):
            time.sleep(wait)
            path = self.vm.shot('tmp')
            got = Image.open(path).convert('RGB')
            if exp is not None:
                if differs(got, exp, ignore) is None:
                    self.n += 1
                    os.replace(path, os.path.join(self.dir, '%02d-%s.png' % (self.n, label)))
                    self.res['pages'][label] = 'exact'
                    return True
            else:
                same = same + 1 if last is not None and differs(got, last) is None else 0
                last = got
                if same >= 2:
                    self.n += 1
                    os.replace(path, os.path.join(self.dir, '%02d-%s.png' % (self.n, label)))
                    self.res['pages'][label] = 'seen'
                    return True
        self.n += 1
        os.replace(self.vm.shot('tmp'), os.path.join(self.dir, '%02d-%s-FAILED.png' % (self.n, label)))
        if exp is not None:
            exp.save(os.path.join(self.dir, '%02d-%s-expected.png' % (self.n, label)))
            self.res['pages'][label] = 'differs'
            self.problem('the screen "%s" is not what the code draws' % label)
        else:
            self.problem('the screen "%s" never settled' % label)
        return False

    def key(self, *keys, wait=0.5):
        for k in keys:
            self.vm.key(k, wait)

    def type(self, text):
        self.vm.type(text, fast=True, layout=self.layout)
        time.sleep(0.3)


# ----------------------------------------------------------------------------------------------- the scenarios
def groups_on_screen(r, ui, fb, step):
    """the emergency code, read off the screen: every place is compared with all the letters it can be -> its groups, or None"""
    letters, n, size = '23456789bcdefghjknprstvx', 6, None
    got = Image.open(r.shot('code')).convert('RGB')
    pages = {c: render(ui, fb, I.CodePage(ui, '-'.join([c * 4] * n), step=step)).copy() for c in letters}
    blank = render(ui, fb, I.CodePage(ui, '-'.join(['    '] * n), step=step)).copy()
    # where the letters stand: a row of cells for every group, from the widest of them
    boxes = []
    x, w = I.column(ui)
    cw = w // 3
    for i in range(n):
        ink = None
        for p in pages.values():
            d = ImageChops.difference(p, blank).convert('L').point(lambda v: 255 if v > 8 else 0).crop((x + (i % 3) * cw, 0, x + (i % 3 + 1) * cw, H))
            b = d.crop((0, 0, cw, H)).getbbox()
            ink = b if ink is None else (min(ink[0], b[0]), min(ink[1], b[1]), max(ink[2], b[2]), max(ink[3], b[3]))
        rows = [y for y in range(ink[1], ink[3])]
        half = (rows[0] + rows[-1]) // 2
        top, bottom = (ink[1], half) if i < 3 else (half, ink[3])
        size = (ink[2] - ink[0]) / 4
        boxes.append([(round(x + (i % 3) * cw + ink[0] + k * size), top, round(x + (i % 3) * cw + ink[0] + (k + 1) * size), bottom) for k in range(4)])
    out = []
    for cells in boxes:
        g = ''
        for c in cells:
            far = {l: sum(ImageChops.difference(got.crop(c), p.crop(c)).convert('L').histogram()[9:]) for l, p in pages.items()}
            best = min(far, key=far.get)
            if far[best]:
                return None
            g += best
        out.append(g)
    whole = render(ui, fb, I.CodePage(ui, '-'.join(out), step=step))
    return out if differs(got, whole) is None else None


def stick_pages(r, ui, fb, wiz, plan):
    """from the page "Key stick" to the last one about encryption -> did it work?"""
    r.page('stick-none')
    r.vm.monitor('device_add ' + IT.plug(1))                    # somebody plugs it in: it shows up by itself
    time.sleep(4)
    r.page('stick')
    r.key('ret', wait=1.5)
    r.page('files')
    r.key('ret', wait=1.5)                                      # "Keep it"
    r.page('code-shown')
    groups = groups_on_screen(r, ui, fb, wiz.stepno('code'))
    if not groups:
        r.problem('the emergency code cannot be read off the screen')
        return False
    plan['code'] = '-'.join(groups)
    r.key('ret', wait=1.0)
    r.page('code-asked')
    got = Image.open(r.vm.shot('tmp')).convert('RGB')
    pair = next(((a, b) for a in range(6) for b in range(a + 1, 6) if differs(got, render(ui, fb, I.TextPage(ui, ui.T('check_t'), ui.T('check_s', a + 1, b + 1), '', lambda v: '',
                                                                                                     step=wiz.stepno('code'), maxlen=20))) is None), None)
    if not pair:
        r.problem('the question for two groups of the code is not what the code draws')
        return False
    r.type('2222 3333' if groups[pair[0]] + groups[pair[1]] != '22223333' else '4444 5555')
    r.key('ret', wait=1.0)
    r.page('code-wrong')
    r.key('ctrl-u', wait=0.3)
    r.type(groups[pair[0]] + ' ' + groups[pair[1]])
    r.key('ret', wait=1.5)
    return True


def install_through_screens(r, plan, fw, lang, uefi, manual=None):
    """Everything from the welcome page to the done page. -> True when the done page showed up."""
    ui_en, fb_en = host_ui('en')
    wiz = I.Wizard(ui_en)
    I.have_cryptsetup = lambda: True                          # the image has cryptsetup: whole-disk installs ask about encryption (one more step)
    wiz.st['layout'] = 'wipe'                                 # the first pages are drawn before the method is chosen: the step count is that of a whole-disk install

    def stepno(name):
        return wiz.stepno(name)

    if not r.page('welcome', render(ui_en, fb_en, start.Welcome(ui_en, b_key='welcome_iso' if r.iso else 'welcome_b', installer=True)), tries=80):
        return False
    r.key('i', wait=0.8)
    langs = [dict(value=c, label=n) for c, n in I.LANGS]
    mk = lambda ui, sel: I.ListPage(ui, lambda: ui.T('lang_t'), lambda: ui.T('lang_s'), langs, sel=sel, step=stepno('language'), on_move=lambda *a: None)
    if not r.page('language', render(ui_en, fb_en, mk(ui_en, 0))):
        return False
    if lang == 'de':
        ui_de, fb_de = host_ui('de')
        r.key('down', wait=0.8)
        if not r.page('language-de', render(ui_de, fb_de, mk(ui_de, 1))):
            return False
    r.key('ret', wait=1.0)
    # keyboard (the default of the language is preselected), time zone (same)
    r.page('keyboard')
    r.key('ret', wait=1.5)
    r.layout = 'de' if lang == 'de' else 'us'
    r.page('timezone')
    r.key('ret', wait=1.5)
    r.page('disk')
    r.key('ret', wait=2.0)
    r.page('method')
    if manual:
        r.key('down', wait=0.6)                                  # wipe, manual -> manual
        r.key('ret', wait=1.0)
        r.page('cfdisk-info')
        r.key('ret', wait=2.5)                                   # opens cfdisk on the text console
        r.page('cfdisk')
        r.key('q', wait=2.5)                                     # nothing changed: quit
        r.page('roles-empty')
        # root: Enter -> pick -> first partition that is offered; the order is the order on the disk
        r.key('ret', wait=1.0)
        r.page('pick-root')
        r.key(*manual['root_keys'], wait=0.6)
        r.key('ret', wait=1.0)
        if uefi:                                                 # the cursor moved on to the EFI row
            r.key('ret', wait=1.0)
            r.page('pick-esp')
            r.key(*manual['esp_keys'], wait=0.6)
            r.key('ret', wait=1.0)
        r.page('roles-set')
        r.key('end', wait=0.4)                                   # "Continue"
        r.key('ret', wait=1.5)
    else:
        r.key('ret', wait=1.5)
        # the encryption page (not for "by hand"): compared exactly, then "No encryption" (the default), or a stick as the key
        ui_c, fb_c = (host_ui('de') if lang == 'de' else (ui_en, fb_en))
        enc_items = [dict(value=v, label=ui_c.T(k), detail=ui_c.T(k + '_d')) for v, k in (('', 'enc_no'), ('phrase', 'enc_yes'), ('stick', 'enc_stick'), ('both', 'enc_both'))]
        if not r.page('crypt', render(ui_c, fb_c, I.ListPage(ui_c, ui_c.T('enc_t'), ui_c.T('enc_s'), enc_items, sel=0, step=stepno('crypt')))):
            return False
        if plan.get('encrypt'):
            r.key('down', 'down', wait=0.6)
            r.key('ret', wait=1.5)
            wiz.st.update(encrypt=True, unlock='stick')
            wiz.ui = ui_c
            if not stick_pages(r, ui_c, fb_c, wiz, plan):
                return False
        else:
            r.key('ret', wait=1.5)
    r.page('hostname')
    r.key('ctrl-u', wait=0.3)
    r.type(plan['hostname'])
    r.key('ret', wait=1.0)
    for acct, pw in (('root', plan['root_password']), ('user', plan['user_password'])):
        r.page('pw-' + acct)
        r.type(pw)
        r.key('ret', wait=0.6)
        r.type(pw)
        r.key('ret', wait=1.5)
    r.page('summary')
    r.key('j' if lang == 'de' else 'y', wait=1.0)
    # the installation: screenshots now and then, until the done page is there
    ui_t, fb_t = host_ui(lang)
    done = done_page(ui_t, fb_t, uefi, plan.get('encrypt'))
    t0 = time.time()
    time.sleep(3)
    r.shot('progress')                                          # it never settles (the bar moves): one picture is enough
    while time.time() - t0 < 900:
        time.sleep(8)
        got = Image.open(r.vm.shot('tmp')).convert('RGB')
        if differs(got, done) is None:
            r.n += 1
            os.replace(os.path.join(r.dir, 'tmp.png'), os.path.join(r.dir, '%02d-done.png' % r.n))
            r.res['install_s'] = round(time.time() - t0)
            r.res['pages']['done'] = 'exact'
            return True
    r.n += 1
    os.replace(r.vm.shot('tmp'), os.path.join(r.dir, '%02d-done-FAILED.png' % r.n))
    r.problem('the done page did not come within 15 minutes' + (' (for a UEFI installation it has to say that the boot entry is first)' if uefi else ''))
    return False


def done_page(ui, fb, uefi, stick=False):
    """The last page as the code draws it. A BIOS installation says nothing about boot entries; a UEFI installation says where the entry
    ended up in the firmware's boot order - in a fresh virtual firmware it has to be first (a page with another line fails the comparison)."""
    boot = {'entry': 'Boot0000', 'position': 1, 'count': 1, 'order': ['0000']} if uefi else None
    key = ((ui.T('done_stick'), I.TEXT, False),) if stick else ()
    page = I.InfoPage(ui, ui.T('done_t'), ui.T('done_s'), ui.T('hint_done'), {}, lines=key + tuple(I.Wizard(ui).boot_lines(boot)))
    return render(ui, fb, page).copy()


def scenario(image, outdir, name):
    sc = {'wipe-de': dict(fw='bios', lang='de'), 'wipe-en-uefi': dict(fw='uefi', lang='en'), 'manual-uefi': dict(fw='uefi', lang='en', manual=True), 'stick-de': dict(fw='bios', lang='de', stick=True),
          'pulled-uefi': dict(fw='uefi', lang='en', pulled=True)}[name]
    fw, lang, manual = sc['fw'], sc['lang'], sc.get('manual')
    r = Run(outdir, name)
    r.iso = image.endswith('.iso')
    r.pulled = r.iso and sc.get('pulled')
    live = os.path.join(os.path.dirname(image), 'iu-%s-live.%s' % (name, 'iso' if r.iso else 'img'))
    tgt = os.path.join(os.path.dirname(image), 'iu-%s-target.img' % name)
    plan = dict(layout='manual' if manual else 'wipe', hostname=name.replace('-', ''), language=lang,
                keymap='de-latin1' if lang == 'de' else 'us', kb_layout='de' if lang == 'de' else 'us', kb_variant='',
                timezone='Europe/Berlin' if lang == 'de' else 'UTC', root_password=IT.PW, user_password=IT.UPW)
    vm = vm2 = vm3 = None
    stick, usb = os.path.join(r.dir, 'stick.img'), []
    try:
        subprocess.run(['cp', '--reflink=always', image, live], check=True)
        if sc.get('stick'):
            plan.update(encrypt=True, unlock='stick')
            IT.make_stick(stick, 'label: dos\nstart=1MiB, type=c\n', files=[('LETTER.TXT', 'my letter')])
            usb = IT.stick_args(stick)
        subprocess.run(['truncate', '-s', '12G', tgt], check=True)
        if manual:
            # a GPT disk with an ESP and a root partition and some free space; the UI shows what it finds
            subprocess.run(['sfdisk', '-q', tgt], input='label: gpt\nstart=2048, size=512MiB, type=U\nstart=, size=9GiB, type=L\n', text=True, check=True)
            manual = dict(root_keys=['down'], esp_keys=[])      # the pick list: [partition 1 (ESP), partition 2] in disk order
        vm = r.vm = VM(live, r.dir, mem='3G', cpus=2, direct=False, firmware=fw, bus='usb' if r.pulled else 'virtio', extra=[*IT.extra_drive(tgt, 't0', 'virtio', 'target0'), *usb])
        vm.start()
        if not install_through_screens(r, plan, fw, lang, fw == 'uefi', manual):
            r.res['serial_tail'] = vm.clean()[-1200:]
            return r.res
        # what the live system looked like (for the comparison of owners and modes); the live VM still runs
        if vm.login_root(IT.PW):
            box = IT.Box(vm)
            box.sh('stty cols 250')
            live_info = {'homes': box.sh('stat -c "%n %U:%G %a" /home/user /home/guest /root | tr "\\n" ";"')}
        else:
            r.problem('cannot log in on the live system (serial)')
            live_info = {'homes': ''}
        if r.pulled:                                            # the last page says: take the medium out, then restart
            r.res['cached'] = box.sh('grep -E "^(MemFree|MemAvailable|Cached|Dirty)" /proc/meminfo | tr -s " " | tr "\\n" ";"')
            vm.monitor('device_del medium', 2)
            time.sleep(5)
        t0 = time.time()
        vm.buf = ''
        r.key('ret', wait=1.0)                                  # the done page: restart now
        r.res['restart'] = bool(vm.expect(r'reboot: Restarting system', 90))
        r.res['restart_s'] = round(time.time() - t0, 1)
        if not r.res['restart']:
            r.problem('the computer does not restart after the installation: ' + vm.clean()[-600:])
            r.shot('no-restart')
        elif r.pulled:                                          # ... and what comes then, with nobody touching anything: the new PrivOS, from the disk
            vm.monitor('stop', 0.2)
            subprocess.run(['cp', '--reflink=auto', tgt, tgt + '.first'], check=True)        # (as the installer has left it: the checks below want to see its first start)
            vm.buf = ''
            t0 = time.time()
            vm.monitor('cont')
            r.res['comes_back'] = bool(vm.expect(re.escape(plan['hostname']) + r' login:', 180))
            r.res['comes_back_s'] = round(time.time() - t0, 1)
            if not r.res['comes_back']:
                r.problem('after the restart the installed PrivOS does not start by itself: ' + vm.clean()[-600:])
            time.sleep(6)
            r.shot('comes-back')
            vm.close()
            os.replace(tgt + '.first', tgt)
        vm.close()
        vm = r.vm = None
        # boot only the installed disk
        r.res['target'] = {}
        box, vm2 = IT.boot_target(tgt, r.dir, 'installed-' + fw, fw, 'virtio', plan, r.res, live_info, want_entry=False,
                                  extra=[*usb, '-device', IT.plug(1)] if usb else None)
        if box:
            IT.user_login_check(box, plan, r.res, 'installed-' + fw)
        if box and usb:                                         # the stick is lost: the code that was on the screen opens the disk
            vm2.send('poweroff\r')
            if not vm2.expect(r'Power down', 90):
                r.problem('the installed system does not switch off')
            vm2.close()
            vm2 = None
            letter = subprocess.run(['mtype', '-i', stick + '@@1M', '::LETTER.TXT'], capture_output=True, text=True).stdout
            if letter != 'my letter':
                r.problem('the file on the stick is gone: %r' % letter)
            IT.console_to_serial(tgt, None, r.res)               # (the question belongs on the screen; this test reads it on the serial line)
            vm3 = VM(tgt, os.path.join(r.dir, 'code'), mem='2G', cpus=2, direct=False, firmware=fw, bus='virtio', bootindex=False)
            vm3.start()
            if not vm3.expect(r'Kein Stick\? Tippe den Notfall-Code', 240):
                r.problem('without the stick the start does not ask for the emergency code: ' + vm3.clean()[-500:])
            vm3.send(plan['code'].replace('-', ' ') + '\r')
            if not vm3.expect(r'%s login:' % plan['hostname'], 240):
                r.problem('the emergency code from the screen does not open the disk: ' + vm3.clean()[-500:])
        r.res['ok'] = not r.res['problems']
    except Exception as e:
        import traceback
        r.problem('exception: %r' % e)
        r.res['trace'] = traceback.format_exc()[-1500:]
    finally:
        for v in (vm, vm2, vm3):
            if v:
                v.close()
        for f in (live, tgt, stick):
            if os.path.exists(f) and not os.environ.get('IT_KEEP'):
                os.remove(f)
    return r.res


def main():
    import json
    image, outdir = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    names = sys.argv[3:] or ['wipe-de']
    os.makedirs(outdir, exist_ok=True)
    bad = 0
    for n in names:
        res = scenario(image, outdir, n)
        print(json.dumps(res, indent=1), flush=True)
        print('%s: %s' % (n, 'OK' if res['ok'] else 'FAIL ' + '; '.join(res['problems'])), flush=True)
        bad += not res['ok']
    print('installuitest: %d of %d scenarios failed' % (bad, len(names)))
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
