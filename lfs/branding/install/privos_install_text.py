"""privos-install text - the installer in a plain terminal.

For computers where the graphical installer cannot start (no usable framebuffer, the "text mode" boot entry, a serial console).
It asks the same questions as the screens in install_ui.py, builds the same plan and hands it to the backend
(privos_install.py), which does the work. Passwords are read without echo and go to the backend through a pipe only."""
import getpass
import json
import os
import re
import subprocess
import sys

for _p in ('/usr/lib/privos/ui', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'ui')):
    if os.path.isdir(_p):
        sys.path.insert(0, _p)
import install_ui as I

BACKEND = os.environ.get('PRIVOS_INSTALL_BACKEND') or '/usr/sbin/privos-install'
I.BACKEND = BACKEND

T = {
    'en': {
        'title': 'PrivOS installer (text mode)',
        'lang': 'Language', 'kb': 'Keyboard layout', 'tz': 'Time zone', 'disk': 'Disk to install on', 'method': 'How to install',
        'pick': 'Number (or type to search, empty = [%s]): ', 'none': 'nothing matches', 'more': '... %d more: type to narrow down',
        'no_disk': 'No usable disk found. In a virtual machine add a second virtual disk first.',
        'fw': 'This computer started in %s mode.', 'live': 'this is the installation medium', 'small': 'too small (at least %d GiB)',
        'empty': 'empty', 'parts': '%d partitions: %s',
        'wipe': 'Erase the whole disk and install PrivOS', 'free': 'Install into the biggest free area (%s); the other systems stay',
        'manual': 'Partition by hand (cfdisk), then say which partition is for what', 'mbr': 'needs a GPT disk',
        'nofree': 'no free area of at least %d GiB',
        'host': 'Computer name', 'host_err': 'Letters, digits and hyphens only; it cannot start with a hyphen.',
        'pw': 'Password for %s: ', 'pw2': 'Repeat the password: ', 'pw_short': 'At least %d characters.', 'pw_diff': 'The two entries differ.',
        'cfdisk': 'cfdisk opens now. Make a root partition (Linux, 8 GiB or more)%s, write the table, quit.',
        'cfdisk_efi': ' and an EFI system partition (FAT32, about 512 MiB) if there is none', 'enter': 'Press Enter to continue ',
        'role_root': 'root (the system)', 'role_esp': 'EFI system partition', 'role_home': 'home (optional, empty = none)', 'role_swap': 'swap (optional, empty = none)',
        'format': 'Erase this partition and format it? [Y/n] ', 'summary': 'This is what will happen:', 'sure': 'Type YES (capital letters) to start: ',
        'abort': 'Nothing was changed.', 'working': 'Installing - do not switch the computer off.', 'failed': 'The installation failed: %s',
        'done': 'PrivOS is installed. Remove the installation medium and restart.', 'reboot': 'Restart now? [Y/n] ',
        'boot_first': 'The boot entry for PrivOS is first in the boot order of this computer.',
        'boot_pos': 'The firmware put the boot entry for PrivOS at position %d of %d in the boot order.',
        'boot_none': 'PrivOS is not in the boot order of this computer (the UEFI boot entry could not be set up, or the firmware did not keep it). If the firmware does not offer PrivOS in its boot menu, add an entry for \\EFI\\PrivOS\\grubx64.efi in the firmware settings.',
        'boot_how': 'If another system starts instead of PrivOS: press the boot menu key right after switching on (often F11, F12 or Esc) and choose PrivOS. Some firmware sorts the boot entries again by itself.',
        'step_partition': 'Partitioning', 'step_format': 'Creating file systems', 'step_mount': 'Preparing', 'step_copy': 'Copying the system',
        'step_configure': 'Setting up', 'step_bootloader': 'Installing the boot loader', 'step_finish': 'Finishing',
        'sum_where': 'Computer name %s, language %s, keyboard %s, time zone %s', 'again': 'Try again? [Y/n] ',
        'step_stick': 'Preparing the key stick', 'crypt': 'Disk encryption', 'none_plugged': 'No stick is plugged in. Plug it in and press Enter ',
        'code_show': 'Emergency code: if the stick gets lost or breaks, only this code opens your data. Write it down now, do not keep it with the computer:',
        'code_check': 'Type the code from your note to check it: ', 'code_wrong': 'That is not the code. Look at your note again.',
        'erase_stick': 'Erase the stick? Without that its files stay. [y/N] ', 'erase_must': 'The stick has to be erased first. Go on? [y/N] ',
    },
    'de': {
        'title': 'PrivOS-Installer (Textmodus)',
        'lang': 'Sprache', 'kb': 'Tastaturlayout', 'tz': 'Zeitzone', 'disk': 'Festplatte für die Installation', 'method': 'Wie installieren?',
        'pick': 'Nummer (oder tippen zum Suchen, leer = [%s]): ', 'none': 'nichts passt', 'more': '... %d weitere: tippe, um einzugrenzen',
        'no_disk': 'Keine nutzbare Festplatte gefunden. In einer virtuellen Maschine zuerst eine zweite virtuelle Platte hinzufügen.',
        'fw': 'Dieser Computer ist im %s-Modus gestartet.', 'live': 'das ist das Installationsmedium', 'small': 'zu klein (mindestens %d GiB)',
        'empty': 'leer', 'parts': '%d Partitionen: %s',
        'wipe': 'Die ganze Platte löschen und PrivOS installieren', 'free': 'In den größten freien Bereich installieren (%s); die anderen Systeme bleiben',
        'manual': 'Von Hand partitionieren (cfdisk), dann sagen, was wofür ist', 'mbr': 'braucht eine GPT-Platte',
        'nofree': 'kein freier Bereich von mindestens %d GiB',
        'host': 'Computername', 'host_err': 'Nur Buchstaben, Ziffern und Bindestriche; kein Bindestrich am Anfang.',
        'pw': 'Passwort für %s: ', 'pw2': 'Passwort wiederholen: ', 'pw_short': 'Mindestens %d Zeichen.', 'pw_diff': 'Die beiden Eingaben sind verschieden.',
        'cfdisk': 'cfdisk öffnet sich jetzt. Lege eine Root-Partition an (Linux, 8 GiB oder mehr)%s, schreibe die Tabelle, beende cfdisk.',
        'cfdisk_efi': ' und eine EFI-Systempartition (FAT32, etwa 512 MiB), falls es keine gibt', 'enter': 'Weiter mit Enter ',
        'role_root': 'Root (das System)', 'role_esp': 'EFI-Systempartition', 'role_home': 'Home (optional, leer = keine)', 'role_swap': 'Swap (optional, leer = keine)',
        'format': 'Diese Partition löschen und formatieren? [J/n] ', 'summary': 'Das wird passieren:', 'sure': 'Tippe JA (Großbuchstaben) zum Starten: ',
        'abort': 'Es wurde nichts verändert.', 'working': 'Installation läuft - den Computer nicht ausschalten.', 'failed': 'Die Installation ist fehlgeschlagen: %s',
        'done': 'PrivOS ist installiert. Entferne das Installationsmedium und starte neu.', 'reboot': 'Jetzt neu starten? [J/n] ',
        'boot_first': 'Der Starteintrag für PrivOS steht in der Startreihenfolge dieses Computers an erster Stelle.',
        'boot_pos': 'Die Firmware hat den Starteintrag für PrivOS an Stelle %d von %d der Startreihenfolge gesetzt.',
        'boot_none': 'PrivOS steht nicht in der Startreihenfolge dieses Computers (der UEFI-Starteintrag ließ sich nicht anlegen, oder die Firmware hat ihn nicht behalten). Bietet die Firmware PrivOS im Boot-Menü nicht an, lege in den Firmware-Einstellungen einen Eintrag für \\EFI\\PrivOS\\grubx64.efi an.',
        'boot_how': 'Startet statt PrivOS ein anderes System: Drücke gleich nach dem Einschalten die Boot-Menü-Taste (oft F11, F12 oder Esc) und wähle PrivOS. Manche Firmware sortiert die Starteinträge von selbst neu.',
        'step_partition': 'Partitionieren', 'step_format': 'Dateisysteme anlegen', 'step_mount': 'Vorbereitung', 'step_copy': 'System kopieren',
        'step_configure': 'Einrichten', 'step_bootloader': 'Bootloader installieren', 'step_finish': 'Abschluss',
        'sum_where': 'Computername %s, Sprache %s, Tastatur %s, Zeitzone %s', 'again': 'Nochmal versuchen? [J/n] ',
        'step_stick': 'Schlüssel-Stick vorbereiten', 'crypt': 'Festplattenverschlüsselung', 'none_plugged': 'Es steckt kein Stick. Steck ihn ein und drücke Enter ',
        'code_show': 'Notfall-Code: Geht der Stick verloren oder kaputt, kommst du nur mit diesem Code an deine Daten. Schreib ihn jetzt auf, nicht beim Computer aufbewahren:',
        'code_check': 'Tippe den Code zur Kontrolle von deinem Zettel ab: ', 'code_wrong': 'Das ist nicht der Code. Schau noch einmal auf deinen Zettel.',
        'erase_stick': 'Den Stick löschen? Sonst bleiben seine Dateien. [j/N] ', 'erase_must': 'Der Stick muss erst gelöscht werden. Weiter? [j/N] ',
    },
}
lang = 'en'


def t(key, *args):
    s = T[lang].get(key) or T['en'][key]
    return s % args if args else s


def boot_lines(boot):
    """For a UEFI installation: where the boot entry ended up in the firmware's boot order (read back after it was written) and how to pick
    PrivOS when the firmware starts something else anyway. `boot` = the dict of the done event; None (BIOS) -> nothing."""
    if not boot:
        return []
    pos = boot.get('position', 0)
    if boot.get('error') or pos < 1:
        first = t('boot_none')
    elif pos == 1:
        first = t('boot_first')
    else:
        first = t('boot_pos', pos, boot.get('count', pos))
    return [first, t('boot_how')]


def yes(answer):
    return answer.strip().lower() in ('', 'y', 'yes', 'j', 'ja')


def ask(prompt):
    try:
        return input(prompt)
    except EOFError:
        print()
        sys.exit(1)


def choose(title, items, default=0, page=18):
    """items: [(label, off_reason)]. Numbered list; a number picks, other text narrows the list down. -> index or None for a disabled pick."""
    print('\n' + title)
    view = list(range(len(items)))
    while True:
        for n, i in enumerate(view[:page], 1):
            label, off = items[i]
            print('  %2d) %s%s' % (n, label, '   [%s]' % off if off else ''))
        if len(view) > page:
            print('      ' + t('more', len(view) - page))
        ans = ask(t('pick', default + 1)).strip()
        if not ans:
            return default if not items[default][1] else None
        if ans.isdigit() and 1 <= int(ans) <= min(len(view), page):
            i = view[int(ans) - 1]
            if items[i][1]:
                print('  ! ' + items[i][1])
                continue
            return i
        words = ans.lower().split()
        view = [i for i, (label, _) in enumerate(items) if all(w in label.lower() for w in words)]
        if not view:
            print('  ' + t('none'))
            view = list(range(len(items)))


def password(who, min_len):
    while True:
        a = getpass.getpass(t('pw', who))
        if len(a) < min_len:
            print(t('pw_short', min_len))
            continue
        if getpass.getpass(t('pw2')) != a:
            print(t('pw_diff'))
            continue
        return a


def crypt(plan):
    """The questions about the encryption: passphrase, key stick, both. Changes the plan."""
    U = I.S.STR[lang]
    ways = ['', 'phrase', 'stick', 'both']
    how = ways[choose(t('crypt'), [('%s: %s' % (U[k], U[k + '_d']), '') for k in ('enc_no', 'enc_yes', 'enc_stick', 'enc_both')], 0)]
    if not how:
        return
    plan.update(encrypt=True, unlock=how)
    if how != 'phrase':
        while True:
            sticks = [d for d in json.loads(I.backend('list')[1])['disks'] if d.get('stick') and d['path'] != plan['disk']]
            items = [('%s  %s  %s' % (d['path'], I.gib(d['size']), d['model']), U['stick_' + d['stick']['why']] if d['stick']['why'] in ('live', 'mounted', 'readonly', 'small', 'error') else '') for d in sticks]
            good = [n for n, (_l, off) in enumerate(items) if not off]
            if not good:
                ask(t('none_plugged'))
                subprocess.run(['udevadm', 'settle', '--timeout=10'], capture_output=True)
                continue
            k = choose(U['stick_t'], items, good[0])
            if k is None:
                continue
            d = sticks[k]
            if d['stick']['boots']:
                print('  ' + U['stick_boots'])
            why = d['stick']['why']
            erase = why == 'empty' or ask('  ' + t('erase_must' if why else 'erase_stick')).strip().lower() in ('y', 'yes', 'j', 'ja')
            if erase or not why:
                break
        plan['stick'] = {'path': d['path'], 'erase': erase}
        plan['code'] = I.stick.new_code()
        print('\n%s\n\n        %s\n' % (t('code_show'), plan['code']))
        while I.stick.clean_code(ask(t('code_check'))) != plan['code']:
            print(t('code_wrong'))
    if how != 'stick':
        plan['passphrase'] = password(U['luks_title'], 8)


def main(argv):
    global lang
    if os.geteuid() != 0:
        print('privos-install text: run it as root.')
        return 1
    print('\n== PrivOS ==')
    i = choose('Language / Sprache', [(n, '') for _c, n in I.LANGS], 0)
    lang = I.LANGS[i or 0][0]
    d_kb, d_tz = I.DEFAULTS.get(lang, I.DEFAULTS['en'])
    print('\n== %s ==' % t('title'))
    kbs = I.keyboards() or [('English (US)', 'us', 'us', '')]
    i = choose(t('kb'), [('%s (%s)' % (k[0], k[1]), '') for k in kbs], next((n for n, k in enumerate(kbs) if k[1] == d_kb), 0))
    kb = kbs[i]
    subprocess.run(['loadkeys', kb[1]], capture_output=True)              # the passwords below are typed on this layout
    zones = I.timezones()
    i = choose(t('tz'), [('%s  (%s)' % (z, c), '') for z, c in zones], next((n for n, (z, _c) in enumerate(zones) if z == d_tz), 0))
    tz = zones[i][0]

    rc, out = I.backend('list')
    data = json.loads(out)
    fw = data['firmware']
    print('\n' + t('fw', 'UEFI' if fw == 'uefi' else 'BIOS'))
    disks = [d for d in data['disks'] if not d['readonly']]
    items = []
    for d in disks:
        known = ['%s%s' % (q['fstype'], ' "%s"' % q['label'] if q['label'] else '') for q in d['partitions'] if q['fstype']]
        what = t('empty') if not d['partitions'] else (t('parts', len(d['partitions']), ', '.join(known[:4])) if known else '%d' % len(d['partitions']))
        off = t('live') if d['live'] else (t('small', 10) if d['size'] < 10 * I.GIB else '')
        items.append(('%s  %s  %s  - %s' % (d['path'], I.gib(d['size']), d['model'] or d['tran'] or '', what), off))
    if not any(not off for _l, off in items):
        print(t('no_disk'))
        return 1
    first = next(n for n, (_l, off) in enumerate(items) if not off)
    i = None
    while i is None:
        i = choose(t('disk'), items, first)
    disk = disks[i]
    big = max([r['size'] for r in disk['free']] or [0])
    opts = []
    if disk['partitions']:
        off = t('mbr') if disk['pttype'] not in ('gpt', None) else (t('nofree', I.MIN_FREE_GIB) if big < I.MIN_FREE_GIB * I.GIB else '')
        opts.append(('free', t('free', I.gib(big)), off))
    opts.append(('wipe', t('wipe'), ''))
    opts.append(('manual', t('manual'), ''))
    j = None
    while j is None:
        j = choose(t('method'), [(o[1], o[2]) for o in opts], next(n for n, o in enumerate(opts) if not o[2]))
    layout = opts[j][0]
    plan = dict(disk=disk['path'], layout=layout, encrypt=False, passphrase='', swap_mib=0, language=lang, keymap=kb[1], kb_layout=kb[2],
                kb_variant=kb[3], timezone=tz, firmware='auto')
    if layout == 'manual':
        print('\n' + t('cfdisk', t('cfdisk_efi') if fw == 'uefi' else ''))
        ask(t('enter'))
        subprocess.run(['cfdisk', disk['path']])
        subprocess.run(['udevadm', 'settle', '--timeout=10'], capture_output=True)
        rc, out = I.backend('list')
        data = json.loads(out)
        parts = [(q, dd) for dd in data['disks'] if not dd['live'] and not dd['readonly'] for q in dd['partitions'] if not q['mounts']]
        if not parts:
            print(t('no_disk'))
            return 1
        labels = [('%s  %s  %s' % (q['path'], I.gib(q['size']), q['fstype'] or '?'), '') for q, _dd in parts]
        manual, fmt = {}, []
        for role in ('root', 'esp', 'home', 'swap'):
            if role == 'esp' and fw != 'uefi':
                continue
            if role in ('home', 'swap'):
                print('\n' + t('role_' + role))
                if not ask('  [Enter = none, 1 = choose] ').strip() == '1':
                    continue
            k = choose(t('role_' + role), labels, 0)
            if k is None:
                return 1
            q = parts[k][0]
            manual[role] = q['path']
            plan['disk'] = parts[k][1]['path'] if role == 'root' else plan['disk']
            usable = {'root': q['fstype'] in ('ext4', 'ext3', 'ext2'), 'esp': q['fstype'] == 'vfat', 'home': q['fstype'] in ('ext4', 'ext3', 'ext2'), 'swap': False}
            if role == 'root' or not usable[role] or yes(ask('  ' + t('format'))):
                fmt.append(role)
        manual['format'] = fmt
        plan['manual'] = manual
    if layout != 'manual' and I.have_cryptsetup():
        crypt(plan)
    while True:
        h = ask('\n%s [privos]: ' % t('host')).strip() or 'privos'
        if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}', h):
            break
        print(t('host_err'))
    plan['hostname'] = h
    plan['root_password'] = password('root', 6)
    plan['user_password'] = password('user', 6)

    rc, out = I.backend('describe', '-', plan=plan)
    try:
        res = json.loads(out)
    except ValueError:
        res = {'error': out.strip()[-300:]}
    if isinstance(res, dict) and res.get('error'):
        print('\n! ' + res['error'])
        return 1
    print('\n' + t('summary'))
    for line in res:
        print('  ' + line)
    print('  ' + t('sum_where', h, dict(I.LANGS)[lang], kb[0], tz))
    if ask('\n' + t('sure')).strip() != ('JA' if lang == 'de' else 'YES'):
        print(t('abort'))
        return 1
    print('\n' + t('working'))
    I.S.hold()
    proc = subprocess.Popen([BACKEND, 'apply', '-'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    proc.stdin.write(json.dumps(plan))
    proc.stdin.close()
    err, last, boot = None, '', None
    for line in proc.stdout:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get('event') == 'step':
            label = t('step_' + ev['name']) if ('step_' + ev['name']) in T['en'] else ev['name']
            print('  [%3d %%] %s' % (ev['pct'], label), flush=True)
        elif ev.get('event') == 'log':
            print('          ' + ev.get('text', ''), flush=True)
        elif ev.get('event') == 'error':
            err = ev.get('message', '?')
        elif ev.get('event') == 'done':
            boot = ev.get('boot')
    proc.wait()
    if proc.returncode != 0 or err:
        print('\n' + t('failed', err or 'code %s' % proc.returncode))
        return 1
    print('\n' + t('done'))
    if plan.get('stick'):
        print(I.S.STR[lang]['done_stick'])
    for line in boot_lines(boot):
        print('\n' + line)
    if yes(ask(t('reboot'))):
        I.S.end('restart', installed=True)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
