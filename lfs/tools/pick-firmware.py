#!/usr/bin/env python3
"""pick-firmware.py - copy exactly the firmware that the kernel modules of the image ask for.

    python3 -I tools/pick-firmware.py ROOTFS [--from /usr/lib/firmware] [--licenses /usr/share/licenses] [--dry-run]
    python3 -I tools/pick-firmware.py ROOTFS --tarball linux-firmware-YYYYMMDD.tar.xz [--intel-microcode microcode-YYYYMMDD.tar.gz]
                                          [--regdb wireless-regdb-YYYY.MM.DD.tar.xz] [--sof sof-bin-YYYY.MM.N.tar.gz]

Every kernel module lists the firmware files it may request (MODULE_FIRMWARE, shown by `modinfo -F firmware`). This tool
reads that list for all modules under ROOTFS/usr/lib/modules, finds the files in a firmware directory (default: the one of
this computer, the linux-firmware package) and copies them to ROOTFS/usr/lib/firmware with their symlinks. The kernel
reads .zst files itself (FW_LOADER_COMPRESS_ZSTD). The licence files that belong to the firmware are copied to
ROOTFS/usr/share/licenses/linux-firmware/ - redistributing firmware is only allowed together with them.
The CPU microcode (amd-ucode, intel-ucode) and the regulatory database for Wi-Fi are no module firmware: they are copied too
when present. Nothing is downloaded. Prints what was found and what is missing (firmware that is not part of linux-firmware).

With --tarball the source is the official linux-firmware release (and with --intel-microcode the release of Intel's microcode), not
the packages of the computer that builds the image: the result does not depend on that computer. The archives are checked against the
hashes in stage3/F-sources.sha256 when they are listed there, unpacked into a new folder (--scratch, default tmp-firmware next to
ROOTFS; it must not exist and is removed afterwards), and the firmware folder of the image and the licence folder are emptied first,
so nothing of an older source stays behind. The licence files (LICENCE.*, WHENCE) of the release are copied to the image.

Two more sources are no part of linux-firmware. --regdb: the wireless regulatory database of kernel.org (regulatory.db and its signature
regulatory.db.p7s: without it the kernel knows only the strict world rules for Wi-Fi channels; its licence goes to
usr/share/licenses/wireless-regdb). --sof: Sound Open Firmware (sof-bin): the firmware and the topologies of the sound chips of recent
Intel laptops. The drivers of these chips announce no firmware names, so the folders intel/sof, intel/sof-ipc4,
intel/sof-ipc4-lib, intel/sof-ipc4-tplg, intel/sof-tplg and intel/sof-ace-tplg of the release are copied whole, like the release's
own install.sh does; the licences go to usr/share/licenses/sof-bin. The same goes for amd/sof and amd/sof-tplg, which linux-firmware
itself holds (licence: LICENSE.amdsof): at the time of writing only the newest AMD generation (ACP 7.F, about 1 MiB), for which kernel
7.1.8 has no driver code yet. The images of the older AMD chips (sof-rn.ri, sof-rmb.ri, sof-vangogh.ri, sof-acp_6_3.ri, sof-acp_7_0.ri)
are in no release that this tool reads."""
import argparse
import fnmatch
import glob
import hashlib
import re
import os
import shutil
import subprocess
import sys
import tarfile

HERE = os.path.dirname(os.path.abspath(__file__))
PINS = os.path.join(HERE, '..', 'stage3', 'F-sources.sha256')


def check_pin(path):
    """the archive must have the hash that was recorded when it was downloaded (when it is listed at all)"""
    name = os.path.basename(path)
    want = None
    if os.path.exists(PINS):
        for line in open(PINS):
            parts = line.split()
            if len(parts) == 2 and parts[1] == name:
                want = parts[0]
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    if want is None:
        print('warning: %s is not in %s, its hash is %s' % (name, os.path.basename(PINS), h.hexdigest()))
    elif h.hexdigest() != want:
        sys.exit('%s: the hash does not match the one that was recorded (%s)' % (name, want))
    else:
        print('%s: hash matches the recorded one' % name)


def unpack(path, dest, only=None):
    """unpack an archive (a release tarball: untrusted data, `data` filter: no absolute names, no links out of the folder) into the
    new folder `dest`; with `only`: just the members whose name contains one of these strings. -> the folder with the files"""
    check_pin(path)
    os.makedirs(dest)
    with tarfile.open(path) as t:
        members = [m for m in t if only is None or any(o in m.name for o in only)]
        t.extractall(dest, members=members, filter='data')
    tops = os.listdir(dest)
    return os.path.join(dest, tops[0]) if len(tops) == 1 and os.path.isdir(os.path.join(dest, tops[0])) else dest


def firmware_requests(rootfs):
    mods = []
    for dp, _dn, fn in os.walk(os.path.join(rootfs, 'usr/lib/modules')):
        mods += [os.path.join(dp, f) for f in fn if '.ko' in f]
    names = set()
    for i in range(0, len(mods), 150):
        out = subprocess.run(['modinfo', '-F', 'firmware', *mods[i:i + 150]], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True).stdout
        names.update(l.strip() for l in out.splitlines() if l.strip())
    return mods, sorted(names)


def whence(path):
    """what a release says about itself -> (its files, {name of a link: what it points to, as it is written there})"""
    files, links = set(), {}
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            m = re.match(r'(File|RawFile|Link):\s*(.+?)\s*$', line)
            if not m:
                continue
            text = m.group(2).replace('"', '')
            if m.group(1) != 'Link':
                files.add(text)
            elif ' -> ' in text:
                name, target = (re.sub(r'\\(.)', r'\1', x.strip()) for x in text.split(' -> ', 1))
                links[name] = target
    return files, links


def offers(name, files, links):
    """has the release this file, by itself or through a link (of the file, or of a folder above it)?"""
    if name in files or name in links:
        return True
    parts = name.split('/')
    for i in range(len(parts) - 1, 0, -1):
        above = '/'.join(parts[:i])
        if above in links:
            return offers(os.path.normpath(os.path.join(os.path.dirname(above), links[above], *parts[i:])), files, links)
    return False


def make_links(top):
    """The archive of a release holds no links: they are only listed in WHENCE, and its own copy-firmware.sh makes them. Without them whole
    generations of graphics cards have no firmware (nvidia/gb206 -> gb202, nvidia/gb202/gsp/gsp-570.144.bin -> ../../ga102/...)
    -> how many were made"""
    n = 0
    for name, target in whence(os.path.join(top, 'WHENCE'))[1].items():
        to = os.path.normpath(os.path.join(os.path.dirname(name), target))
        if os.path.isabs(name) or os.path.isabs(target) or '..' in name.split('/') or to.startswith('..'):
            sys.exit('WHENCE has a link that leaves the folder: %s -> %s' % (name, target))
        full = os.path.join(top, name)
        if os.path.lexists(full):
            continue
        os.makedirs(os.path.dirname(full), exist_ok=True)
        os.symlink(target, full)
        n += 1
    return n


def find_moved(src, missing):
    """The release moves firmware into vendor folders (intel/iwlwifi/...) while an older kernel still asks for the old place, and some
    drivers announce a name with an unresolved macro in it (iwlwifi-bz-a0-fm-b0-cIWL_BZ_UCODE_CORE_MAX.ucode: any API number).
    For a name that is not where it was asked for: a file with the same name in exactly one other place of the release is the one
    (a symlink is put at the place that was asked for, in the unpacked release, so that the normal copying takes the link and the
    file); a name with such a macro in it stands for the files of that family in intel/iwlwifi.
    -> {name asked for: [the places that now have a file for it]}"""
    index = {}
    for dp, _dn, fn in os.walk(src):
        for f in fn:
            if not os.path.islink(os.path.join(dp, f)):
                index.setdefault(f, []).append(os.path.relpath(os.path.join(dp, f), src))
    found = {}
    for asked in missing:
        base, folder = os.path.basename(asked), os.path.dirname(asked)
        if re.search(r'IWL_[A-Z0-9_]+', base):
            pat = re.sub(r'IWL_[A-Z0-9_]+', '*', base)
            cands = [r for f, rels in index.items() if fnmatch.fnmatchcase(f, pat) for r in rels if os.path.dirname(r) == 'intel/iwlwifi']
        elif not any(ch in base for ch in '*?[') and len(index.get(base, [])) == 1 and os.path.dirname(index[base][0]) != folder:
            cands = index[base]
        else:
            cands = []
        for rel in cands:
            link = os.path.join(src, folder, os.path.basename(rel))
            if not os.path.lexists(link):
                os.makedirs(os.path.dirname(link), exist_ok=True)
                os.symlink(os.path.relpath(os.path.join(src, rel), os.path.dirname(link)), link)
            found.setdefault(asked, []).append(os.path.join(folder, os.path.basename(rel)))
    return found


class Copier:
    def __init__(self, src, dst, dry):
        self.src, self.dst, self.dry = os.path.realpath(src), dst, dry
        self.files = {}            # real file -> size
        self.done = set()

    def add(self, rel):
        """rel: path below src (a file or a symlink to one). Returns True if something was found."""
        full = os.path.join(self.src, rel)
        if not os.path.exists(full):                       # not there, or a link to something that is not there
            return False
        if rel in self.done:
            return True
        self.done.add(rel)
        # directory components that are symlinks (nvidia/ad103 -> ad102): recreate them, copy below the real directory
        parts = rel.split('/')
        for i in range(1, len(parts)):
            pre = '/'.join(parts[:i])
            if os.path.islink(os.path.join(self.src, pre)):
                self._link(pre)
                real_parent = os.path.relpath(os.path.realpath(os.path.join(self.src, pre)), self.src)
                return self.add(os.path.join(real_parent, *parts[i:]))
        if os.path.islink(full):
            self._link(rel)
            tgt = os.path.normpath(os.path.join(os.path.dirname(rel), os.readlink(full)))
            if tgt.startswith('..'):
                return False
            self.add(tgt)
        elif os.path.isfile(full):
            self.files[rel] = os.path.getsize(full)
            if not self.dry:
                os.makedirs(os.path.dirname(os.path.join(self.dst, rel)), exist_ok=True)
                shutil.copyfile(full, os.path.join(self.dst, rel))
        return True

    def _link(self, rel):
        full = os.path.join(self.src, rel)
        tgt = os.readlink(full)
        if os.path.isabs(tgt):
            tgt = os.path.relpath(tgt, os.path.dirname(full))
        if not self.dry:
            d = os.path.join(self.dst, rel)
            os.makedirs(os.path.dirname(d), exist_ok=True)
            if os.path.lexists(d): os.remove(d)
            os.symlink(tgt, d)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('rootfs')
    ap.add_argument('--from', dest='src', default='/usr/lib/firmware')
    ap.add_argument('--licenses', default='/usr/share/licenses')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--tarball', help='linux-firmware release (.tar.xz): the source instead of --from')
    ap.add_argument('--intel-microcode', help='Intel microcode release (.tar.gz): its intel-ucode folder is added')
    ap.add_argument('--regdb', help='wireless-regdb release (.tar.xz): regulatory.db and regulatory.db.p7s are added (needs --tarball)')
    ap.add_argument('--sof', help='Sound Open Firmware release (sof-bin .tar.gz): intel/sof* are added (needs --tarball)')
    ap.add_argument('--scratch', help='new folder for the unpacked archives (default: tmp-firmware next to ROOTFS); removed afterwards')
    a = ap.parse_args()
    scratch = None
    fwtop = None
    whole_dirs = []                # folders that are copied whole: no module asks for their files by name (Sound Open Firmware)
    extra_licences = {}            # name of the licence folder -> the files that go there
    if (a.regdb or a.sof) and not a.tarball:
        sys.exit('--regdb and --sof are added to the unpacked linux-firmware release: give --tarball too')
    if a.tarball:
        scratch = a.scratch or os.path.join(os.path.dirname(os.path.abspath(a.rootfs.rstrip('/'))), 'tmp-firmware')
        if os.path.exists(scratch):
            sys.exit('%s exists: remove it first (it must be a new folder)' % scratch)
        fwtop = unpack(a.tarball, os.path.join(scratch, 'fw'))
        a.src = fwtop
        print('links of the release: %d' % make_links(fwtop))
        if a.intel_microcode:
            itop = unpack(a.intel_microcode, os.path.join(scratch, 'intel'), only=['/intel-ucode/', '/license', '/LICENSE'])
            shutil.copytree(os.path.join(itop, 'intel-ucode'), os.path.join(fwtop, 'intel-ucode'))
            for lic in ('license', 'LICENSE'):
                if os.path.exists(os.path.join(itop, lic)):
                    shutil.copyfile(os.path.join(itop, lic), os.path.join(fwtop, 'LICENSE.intel-ucode'))
        if a.regdb:
            rtop = unpack(a.regdb, os.path.join(scratch, 'regdb'), only=['/regulatory.db', '/LICENSE'])
            for f in ('regulatory.db', 'regulatory.db.p7s'):
                if not os.path.isfile(os.path.join(rtop, f)):
                    sys.exit('%s has no %s' % (os.path.basename(a.regdb), f))
                if os.path.lexists(os.path.join(fwtop, f)):
                    sys.exit('linux-firmware has a %s of its own: nothing to add, drop --regdb' % f)
                shutil.copyfile(os.path.join(rtop, f), os.path.join(fwtop, f))
            extra_licences['wireless-regdb'] = [os.path.join(rtop, 'LICENSE')]
        if a.sof:
            stop = unpack(a.sof, os.path.join(scratch, 'sof'))
            for d in ('sof', 'sof-ipc4', 'sof-ipc4-lib', 'sof-ipc4-tplg', 'sof-tplg', 'sof-ace-tplg'):
                from_, to = os.path.join(stop, d), os.path.join(fwtop, 'intel', d)
                if not os.path.lexists(from_):
                    continue
                if os.path.lexists(to):
                    sys.exit('linux-firmware has an intel/%s of its own: nothing to add, drop --sof' % d)
                os.makedirs(os.path.dirname(to), exist_ok=True)
                if os.path.islink(from_):
                    os.symlink(os.readlink(from_), to)
                else:
                    shutil.copytree(from_, to, symlinks=True)
                whole_dirs.append('intel/' + d)
            if 'intel/sof' not in whole_dirs or 'intel/sof-tplg' not in whole_dirs:
                sys.exit('%s: no intel/sof or sof-tplg folder in it' % os.path.basename(a.sof))
            extra_licences['sof-bin'] = [os.path.join(stop, f) for f in ('LICENCE.Intel', 'LICENCE.NXP', 'Notice.NXP', 'README.Intel') if os.path.isfile(os.path.join(stop, f))]
        if not a.dry_run:
            for sub_ in ('usr/lib/firmware', 'usr/share/licenses/linux-firmware', 'usr/share/licenses/wireless-regdb', 'usr/share/licenses/sof-bin'):
                shutil.rmtree(os.path.join(a.rootfs, sub_), ignore_errors=True)
    mods, wanted = firmware_requests(a.rootfs)
    dst = os.path.join(a.rootfs, 'usr/lib/firmware')
    c = Copier(a.src, dst, a.dry_run)
    missing, found = [], 0
    for pat in wanted:
        if pat.startswith('/'): continue
        cands = []
        if any(ch in pat for ch in '*?['):
            for suf in ('', '.zst', '.xz'):
                cands += [os.path.relpath(p, os.path.realpath(a.src)) for p in glob.glob(os.path.join(os.path.realpath(a.src), pat + suf))]
        else:
            cands = [pat + suf for suf in ('', '.zst', '.xz') if os.path.lexists(os.path.join(a.src, pat + suf))]
        ok = False
        for rel in cands:
            ok = c.add(rel) or ok
        if ok: found += 1
        else: missing.append(pat)
    moved = 0
    if fwtop and missing:
        links = find_moved(os.path.realpath(a.src), missing)
        for pat, places in links.items():
            for rel in places:
                c.add(rel)
            missing.remove(pat)
            found += 1
            moved += 1
        for pat, places in list(links.items())[:30]:
            print('   found elsewhere: %s -> %s%s' % (pat, places[0], ' (+%d more)' % (len(places) - 1) if len(places) > 1 else ''))
    extras = []
    for extra in ('amd-ucode', 'intel-ucode', 'regulatory.db', 'regulatory.db.p7s', 'regulatory.db.zst', 'regulatory.db.p7s.zst'):
        if os.path.lexists(os.path.join(a.src, extra)):
            if os.path.isdir(os.path.join(a.src, extra)):
                for f in sorted(os.listdir(os.path.join(a.src, extra))):
                    if f.startswith('README'): continue
                    c.add(extra + '/' + f)
            else:
                c.add(extra)
            extras.append(extra)
    for d in ('amd/sof', 'amd/sof-tplg'):                       # AMD's Sound Open Firmware is part of linux-firmware itself
        if os.path.isdir(os.path.join(a.src, d)) and d not in whole_dirs:
            whole_dirs.append(d)
    whole_files = 0
    for d in whole_dirs:
        for dp, _dn, fn in os.walk(os.path.join(a.src, d)):
            for f in fn:
                rel = os.path.relpath(os.path.join(dp, f), a.src)
                whole_files += 1 if c.add(rel) else 0
    if whole_dirs:
        extras.append('Sound Open Firmware: %s (%d files)' % (', '.join(whole_dirs), whole_files))
    total = sum(c.files.values())
    print('modules: %d, firmware names asked for: %d, found: %d (%d of them in another folder of the release), missing: %d (not in linux-firmware, mostly)' %
          (len(mods), len(wanted), found, moved, len(missing)))
    lost = [n for n in missing if fwtop and offers(n, *whence(os.path.join(fwtop, 'WHENCE')))]
    if lost:
        sys.exit('the release has these files, but they were not copied (a fault of this tool): %s' % ' '.join(lost))
    print('copied: %d files, %.0f MiB (%s); also: %s' % (len(c.files), total / 2**20, 'dry run' if a.dry_run else dst, ', '.join(extras) or '-'))
    by_dir = {}
    for rel, sz in c.files.items():
        top = rel.split('/')[0] if '/' in rel else '(top level)'
        by_dir[top] = by_dir.get(top, 0) + sz
    for k, v in sorted(by_dir.items(), key=lambda kv: -kv[1])[:12]:
        print('   %-24s %7.1f MiB' % (k, v / 2**20))
    if not a.dry_run:
        lic = os.path.join(a.rootfs, 'usr/share/licenses/linux-firmware')
        os.makedirs(lic, exist_ok=True)
        n = 0
        if fwtop:                                                       # the licence files of the release itself
            for f in sorted(glob.glob(os.path.join(fwtop, 'LICEN[CS]E*')) + glob.glob(os.path.join(fwtop, 'LICENSES', '*')) +
                            glob.glob(os.path.join(fwtop, 'GPL-*')) + [os.path.join(fwtop, 'WHENCE')]):
                if os.path.isfile(f):
                    shutil.copyfile(f, os.path.join(lic, os.path.basename(f))); n += 1
        for d in ([] if fwtop else sorted(glob.glob(os.path.join(a.licenses, 'linux-firmware*')) + glob.glob(os.path.join(a.licenses, 'amd-ucode*')))):
            for f in sorted(os.listdir(d)):
                p = os.path.join(d, f)
                if os.path.isfile(p):
                    shutil.copyfile(p, os.path.join(lic, f)); n += 1
        whence = os.path.join(a.src, 'WHENCE')
        for cand in (whence, whence + '.zst'):
            if os.path.exists(cand):
                shutil.copyfile(cand, os.path.join(lic, os.path.basename(cand))); n += 1
                break
        print('licence files: %d -> %s' % (n, lic))
        for name, files in extra_licences.items():
            ld = os.path.join(a.rootfs, 'usr/share/licenses', name)
            os.makedirs(ld, exist_ok=True)
            for f in files:
                shutil.copyfile(f, os.path.join(ld, os.path.basename(f)))
            print('licence files: %d -> %s' % (len(files), ld))
    with open(os.path.join(os.path.dirname(os.path.abspath(a.rootfs.rstrip('/'))), 'firmware-missing.txt') if not a.dry_run else os.devnull, 'w') as f:
        f.write('\n'.join(missing) + '\n')
    if scratch:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == '__main__':
    main()
