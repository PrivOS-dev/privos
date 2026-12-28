#!/usr/bin/env python3
"""Renders the installer screens to PNG files on a fake framebuffer and walks through the wizard with scripted keys - no VM
and no disk involved (the backend is replaced by a stub).

    python3 -I tools/installpreview.py OUTDIR [WIDTHxHEIGHT ...] [de]

Checks (any failure -> exit code 1):
  * every drawn text lies completely inside the screen,
  * in the lists the left label never runs into the right-aligned text of the same row,
  * the scripted walk through the wizard builds exactly the plan JSON that the backend expects, and Esc goes back."""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
UIDIR = os.path.normpath(os.path.join(HERE, '..', 'branding', 'ui'))
sys.path.insert(0, UIDIR)
import fbui
fbui.DATA = os.path.join(UIDIR, 'data')
import start as S
import install_ui as I

BAD = []
GIB = 1 << 30


# ----------------------------------------------------------------------------------------------- fakes
class RecFB(fbui.FakeFB):
    """A fake framebuffer that remembers every text it draws (box and string)."""

    def __init__(self, *a):
        super().__init__(*a)
        self.log = []

    def text(self, x, y, s, px, fg, bg, bold=False, anchor='l'):
        w = super().text(x, y, s, px, fg, bg, bold, anchor)
        if anchor == 'c':
            x0 = x - w // 2
        elif anchor == 'r':
            x0 = x - w
        else:
            x0 = x
        self.log.append((x0, y, w, px, s))
        return w

    def clear(self, c):
        super().clear(c)
        self.log = []


class FakeCon:
    """Scripted keyboard: read() hands out the next key(s)."""

    def __init__(self, keys=()):
        self.keys, self.active, self.dirty, self.buf, self.fd = list(keys), True, False, b'', -1
        self.stops = 0

    def read(self, timeout):
        if not self.keys:
            raise RuntimeError('the script ran out of keys (a page waited for input)')
        k = self.keys.pop(0)
        if k == []:
            time.sleep(0.05)                                   # "nothing pressed for a moment": lets background work go on
        return k if isinstance(k, list) else [k]

    def stop(self): self.stops += 1
    def start(self): pass


def disks():
    """What `privos-install list` would say: the live medium, a big empty disk, a disk with Windows and room, a small stick."""
    def part(path, size, fstype, label, n, start, parttype='0FC63DAF-8483-4772-8E79-3D69D8477DE4', mounts=()):
        return dict(path=path, size=size, fstype=fstype, label=label, uuid='1111-2222', parttype=parttype, partlabel='', number=n, start=start, mounts=list(mounts))
    esp = 'C12A7328-F81F-11D2-BA4B-00A0C93EC93B'
    return {'firmware': 'uefi', 'disks': [
        dict(path='/dev/sda', model='USB SanDisk 3.2Gen1', size=16 * GIB, tran='usb', removable=True, readonly=False, pttype='gpt', live=True, mounted=True, free=[],
             stick=dict(why='live', boots=True),
             partitions=[part('/dev/sda1', 1 << 20, None, None, 1, 2048), part('/dev/sda2', 512 << 20, 'vfat', 'PRIVOS-ESP', 2, 4096, esp), part('/dev/sda3', 15 * GIB, 'ext4', 'privos', 3, 1052672, mounts=['/'])]),
        dict(path='/dev/nvme0n1', model='Samsung SSD 980 PRO 1TB', size=1000 * GIB, tran='nvme', removable=False, readonly=False, pttype='gpt', live=False, mounted=False,
             free=[dict(start=2048, size=300 * GIB)],
             partitions=[part('/dev/nvme0n1p1', 100 << 20, 'vfat', 'SYSTEM', 1, 2048, esp),
                         part('/dev/nvme0n1p2', 16 << 20, None, None, 2, 206848, 'E3C9E316-0B5C-4DB8-817D-F92DF00215AE'),
                         part('/dev/nvme0n1p3', 700 * GIB, 'ntfs', 'Windows', 3, 239616, 'EBD0A0A2-B9E5-4433-87C0-68B6B72699C7')]),
        dict(path='/dev/sdb', model='Generic Flash', size=8 * GIB, tran='usb', removable=True, readonly=False, pttype=None, live=False, mounted=False, free=[], partitions=[],
             stick=dict(why='empty', boots=False)),
        dict(path='/dev/sdc', model='Kingston DataTraveler 3.0', size=32 * GIB, tran='usb', removable=True, readonly=False, pttype='dos', live=False, mounted=False, free=[],
             partitions=[part('/dev/sdc1', 32 * GIB, 'vfat', 'KINGSTON', 1, 2048, '0XC')], stick=dict(why='', boots=False)),
        dict(path='/dev/sdd', model='Some Linux Stick', size=4 * GIB, tran='usb', removable=True, readonly=False, pttype='gpt', live=False, mounted=False, free=[],
             partitions=[part('/dev/sdd1', 1 * GIB, 'vfat', 'EFI', 1, 2048, esp)], stick=dict(why='', boots=True)),
        dict(path='/dev/sde', model='Old Stick', size=1 * GIB, tran='usb', removable=True, readonly=False, pttype='dos', live=False, mounted=False, free=[],
             partitions=[part('/dev/sde1', 1 * GIB, 'vfat', '', 1, 63, '0XB')], stick=dict(why='early', boots=False)),
        dict(path='/dev/vdb', model='', size=12 * GIB, tran='virtio', removable=False, readonly=False, pttype=None, live=False, mounted=False, free=[dict(start=2048, size=12 * GIB - (2 << 20))], partitions=[]),
    ]}


STUB = r'''
import json, sys, time
plan = json.loads(sys.stdin.read())
open(sys.argv[1], 'w').write(json.dumps(plan))
for i, (name, pct) in enumerate((('partition', 5), ('format', 15), ('mount', 20), ('copy', 30), ('copy', 60), ('configure', 90), ('bootloader', 95), ('finish', 99))):
    print(json.dumps({'event': 'step', 'name': name, 'pct': pct}), flush=True)
    time.sleep(0.03)
if plan['hostname'] == 'fail':
    print(json.dumps({'event': 'error', 'message': 'grub-install failed: no such device'}), flush=True)
    sys.exit(1)
print(json.dumps({'event': 'done', 'boot': {'entry': 'Boot0000', 'position': 3, 'count': 4, 'order': ['0001', '0006', '0000', '0007']}}), flush=True)
'''


def install_stub(tmp):
    """Replaces the backend: `list` answers with disks(), `describe` accepts, `apply` plays a short installation."""
    stub = os.path.join(tmp, 'apply_stub.py')
    open(stub, 'w').write(STUB)
    wrapper = os.path.join(tmp, 'privos-install')
    open(wrapper, 'w').write('#!/bin/sh\nif [ "$1" = apply ]; then exec python3 -I %s %s/plan.json; fi\ncat >/dev/null\n' % (stub, tmp))
    os.chmod(wrapper, 0o755)
    I.BACKEND = wrapper
    seen = {}

    def backend(*args, plan=None, timeout=120):
        seen.setdefault(args[0], []).append(plan)
        if args[0] == 'list':
            return 0, json.dumps(disks())
        if args[0] == 'describe':
            if plan and plan.get('hostname') == 'bad':
                return 1, json.dumps({'error': 'the host name may only have letters, digits and hyphens'})
            return 0, json.dumps({'ok': True})
        return 1, ''
    I.backend = backend
    I.keyboards = lambda: list(I.KEYBOARDS)                   # the host has no /usr/share/keymaps
    I.Wizard.apply_keymap = lambda self: None                 # never touch the keymap of the computer this runs on
    I.have_cryptsetup = lambda: False
    I.plugged = lambda: []
    return seen


# ----------------------------------------------------------------------------------------------- checks
def check_text(fb, what):
    """Every text must be inside the screen."""
    for x, y, w, px, s in fb.log:
        if x < 0 or x + w > fb.w or y < 0 or y + px > fb.h:
            BAD.append('%s: text %r at (%d,%d) width %d is outside the screen %dx%d' % (what, s[:40], x, y, w, fb.w, fb.h))


def check_rows(fb, what):
    """No two texts may overlap (a label running into the right-aligned text of its row, a note into the last list row)."""
    log = fb.log
    for i in range(len(log)):
        for j in range(i + 1, len(log)):
            x1, y1, w1, p1, s1 = log[i]
            x2, y2, w2, p2, s2 = log[j]
            if x1 + 2 < x2 + w2 and x2 + 2 < x1 + w1 and y1 + 2 < y2 + p2 and y2 + 2 < y1 + p1:
                BAD.append('%s: %r (x %d, y %d, w %d) overlaps %r (x %d, y %d, w %d)' % (what, s1[:30], x1, y1, w1, s2[:30], x2, y2, w2))


# ----------------------------------------------------------------------------------------------- the pages
def pages(ui, wiz, fb, save):
    """Draws every page once with typical content."""
    def draw(page, name):
        fb.clear(S.BG)
        page.draw()
        save(name)
        check_text(fb, name)
        check_rows(fb, name)

    wiz.load_system()
    lang_items = [dict(value=c, label=n) for c, n in I.LANGS]
    draw(I.ListPage(ui, lambda: ui.T('lang_t'), lambda: ui.T('lang_s'), lang_items, step=(1, 12)), 'i-language')
    kb_items = [dict(value=i, label=k[0], right='%s / %s%s' % (k[1], k[2], ':' + k[3] if k[3] else '')) for i, k in enumerate(I.KEYBOARDS)]
    p = I.ListPage(ui, ui.T('kb_t'), ui.T('kb_s'), kb_items, sel=3, filterable=True, step=(2, 12))
    draw(p, 'i-keyboard')
    for ch in 'germ':
        p.key(ch)
    draw(p, 'i-keyboard-filtered')
    zones = I.timezones()
    zi = [dict(value=z, label=z, right=c) for z, c in zones]
    draw(I.ListPage(ui, ui.T('tz_t'), ui.T('tz_s'), zi, sel=next((i for i, (z, _) in enumerate(zones) if z == 'Europe/Berlin'), 0), filterable=True, step=(3, 12)), 'i-timezone')
    wiz.st['disk'] = '/dev/nvme0n1'
    draw(I.ListPage(ui, ui.T('disk_t'), ui.T('disk_s') + ' ' + ui.T('disk_mode_uefi'), wiz.disk_items(), sel=1, step=(4, 12)), 'i-disk')
    d = wiz.disk()
    items = [dict(value='free', label=ui.T('m_free'), detail=ui.T('m_free_d', I.gib(300 * GIB))),
             dict(value='wipe', label=ui.T('m_wipe'), detail=ui.T('m_wipe_d')),
             dict(value='manual', label=ui.T('m_manual'), detail=ui.T('m_manual_d'))]
    draw(I.ListPage(ui, ui.T('method_t'), ui.T('method_s', d['path']), items, step=(5, 12)), 'i-method')
    items[0]['off'] = ui.T('m_free_none', 9)
    draw(I.ListPage(ui, ui.T('method_t'), ui.T('method_s', d['path']), items, step=(5, 12), sel=0), 'i-method-off')
    draw(I.InfoPage(ui, ui.T('cfdisk_t'), ui.T('cfdisk_s', ui.T('cfdisk_efi')), ui.T('cfdisk_go'), {}, step=(6, 12)), 'i-cfdisk')
    assign = {'root': dict(path='/dev/nvme0n1p4', label='/dev/nvme0n1p4  200.0 GiB  ext4', disk='/dev/nvme0n1'),
              'esp': dict(path='/dev/nvme0n1p1', label='/dev/nvme0n1p1  0.1 GiB  vfat', disk='/dev/nvme0n1')}
    draw(I.RolesPage(ui, '/dev/nvme0n1', True, assign, {'root': True, 'esp': False}, step=(7, 12)), 'i-roles')
    ways = [dict(value=k, label=ui.T(k), detail=ui.T(k + '_d')) for k in ('enc_no', 'enc_yes', 'enc_stick', 'enc_both')]
    wiz.st['disk'] = '/dev/nvme0n1'
    draw(I.StickPage(ui, ui.T('stick_t'), ui.T('stick_s'), lambda: [], step=(9, 15)), 'i-stick-none')
    p = I.StickPage(ui, ui.T('stick_t'), ui.T('stick_s'), wiz.stick_items, step=(9, 15))
    if [bool(x['off']) for x in p.items] != [True, False, False, False, False] or p.sel != 1:
        BAD.append('i-stick: which sticks can be chosen: %r' % [(x['value'], x['off']) for x in p.items])
    draw(p, 'i-stick')
    p.sel = 0
    draw(p, 'i-stick-live')
    for why in ('', 'early'):
        items = [dict(value=False, label=ui.T('sf_keep'), detail=ui.T('sf_keep_d'), off=ui.T('stick_erase') if why else ''), dict(value=True, label=ui.T('sf_erase'), detail=ui.T('sf_erase_d'))]
        draw(I.ListPage(ui, ui.T('sf_t'), wiz.stick_name(wiz.disks[3]), items, sel=0, step=(10, 15)), 'i-stick-files' + ('-off' if why else ''))
    draw(S.PasswordPage(ui, 'luks', commit=lambda a, b: True, title=ui.T('luks_title'), desc=ui.T('both_desc'), min_len=8, back=True), 'i-both')
    draw(I.CodePage(ui, 'k7mf-3f9t-b2rx-n8hd-57vp-xc4j'.replace('m', 'n'), step=(11, 15)), 'i-code')
    t = I.TextPage(ui, ui.T('check_t'), ui.T('check_s', 2, 5), '3f9t57v', step=(11, 15))
    draw(t, 'i-code-check')
    t.error = ui.T('check_err')
    draw(t, 'i-code-check-wrong')
    wiz.st.update(layout='wipe', kb=I.KEYBOARDS[3], tz='Europe/Berlin', hostname='privos', lang=ui.lang, encrypt=True, disk='/dev/nvme0n1', stick=wiz.disks[3])
    I.have_cryptsetup = lambda: True
    for unlock, erase in (('stick', False), ('both', True)):
        wiz.st.update(unlock=unlock, erase=erase)
        draw(I.InfoPage(ui, ui.T('sum_t'), ui.T('sum_s'), ui.T('hint_sum'), {}, lines=wiz.summary_lines(), step=(14, 15)), 'i-summary-' + unlock)
    draw(I.InfoPage(ui, ui.T('done_t'), ui.T('done_s'), ui.T('hint_done'), {}, lines=((ui.T('done_stick'), S.TEXT, False),) +
                    tuple(wiz.boot_lines({'entry': 'Boot0000', 'position': 1, 'count': 4, 'order': ['0000', '0001', '0006', '0007']}))), 'i-done-stick')
    I.have_cryptsetup = lambda: False
    wiz.st.update(unlock='phrase', erase=False, stick=None, encrypt=False)
    draw(I.ListPage(ui, ui.T('enc_t'), ui.T('enc_s'), ways, step=(8, 12)), 'i-crypt')
    pw = S.PasswordPage(ui, 'luks', commit=lambda a, b: True, title=ui.T('luks_title'), desc=ui.T('luks_desc'), min_len=8, back=True)
    draw(pw, 'i-luks')
    draw(I.TextPage(ui, ui.T('host_t'), ui.T('host_s'), 'privos', step=(9, 12)), 'i-hostname')
    t = I.TextPage(ui, ui.T('host_t'), ui.T('host_s'), '-bad', step=(9, 12))
    t.error = ui.T('host_err')
    draw(t, 'i-hostname-error')
    draw(S.PasswordPage(ui, 'root', commit=lambda a, b: True, back=True), 'i-rootpw')
    for layout, name in (('wipe', 'wipe'), ('free', 'free'), ('manual', 'manual')):
        wiz.st.update(layout=layout, kb=I.KEYBOARDS[3], tz='Europe/Berlin', hostname='privos', lang=ui.lang, encrypt=layout == 'wipe', assign=assign, fmt={'root': True, 'esp': False})
        wiz.st['disk'] = '/dev/nvme0n1'
        draw(I.InfoPage(ui, ui.T('sum_t'), ui.T('sum_s'), ui.T('hint_sum'), {}, lines=wiz.summary_lines(), step=(11, 12)), 'i-summary-' + name)
    pr = I.ProgressPage.__new__(I.ProgressPage)
    S.Scene.__init__(pr, ui)
    pr.pct, pr.step, pr.shown, pr.logs = 42.0, 'copy', (-1, '', ''), ['boot loader for UEFI installed']
    fb.clear(S.BG)
    pr.draw()
    save('i-progress')
    check_text(fb, 'i-progress')
    draw(I.InfoPage(ui, ui.T('err_t'), 'grub-install failed: cannot find an EFI directory, so the machine would not start. ' * 2, ui.T('hint_err'), {}, color=S.RED), 'i-error')
    draw(I.InfoPage(ui, ui.T('done_t'), ui.T('done_s'), ui.T('hint_done'), {}), 'i-done')
    # the last page of a UEFI installation: where the boot entry ended up (first / further back / none) and how to pick PrivOS
    for tag, boot in (('first', {'entry': 'Boot0000', 'position': 1, 'count': 4, 'order': ['0000', '0001', '0006', '0007']}),
                      ('third', {'entry': 'Boot0000', 'position': 3, 'count': 4, 'order': ['0001', '0006', '0000', '0007']}),
                      ('none', {'error': 'the UEFI variables are not available'})):
        lines = wiz.boot_lines(boot)
        if len(lines) != 2:
            BAD.append('i-done-boot-%s: %d lines, expected 2' % (tag, len(lines)))
        draw(I.InfoPage(ui, ui.T('done_t'), ui.T('done_s'), ui.T('hint_done'), {}, lines=lines), 'i-done-boot-' + tag)
    if wiz.boot_lines(None):
        BAD.append('i-done: a BIOS installation (no boot info) must not show a boot note')


def walk(ui_factory, tmp, seen):
    """Scripted walk through the real wizard: wipe, UEFI, German, with a step back; the plan must come out right."""
    problems = []
    keys = []
    # language: German (down, enter) ; keyboard: filter "german" then enter ; time zone: Enter (Europe/Berlin preselected)
    keys += ['down', 'enter']
    keys += list('german') + ['enter']
    keys += ['enter']
    # disk: the list starts on the first usable disk (the empty big one /dev/nvme0n1 is #2) -> Esc to test going back, then forward again
    keys += ['esc']                      # back to the time zone
    keys += ['enter']                    # time zone again
    keys += ['enter']                    # disk: first usable = /dev/nvme0n1
    # method: free / wipe / manual: pick "wipe" (the list is free, wipe, manual -> first usable is free; go down once)
    keys += ['down', 'enter']
    # encryption page is skipped (no cryptsetup on the host) -> hostname
    keys += ['ctrl-u'] + list('mypc') + ['enter']
    # root password page: fields
    keys += list('rootpass1') + ['enter'] + list('rootpass1') + ['enter']
    keys += list('userpass1') + ['enter'] + list('userpass1') + ['enter']
    # summary: Y
    keys += ['j']
    # progress: waits for ticks; the stub ends after ~0.3 s. FakeCon.read is only used for key reads: give empty reads.
    keys += [[]] * 40
    # done page: Enter -> restart
    keys += ['enter']
    ui, fb = ui_factory(keys)
    wiz = I.Wizard(ui)
    res = wiz.run()
    if res != 'restart':
        problems.append('wizard result %r, expected restart' % res)
    plan = json.load(open(os.path.join(tmp, 'plan.json')))
    want = dict(disk='/dev/nvme0n1', layout='wipe', encrypt=False, hostname='mypc', language='de', keymap='de-latin1', kb_layout='de', kb_variant='',
                timezone='Europe/Berlin', root_password='rootpass1', user_password='userpass1')
    for k, v in want.items():
        if plan.get(k) != v:
            problems.append('plan[%s] = %r, expected %r' % (k, plan.get(k), v))
    return problems


def walk_stick(ui_factory, tmp, seen):
    """The wizard with a key stick and a passphrase: a wrong group of the code first, a look back at the code, a stick whose files stay; then an empty stick alone."""
    problems = []
    I.have_cryptsetup = lambda: True
    real, I.stick.new_code = I.stick.new_code, lambda: '2222-3333-4444-5555-6666-7777'

    class Known:                                               # "random" groups: first the third and the fifth, then the first and the last
        asked = [[4, 2], [0, 5]]

        def sample(self, _r, _n):
            return list(self.asked.pop(0))
    old, I.random.SystemRandom = I.random.SystemRandom, Known
    start = ['enter', 'enter', 'enter', 'enter', 'down', 'enter']              # English, US keyboard, UTC, the big disk, "erase the whole disk"
    names = list('pc') + ['enter']
    pws = list('rootpass1') + ['enter'] + list('rootpass1') + ['enter'] + list('userpass1') + ['enter'] + list('userpass1') + ['enter']
    try:
        keys = start + ['down', 'down', 'down', 'enter']                       # stick and passphrase
        keys += ['down', 'enter', 'enter']                                     # the second usable stick (/dev/sdc), keep its files
        keys += list('langes Wort 1') + ['enter'] + list('langes Wort 1') + ['enter']
        keys += ['enter'] + list('4444-7777') + ['enter', 'esc']               # the code, a wrong group, back to the code
        keys += ['enter'] + list('2222 7777') + ['enter']
        keys += ['ctrl-u'] + names + pws + ['y'] + [[]] * 40 + ['enter']
        ui, _fb = ui_factory(keys)
        if I.Wizard(ui).run() != 'restart':
            problems.append('stick and passphrase: the walk did not end with a restart')
        plan = json.load(open(os.path.join(tmp, 'plan.json')))
        want = dict(encrypt=True, unlock='both', passphrase='langes Wort 1', stick={'path': '/dev/sdc', 'erase': False}, code='2222-3333-4444-5555-6666-7777')
        problems += ['stick and passphrase: plan[%s] = %r, expected %r' % (k, plan.get(k), v) for k, v in want.items() if plan.get(k) != v]

        Known.asked = [[1, 0]]
        keys = start + ['down', 'down', 'enter', 'enter']                      # the stick alone; the first one (/dev/sdb) is empty: nothing is asked about files
        keys += ['enter'] + list('22223333') + ['enter'] + ['ctrl-u'] + names + pws + ['y'] + [[]] * 40 + ['enter']
        ui, _fb = ui_factory(keys)
        I.Wizard(ui).run()
        plan = json.load(open(os.path.join(tmp, 'plan.json')))
        want = dict(encrypt=True, unlock='stick', passphrase='', stick={'path': '/dev/sdb', 'erase': True})
        problems += ['stick alone: plan[%s] = %r, expected %r' % (k, plan.get(k), v) for k, v in want.items() if plan.get(k) != v]
    finally:
        I.stick.new_code, I.random.SystemRandom, I.have_cryptsetup = real, old, lambda: False
    return problems


def main():
    args = sys.argv[1:]
    out = args[0] if args else '.'
    sizes = [a for a in args[1:] if 'x' in a and a[0].isdigit()] or ['1280x800', '1024x768', '800x600', '640x480', '1920x1080', '2560x1440']
    langs = ['de'] if 'de' in args[1:] else ['en', 'de']
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='installpreview-')
    seen = install_stub(tmp)
    font = fbui.Font()
    for size in sizes:
        w, h = (int(v) for v in size.split('x'))
        for lang in langs:
            fb = RecFB(w, h, font)
            ui = S.UI(fb, FakeCon(), lang)
            wiz = I.Wizard(ui)

            def save(name, lang=lang, w=w, h=h, fb=fb):
                if size in ('1280x800', '640x480', '2560x1440'):
                    fb.image().save(os.path.join(out, '%s-%s-%dx%d.png' % (name, lang, w, h)))
            pages(ui, wiz, fb, save)
    # the scripted walk
    def factory(keys):
        fb = RecFB(1280, 800, font)
        ui = S.UI(fb, FakeCon(keys), 'en')
        return ui, fb
    probs = walk(factory, tmp, seen)
    probs += walk_stick(factory, tmp, seen)
    BAD.extend('walk: ' + p for p in probs)
    if BAD:
        print('\n'.join(BAD[:30]))
        print('INSTALLER PREVIEW FAILED (%d problems)' % len(BAD))
        sys.exit(1)
    print('installer preview ok: %d sizes x %d languages, walk-through ok' % (len(sizes), len(langs)))


if __name__ == '__main__':
    main()
