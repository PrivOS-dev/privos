#!/usr/bin/env python3
"""Runs the whole PrivOS test suite and prints one table at the end.

    python3 -I tools/testall.py IMAGE OUTDIR [--host-only | --vm-only] [--jobs N] [--only NAME,NAME] [--skip NAME,NAME] [--list]

The host tests need nothing but Python (and Pillow, for the pictures). The VM tests need QEMU with KVM, OVMF and a PrivOS image.
IMAGE is never changed: a test that sets throwaway passwords or writes to the disk gets its own copy next to IMAGE (`cp --reflink=auto`:
instant on btrfs and XFS, a full copy elsewhere), deleted afterwards; the install and boot tests make their own copies as well.
Every VM is hermetic (QEMU `restrict=on`: nothing reaches the network). --jobs is how many VM tests run side by side (default 2; one VM
uses 2 to 3 GB of memory). OUTDIR gets one log and one folder of pictures per test, and summary.txt. Exit status 1 when a test failed.

The whole suite takes a few hours. A test that was started and does not finish within its time limit is stopped (and counted as failed)."""
import os, re, shutil, signal, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
LFS = os.path.dirname(HERE)
PY = [sys.executable, '-u', '-I']

# name, needs a private copy of the image, minutes allowed, arguments after the script ({img}, {out}, {update}, the update file next to the
# image that mkimage.sh makes together with it, and {iso}, the ISO next to it that mkiso.sh makes, are replaced)
HOST = [
    ('i18ncheck', ['i18ncheck.py']),
    ('audioeventtest', ['audioeventtest.py']),
    ('batterytest', ['batterytest.py']),
    ('brightnesstest', ['brightnesstest.py']),
    ('hwinfotest', ['hwinfotest.py']),
    ('flashtest', ['flashtest.py']),
    ('timesynctest', ['timesynctest.py']),
    ('installunittest', ['installunittest.py']),
    ('boxtest', ['boxtest.py', '--host']),
    ('pkgtest', ['pkgtest.py']),
    ('pmbrcheck', ['pmbrcheck.py', '--selftest']),
    ('fbdepthtest', ['fbdepthtest.py', '{out}']),
    ('uianimtest', ['uianimtest.py']),
    ('logictest', ['logictest.py']),                                # the shell's small calculations (night light, music, screenshots, app lock) and the lock inside Hyprland
    ('appnettest-host', ['appnettest.py', '--host']),               # Tor, the VPN or nothing, app by app: real rules, real groups, a made-up world; the net watcher
    ('shotpreview', ['shellpreview.py', '{out}', '--scenario', 'shot']),       # the screenshot editor: the finished picture, pixel by pixel
    ('placestest', ['placestest.py']),                              # where the screens stand while some come and go
    ('uipreview', ['uipreview.py', '{out}']),
    ('installpreview', ['installpreview.py', '{out}']),
    ('shellpreview-compile', ['shellpreview.py', '{out}', '--scenario', 'compile']),
    ('appstest-host', ['appstest.py', '--host']),                   # the helper of the Apps window against a fake flatpak
    ('filestest', ['filestest.py']),                                # the helper of the Files window and the vault, on a throw-away home folder
    ('updatetest-host', ['updatetest.py', '--host']),               # privos-update: every kind of change, and the power cut after every step
    ('updatenettest-host', ['updatenettest.py', '--host']),         # updates: signatures, descriptions, a download over a bad connection
    ('vpntest-host', ['vpntest.py', '--host']),                     # the VPN in front of Tor: the firewall rules in every state, the root helper, WireGuard files, a stand-in for Mullvad
    ('opentest-host', ['opentest.py', '--host']),                   # "Open": the list of kinds of files; the program behind the Tor display, with a fake Tor
    ('filesflow', ['shellpreview.py', '{out}', '--scenario', 'files-flow']),   # the Files window's own logic, driven offscreen against that helper
    ('vaultflow', ['shellpreview.py', '{out}', '--scenario', 'vault-flow']),   # ... the pages with passwords, codes and notes, and the cards that type and read QR codes
    ('chooseflow', ['shellpreview.py', '{out}', '--scenario', 'choose-flow']), # ... the window in which an app gets a file
    ('shareflow', ['shellpreview.py', '{out}', '--scenario', 'share-flow']),   # ... photos from the phone, files over Tor, the right-click menu
    ('keeptest-host', ['keeptest.py', '--host']),                   # what the vault keeps besides files: logins, codes, notes; QR codes, the card's rules
    ('portaltest-host', ['portaltest.py', '--host']),               # files and links for apps from Flathub: our side of the portals against a made-up bus
    ('sharetest-host', ['sharetest.py', '--host']),                 # phone photos and files over Tor: the encryption, the .zip, the firewall, a small Tor network (needs tor and Chromium)
    ('gfxdrawtest-host', ['gfxdrawtest.py', '--host']),             # who draws the desktop, the card or the processor: cards that crash, hang or draw rubbish; the starter
    ('spooftest-host', ['spooftest.py', '--host']),                 # Hardware Spoof: the tables of parts, the root side against made-up computers
    ('spoofflow', ['shellpreview.py', '{out}', '--scenario', 'spoof-flow']),               # ... its page in the settings, from the first look to switching it off
    ('spoofflow-failed', ['shellpreview.py', '{out}', '--scenario', 'spoof-flow-failed']), # ... after a start that did not get through
    ('keysticktest-host', ['keysticktest.py', '--host']),           # the key stick: the record on the stick, the program that opens the disk at the start, the settings' root side
    ('keystickflow', ['shellpreview.py', '{out}', '--scenario', 'keystick-flow']),         # ... its card in the settings
    ('zenuptest-host', ['zenuptest.py', '--host']),                                       # new versions of the browser: GitHub, the download, the exchange
    ('newappsflow', ['shellpreview.py', '{out}', '--scenario', 'newapps-flow']),           # new browsers and apps by themselves: the card in the settings
    ('keystickflow-old', ['shellpreview.py', '{out}', '--scenario', 'keystick-flow-old']), # ... on a disk that only a passphrase opens
    ('keystickflow-chip', ['shellpreview.py', '{out}', '--scenario', 'keystick-flow-chip']), # ... with the chip of the computer
    ('chiptest-host', ['chiptest.py']),                             # the chip of the computer: the program that talks to it, against a chip made of software (needs swtpm)
    ('secureboottest-host', ['secureboottest.py']),                 # Secure Boot: keys, signatures, power cuts, against a made-up UEFI
    ('securebootflow', ['shellpreview.py', '{out}', '--scenario', 'secureboot-flow']),       # ... its card in the settings
    ('gen-licenses', ['gen-licenses.py', '--check']),
    ('sitecheck', ['sitecheck.py']),
    ('release-check', ['release.py', 'check']),
    ('neutraltest', ['neutraltest.py']),                            # stage2/neutral.py: the build PC's name and kernel release leave the tree
    ('imagescantest', ['imagescantest.py']),                        # release.py image: plants invented words in small images and must find them
]
VM = [                 # the long ones first: with two lanes they fill the time best
    ('imagescan', False, 20, ['release.py', 'image', '{img}']),    # no VM: the image (raw bytes and what is compressed) must hold no private word and no build-PC kernel release
    ('installtest', False, 150, ['installtest.py', '{img}', '{out}']),
    ('boottest', False, 90, ['boottest.py', '{img}', '{out}', 'pmbr', 'bios-virtio', 'bios-ahci', 'bios-nvme', 'bios-usb', 'bios-scsi',
                              'uefi-virtio', 'uefi-ahci', 'uefi-nvme', 'uefi-usb', 'uefi-scsi', 'direct', 'safe-bios', 'safe-uefi', 'grow']),
    ('isotest', False, 60, ['isotest.py', '{iso}', '{out}']),              # the ISO: every way to start from it, and what it says when something is wrong
    ('starttest-iso', True, 20, ['starttest.py', '{iso}', '{out}']),       # ... the start screens, and that nothing is kept
    ('installtest-iso', False, 40, ['installtest.py', '{iso}', '{out}', 'bios-wipe', 'uefi-crypt']),    # ... what the installer puts on the disk is the PrivOS of the image
    ('installuitest-iso', False, 30, ['installuitest.py', '{iso}', '{out}', 'wipe-de', 'pulled-uefi']),
    ('suspendtest', True, 40, ['suspendtest.py', '{img}', '{out}', '--uefi']),
    ('audiotest', True, 40, ['audiotest.py', '{img}', '{out}']),
    ('gpudrvtest', False, 60, ['gpudrvtest.py', '{img}', '{out}']),
    ('installuitest', False, 60, ['installuitest.py', '{img}', '{out}', 'wipe-de', 'wipe-en-uefi', 'manual-uefi', 'stick-de', 'pulled-uefi']),
    ('settingstest', True, 50, ['settingstest.py', '{img}', '{out}']),     # takes 20 to 30 minutes
    ('shelltest', True, 30, ['shelltest.py', '{img}', '{out}']),
    ('screenstest', True, 25, ['screenstest.py', '{img}', '{out}']),      # several monitors that come and go; needs the built kernel tree (screensmod.py)
    ('clocktest', True, 25, ['clocktest.py', '{img}', '{out}', '--ui']),
    ('timesyncvmtest', True, 30, ['timesyncvmtest.py', '{img}', '{out}', '--ui']),
    ('wifitest', True, 20, ['wifitest.py', '{img}', '{out}', '--ui']),
    ('gwtest', True, 20, ['gwtest.py', '{img}', '{out}']),
    ('updatetest', True, 45, ['updatetest.py', '{img}', '{out}']),   # the image over itself as an older version: there, back, a broken one, power cuts
    ('updatenettest', False, 40, ['updatenettest.py', '{img}', '{update}', '{out}', '--vm']),   # an older copy of the image asks, downloads the update file and becomes the image
    ('vpntest', True, 50, ['vpntest.py', '{img}', '{out}', '--vm']),      # the VPN in front of Tor: what leaves the network card in every state
    ('opentest', True, 25, ['opentest.py', '{img}', '{out}']),     # files open in the right program and leave no trace; the Tor display tells the truth
    ('appnettest', True, 30, ['appnettest.py', '{img}', '{out}']),       # Tor, the VPN or nothing, app by app, on the real system; the net watcher
    ('keeptest', True, 40, ['keeptest.py', '{img}', '{out}']),           # passwords typed into a real window, a QR code read from the screen
    ('portaltest', True, 40, ['portaltest.py', '{img}', '{out}']),       # an app in a sandbox gets a file and opens a link
    ('casttest', True, 30, ['casttest.py', '{img}', '{out}']),           # an app shows the screen to others: what it sees, what stays black, the sound, how it ends
    ('casttest-card', True, 20, ['casttest.py', '{img}', '{out}', '--card']),   # ... on a graphics card that draws: the pictures come out of its memory
    ('sharetest', True, 40, ['sharetest.py', '{img}', '{out}']),         # photos from the phone, files over Tor: the windows, the hole in the firewall, the box
    ('extrastest', True, 40, ['extrastest.py', '{img}', '{out}']),       # the app lock, screenshots, music, the night light: with real keys and a real mouse
    ('boxtest-vm', True, 25, ['boxtest.py', '{img}', '{out}']),
    ('browsertest', True, 60, ['browsertest.py', '{img}', '{out}']),      # Zen: three boots (Desktop, Gateway, Private), a few minutes each
    ('pkgvmtest', True, 30, ['pkgtest.py', '{img}', '{out}']),     # about 12 minutes: includes a real minute of waiting (the brake) and three resets
    ('flatpaktest', True, 60, ['flatpaktest.py', '{img}', '{out}']),     # a Flatpak repository built in the VM; the Tor tests in both roles; the Apps helper (phase apps)
    ('starttest', True, 20, ['starttest.py', '{img}', '{out}']),
    ('memtest', True, 25, ['memtest.py', '{img}', '{out}']),             # a program eats all the memory: the computer goes on, only the program is gone
    ('hardentest', True, 15, ['hardentest.py', '{img}', '{out}']),       # foreign kernel modules, ways to more rights, services that are killed
    ('audiotest-duplex', True, 20, ['audiotest.py', '{img}', '{out}', '--card', 'duplex', '--steps', 'devices,server,mic,shutdown']),
    ('sshtest', True, 15, ['sshtest.py', '{img}', '{out}']),
    ('freshcheck', True, 15, ['freshcheck.py', '{img}', '{out}']),
    ('ttytest', True, 15, ['ttytest.py', '{img}', '{out}']),
    ('gfxtest', True, 15, ['gfxtest.py', '{img}', '{out}']),
    ('gfxdrawtest', True, 30, ['gfxdrawtest.py', '{img}', '{out}']),     # the same in the VM, with a card as in a real computer; needs the built kernel tree (screensmod.py)
    ('spooftest', True, 30, ['spooftest.py', '{img}', '{out}']),         # Hardware Spoof in a VM with invented hardware: what every way of asking answers
    ('zenuptest', True, 25, ['zenuptest.py', '{img}', '{out}']),         # a newer browser without a new image: found, loaded, tried, exchanged, and back; GitHub is a stand-in
    ('keysticktest', False, 20, ['keysticktest.py', '{img}', '{out}']),  # a USB stick as the key of the disk: installed, started with and without it, spare and lost sticks
    ('secureboottest', False, 70, ['secureboottest.py', '{img}', '{out}']),   # Secure Boot in a UEFI that enforces it: turned on, everything that must not start, an update, off again
    ('chiptest', False, 60, ['chiptest.py', '{img}', '{out}']),          # the chip as a key of the disk: another computer, another chip, too many tries, Secure Boot, an update (needs swtpm)
]

lock = threading.Lock()
results = {}           # name -> (status, seconds, note)


def say(text):
    with lock:
        print(text, flush=True)


def update_file(image):
    return os.path.splitext(image or '')[0] + '.update'


def iso_file(image):
    return os.path.splitext(image or '')[0] + '.iso'


def last_summary(log):
    """the last line of a log that sounds like a verdict (for the table)"""
    try:
        lines = open(log, errors='replace').read().replace('\x1b', '').split('\n')
    except OSError:
        return ''
    for words in (('problem', 'findings', 'compiled', 'tests passed', 'scenarios failed', 'combos', 'texts in the shell', 'preview ok', 'check ok'),
                  ('failed', ' ok')):                                   # the sure verdict words first, then the vague ones
        for line in reversed(lines):
            low = line.lower()
            if any(w in low for w in words) and not low.startswith(('check', 'unused', '  -')):
                return line.strip()[:110]
    return ''


def wait_for_memory(need=3000, minutes=60):
    """somebody may be working on this computer, perhaps with a virtual machine of their own: a test in a VM starts when there is room for it"""
    for i in range(minutes * 3):
        with open('/proc/meminfo') as f:
            free = int(re.search(r'MemAvailable:\s+(\d+)', f.read()).group(1)) // 1024
        if free >= need:
            return
        if i == 0:
            say('waiting for memory: %d MB are free, a test needs %d' % (free, need))
        time.sleep(20)


def run_one(name, argv, outdir, minutes, image=None, copy=False):
    """one test as a process of its own; returns when it is over (or stopped). copy: it works on a private copy of the image."""
    out = os.path.join(outdir, name)
    log = os.path.join(outdir, name + '.log')
    os.makedirs(out, exist_ok=True)
    img = source = iso_file(image) if '{iso}' in argv else image
    if image:
        wait_for_memory()
    if copy:
        img = os.path.join(os.path.dirname(image), '.testall-%s-%d%s' % (name, os.getpid(), os.path.splitext(source)[1]))
        subprocess.run(['cp', '--reflink=auto', source, img], check=True)
    started = time.time()
    status = 'ok'
    say('START  %-22s (up to %d min)' % (name, minutes))
    try:
        args = [a.replace('{img}', img or '').replace('{iso}', img or '').replace('{out}', out).replace('{update}', update_file(image)) for a in argv]
        with open(log, 'wb') as f:
            p = subprocess.Popen(PY + [os.path.join(HERE, args[0])] + args[1:], cwd=LFS, stdout=f, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
            try:
                rc = p.wait(timeout=minutes * 60)
            except subprocess.TimeoutExpired:
                for sig in (signal.SIGTERM, signal.SIGKILL):          # the test and the QEMU it started: one process group
                    try:
                        os.killpg(p.pid, sig)
                    except ProcessLookupError:
                        break
                    try:
                        p.wait(timeout=20)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                rc = None
        if rc is None:
            status = 'TIMEOUT'
        elif rc != 0:
            status = 'FAILED'
    finally:
        if copy:
            try:
                os.remove(img)
            except OSError:
                pass
    secs = time.time() - started
    note = last_summary(log)
    results[name] = (status, secs, note)
    say('%-7s %-22s %5.1f min  %s' % ('DONE' if status == 'ok' else status, name, secs / 60.0, note))


def main():
    a = sys.argv[1:]
    flags = {'--host-only', '--vm-only', '--list'}
    opts = {}
    pos = []
    i = 0
    while i < len(a):
        if a[i] in flags:
            opts[a[i]] = True
        elif a[i] in ('--jobs', '--only', '--skip'):
            opts[a[i]] = a[i + 1] if i + 1 < len(a) else ''
            i += 1
        else:
            pos.append(a[i])
        i += 1
    only = set(filter(None, opts.get('--only', '').split(',')))
    skip = set(filter(None, opts.get('--skip', '').split(',')))
    host = [t for t in HOST if not opts.get('--vm-only') and (not only or t[0] in only) and t[0] not in skip]
    vms = [t for t in VM if not opts.get('--host-only') and (not only or t[0] in only) and t[0] not in skip]
    if opts.get('--list'):
        for t in host:
            print('host  ', t[0])
        for t in vms:
            print('vm    ', t[0], '(own copy)' if t[1] else '')
        return 0
    for word, name, how in (('{update}', update_file, 'UPDATE=... for mkimage.sh makes it'), ('{iso}', iso_file, 'mkiso.sh makes it')):
        for t in [t for t in vms if pos and word in t[3] and not os.path.exists(name(pos[0]))]:
            say('SKIPPED %-22s there is no %s (%s)' % (t[0], os.path.basename(name(pos[0])), how))
            vms.remove(t)
    if len(pos) < (2 if vms else 1):
        print(__doc__)
        return 2
    image = os.path.abspath(pos[0]) if vms else None
    outdir = os.path.abspath(pos[1] if vms else pos[-1])      # a run of host tests only needs the folder for the results
    if vms and not os.path.isfile(image):
        print('no such image: %s' % image)
        return 2
    os.makedirs(outdir, exist_ok=True)
    jobs = max(1, int(opts.get('--jobs', 2)))
    others = subprocess.run("ps -eo args | awk '/qemu-system/ && /file=/ && !/awk/' | wc -l", shell=True, capture_output=True, text=True).stdout.strip()
    if vms and others not in ('', '0'):
        say('note: %s other QEMU process(es) are running (not touched); memory: %d jobs of 2-3 GB each' % (others, jobs))
    started = time.time()
    for name, argv in host:
        run_one(name, argv, outdir, 10)
    queue = list(vms)

    def lane():
        while True:
            with lock:
                if not queue:
                    return
                name, copy, minutes, argv = queue.pop(0)
            try:
                run_one(name, argv, outdir, minutes, image, copy)
            except Exception as e:                           # never let one broken test stop the lane
                results[name] = ('ERROR', 0.0, str(e)[:100])
                say('ERROR  %-22s %s' % (name, e))

    threads = [threading.Thread(target=lane) for _ in range(min(jobs, len(vms)))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    bad = [n for n, r in results.items() if r[0] != 'ok']
    lines = ['%-8s %-24s %6.1f min  %s' % (r[0], n, r[1] / 60.0, r[2]) for n, r in results.items()]
    lines.append('')
    lines.append('%d of %d tests passed, %.0f minutes in all' % (len(results) - len(bad), len(results), (time.time() - started) / 60.0))
    text = '\n'.join(lines)
    with open(os.path.join(outdir, 'summary.txt'), 'w') as f:
        f.write(text + '\n')
    print('\n' + text)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
