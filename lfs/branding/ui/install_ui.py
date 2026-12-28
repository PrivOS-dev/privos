"""PrivOS installer screens (framebuffer UI), started from the start menu ("Install") and from the welcome page of the
installation medium.

The work itself is done by /usr/sbin/privos-install (branding/install/privos_install.py). These screens collect a plan, show
what it will do, and run it while they show the progress. Esc goes back one page everywhere; nothing on any disk is touched
before the summary page is confirmed with Y."""
import json
import os
import random
import re
import select
import subprocess
import sys
import time

for _d in ('/usr/lib/privos/keystick', os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'keystick')):
    if os.path.isdir(_d) and _d not in sys.path:
        sys.path.insert(0, _d)
import stick
import fbui
import start as S
from start import BG, CARD, CARD_SEL, LINE, TEXT, SUB, DIM, ACCENT, SOFT, RED, GREEN, AMBER, Scene

BACKEND = '/usr/sbin/privos-install'
GIB = 1 << 30
MIN_FREE_GIB = 9

IN = {
    'en': {
        'inst_title': 'Install PrivOS', 'inst_step': 'Step %d of %d',
        'hint_list': '↑ ↓  choose      Enter  next      Esc  back',
        'hint_filter': 'type to search      ↑ ↓  choose      Enter  next      Esc  back',
        'hint_text': 'Enter  next      Esc  back',
        'lang_t': 'Language', 'lang_s': 'The language of the installed system. You can change it later in the Settings.',
        'kb_t': 'Keyboard layout', 'kb_s': 'It is used right away: type your passwords with it. Type to search, for example "german".',
        'tz_t': 'Time zone', 'tz_s': 'Where are you? Type to search, for example "Berlin".',
        'disk_t': 'Disk', 'disk_s': 'Where should PrivOS go? You see what is on each disk; nothing is changed before the last page.',
        'disk_mode_uefi': 'This computer started in UEFI mode.', 'disk_mode_bios': 'This computer started in BIOS mode (legacy).',
        'disk_live': 'This is the installation medium.', 'disk_small': 'Too small: PrivOS needs at least %d GiB.',
        'disk_none': 'No disk was found. In a virtual machine, add a second virtual disk first.',
        'disk_empty': 'empty, no partitions', 'disk_parts': '%d partitions: %s', 'disk_parts_nofs': '%d partitions',
        'method_t': 'How to install', 'method_s': 'Disk %s',
        'm_wipe': 'Erase the whole disk', 'm_wipe_d': 'PrivOS gets the whole disk. Everything on it is deleted.',
        'm_free': 'Install next to the other systems', 'm_free_d': 'Uses the biggest free area (%s). The other systems stay as they are.',
        'm_free_mbr': 'This disk has an old-style (MBR) partition table. Use manual partitioning.',
        'm_free_none': 'No free area of at least %d GiB. Make room first (shrink the other system), or partition by hand.',
        'm_manual': 'Partition by hand (advanced)', 'm_manual_d': 'You make the partitions with cfdisk, then say what each one is for.',
        'm_mounted': 'Something on this disk is in use.',
        'enc_t': 'Disk encryption', 'enc_s': 'Encrypts the system (LUKS2): without the key nobody can read the disk, not in another computer either.',
        'enc_no': 'No encryption', 'enc_no_d': 'Simple. Anyone with the disk can read it.',
        'enc_yes': 'Encrypt, with a passphrase', 'enc_yes_d': 'You type it at every start. If you forget it, the data is gone.',
        'enc_stick': 'Encrypt, with a USB stick as the key', 'enc_stick_d': 'PrivOS starts only while this stick is plugged in, and there is nothing to type. Whoever has the stick and the computer gets in.',
        'enc_both': 'Encrypt, with a USB stick and a passphrase', 'enc_both_d': 'Every start needs both. A stolen stick alone opens nothing.',
        'stick_t': 'Key stick', 'stick_s': 'Which USB stick is the key? Plug it in now, it shows up by itself. Other systems on this computer start without it, as before.',
        'stick_none': 'No stick is plugged in yet.', 'stick_keep': 'What is on it can stay.', 'stick_empty': 'Empty.',
        'stick_boots': 'Computers can be started from it, too: yours may then start the stick instead of PrivOS.',
        'stick_erase': 'The key has no room next to what is on it: the stick has to be erased.',
        'stick_live': 'This is the installation medium: take another stick.', 'stick_mounted': 'Something on this stick is in use.',
        'stick_readonly': 'This stick is write-protected.', 'stick_small': 'This stick is too small.', 'stick_error': 'This stick cannot be read.',
        'sf_t': 'What is on the stick', 'sf_keep': 'Keep it', 'sf_keep_d': 'The key goes into a free gap before the files, where nobody sees it.',
        'sf_erase': 'Erase the stick', 'sf_erase_d': 'Everything on it is deleted. After that it is an empty stick for files, with the key on it.',
        'both_desc': 'You type it at every start, when the key stick is plugged in. If you forget it, only the emergency code helps. At least 8 characters.',
        'code_t': 'Emergency code', 'code_s': 'If the stick gets lost or breaks, only this code opens your data. Write it down now, and do not keep it with the computer. It is not shown again.',
        'hint_code': 'Enter  I have written it down      Esc  back',
        'check_t': 'Is it written down right?', 'check_s': 'Type group %d and group %d of the code from your note.', 'check_err': 'That is not right. Esc shows the code again.',
        'luks_title': 'Disk passphrase',
        'luks_desc': 'You type it at every start, before PrivOS boots. If you forget it, the data is lost. At least 8 characters.',
        'host_t': 'Computer name', 'host_s': 'A short name for this computer: letters, digits and hyphens.',
        'host_err': 'Letters, digits and hyphens only; it cannot start with a hyphen.',
        'roles_t': 'Which partition is for what?', 'roles_s': 'Disk %s. Enter chooses a partition, Space switches formatting, C opens cfdisk again.',
        'role_root': 'Root (the system)', 'role_esp': 'EFI system partition', 'role_home': 'Home (optional)', 'role_swap': 'Swap (optional)',
        'role_none': 'not chosen', 'role_format': 'format', 'role_keep': 'keep', 'role_continue': 'Continue',
        'hint_roles': '↑ ↓  choose      Enter  pick      Space  format or keep      X  clear      C  cfdisk      Esc  back',
        'need_root': 'Choose the root partition first.', 'need_esp': 'This computer starts in UEFI mode: choose the EFI system partition.',
        'pick_part': 'Choose a partition', 'pick_part_s': 'For: %s',
        'cfdisk_t': 'Partition the disk', 'cfdisk_s': 'cfdisk opens next. Make at least a root partition (Linux, 8 GiB or more)%s. Write the table, then quit cfdisk.',
        'cfdisk_efi': ' and, on a UEFI computer, an EFI system partition (FAT32, about 512 MiB) unless one exists',
        'cfdisk_go': 'Enter  open cfdisk      Esc  back',
        'sum_t': 'Ready to install', 'sum_s': 'Please check this. Nothing has been changed yet.',
        'sum_wipe': 'ERASE the whole disk %s', 'sum_free': 'Use free space on %s (%s). The other partitions stay.',
        'sum_manual': 'Install on the partitions you chose (disk %s):', 'sum_fmt': 'formatted, its data is ERASED', 'sum_keep': 'kept as it is',
        'sum_enc': 'The system is encrypted (LUKS2).', 'sum_boot': 'Boot loader: %s',
        'sum_stick': 'It starts only with the key stick %s, or with the emergency code.', 'sum_both': 'It starts only with the key stick %s and the passphrase, or with the emergency code.',
        'sum_stick_erase': 'ERASE everything on the stick %s',
        'sum_where': 'Computer name %s · language %s · keyboard %s · time zone %s', 'sum_pw': 'The passwords of root and user are set.',
        'hint_sum': 'Y  install now      Esc  back',
        'checking': 'Checking…',
        'prog_t': 'Installing PrivOS', 'prog_wait': 'Please do not switch the computer off.',
        'p_stick': 'Preparing the key stick', 'p_partition': 'Partitioning the disk', 'p_format': 'Creating the file systems', 'p_mount': 'Preparing',
        'p_copy': 'Copying the system', 'p_configure': 'Setting up your choices', 'p_bootloader': 'Installing the boot loader',
        'p_finish': 'Finishing',
        'err_t': 'The installation failed', 'hint_err': 'Enter  back to the summary      Esc  back to the menu',
        'done_t': 'PrivOS is installed', 'done_s': 'Remove the installation medium, then restart. Log in with the passwords you chose.',
        'hint_done': 'Enter  restart now      P  power off      Esc  keep using this system',
        'done_stick': 'Leave the key stick plugged in: PrivOS starts only with it. You can make a second one as a spare in Settings > Privacy and security.',
        'boot_first': 'The boot entry for PrivOS is first in the boot order of this computer.',
        'boot_pos': 'The firmware put the boot entry for PrivOS at position %d of %d in the boot order.',
        'boot_none': 'PrivOS is not in the boot order of this computer (the UEFI boot entry could not be set up, or the firmware did not keep it). If the firmware does not offer PrivOS in its boot menu, add an entry for \\EFI\\PrivOS\\grubx64.efi in the firmware settings.',
        'boot_how': 'If another system starts instead of PrivOS: press the boot menu key right after switching on (often F11, F12 or Esc) and choose PrivOS. Some firmware sorts the boot entries again by itself.',
        'fw_uefi': 'UEFI', 'fw_bios': 'BIOS (legacy)',
    },
    'de': {
        'inst_title': 'PrivOS installieren', 'inst_step': 'Schritt %d von %d',
        'hint_list': '↑ ↓  wählen      Enter  weiter      Esc  zurück',
        'hint_filter': 'tippen zum Suchen      ↑ ↓  wählen      Enter  weiter      Esc  zurück',
        'hint_text': 'Enter  weiter      Esc  zurück',
        'lang_t': 'Sprache', 'lang_s': 'Die Sprache des installierten Systems. Du kannst sie später in den Einstellungen ändern.',
        'kb_t': 'Tastaturlayout', 'kb_s': 'Es gilt sofort: tippe deine Passwörter damit. Tippen zum Suchen, zum Beispiel "german".',
        'tz_t': 'Zeitzone', 'tz_s': 'Wo bist du? Tippen zum Suchen, zum Beispiel "Berlin".',
        'disk_t': 'Festplatte', 'disk_s': 'Wohin soll PrivOS? Du siehst, was auf jeder Platte ist; bis zur letzten Seite wird nichts verändert.',
        'disk_mode_uefi': 'Dieser Computer ist im UEFI-Modus gestartet.', 'disk_mode_bios': 'Dieser Computer ist im BIOS-Modus (Legacy) gestartet.',
        'disk_live': 'Das ist das Installationsmedium.', 'disk_small': 'Zu klein: PrivOS braucht mindestens %d GiB.',
        'disk_none': 'Keine Festplatte gefunden. In einer virtuellen Maschine zuerst eine zweite virtuelle Platte hinzufügen.',
        'disk_empty': 'leer, keine Partitionen', 'disk_parts': '%d Partitionen: %s', 'disk_parts_nofs': '%d Partitionen',
        'method_t': 'Wie installieren?', 'method_s': 'Festplatte %s',
        'm_wipe': 'Die ganze Platte löschen', 'm_wipe_d': 'PrivOS bekommt die ganze Platte. Alles darauf wird gelöscht.',
        'm_free': 'Neben den anderen Systemen installieren', 'm_free_d': 'Nutzt den größten freien Bereich (%s). Die anderen Systeme bleiben, wie sie sind.',
        'm_free_mbr': 'Diese Platte hat eine alte (MBR-)Partitionstabelle. Nimm die manuelle Partitionierung.',
        'm_free_none': 'Kein freier Bereich von mindestens %d GiB. Erst Platz schaffen (das andere System verkleinern) oder von Hand partitionieren.',
        'm_manual': 'Von Hand partitionieren (fortgeschritten)', 'm_manual_d': 'Du legst die Partitionen mit cfdisk an und sagst dann, wofür jede ist.',
        'm_mounted': 'Auf dieser Platte wird gerade etwas benutzt.',
        'enc_t': 'Festplattenverschlüsselung', 'enc_s': 'Verschlüsselt das System (LUKS2): Ohne den Schlüssel kann niemand die Platte lesen, auch nicht in einem anderen Computer.',
        'enc_no': 'Keine Verschlüsselung', 'enc_no_d': 'Einfach. Wer die Platte hat, kann sie lesen.',
        'enc_yes': 'Verschlüsseln, mit Passphrase', 'enc_yes_d': 'Du tippst sie bei jedem Start. Vergisst du sie, sind die Daten weg.',
        'enc_stick': 'Verschlüsseln, mit einem USB-Stick als Schlüssel', 'enc_stick_d': 'PrivOS startet nur, solange dieser Stick steckt, und du musst nichts tippen. Wer den Stick und den Computer hat, kommt rein.',
        'enc_both': 'Verschlüsseln, mit USB-Stick und Passphrase', 'enc_both_d': 'Jeder Start braucht beides. Ein gestohlener Stick allein öffnet nichts.',
        'stick_t': 'Schlüssel-Stick', 'stick_s': 'Welcher USB-Stick ist der Schlüssel? Steck ihn jetzt ein, er erscheint von selbst. Andere Systeme auf diesem Computer starten weiter ohne ihn.',
        'stick_none': 'Es steckt noch kein Stick.', 'stick_keep': 'Was darauf ist, kann bleiben.', 'stick_empty': 'Leer.',
        'stick_boots': 'Auch von ihm kann ein Computer starten: Deiner startet dann vielleicht den Stick statt PrivOS.',
        'stick_erase': 'Neben dem, was darauf ist, hat der Schlüssel keinen Platz: Der Stick muss gelöscht werden.',
        'stick_live': 'Das ist das Installationsmedium: Nimm einen anderen Stick.', 'stick_mounted': 'Auf diesem Stick wird gerade etwas benutzt.',
        'stick_readonly': 'Dieser Stick ist schreibgeschützt.', 'stick_small': 'Dieser Stick ist zu klein.', 'stick_error': 'Dieser Stick lässt sich nicht lesen.',
        'sf_t': 'Was auf dem Stick ist', 'sf_keep': 'Behalten', 'sf_keep_d': 'Der Schlüssel kommt in eine freie Lücke vor den Dateien, wo ihn niemand sieht.',
        'sf_erase': 'Den Stick löschen', 'sf_erase_d': 'Alles darauf wird gelöscht. Danach ist es ein leerer Stick für Dateien, mit dem Schlüssel darauf.',
        'both_desc': 'Du tippst sie bei jedem Start, wenn der Schlüssel-Stick steckt. Vergisst du sie, hilft nur noch der Notfall-Code. Mindestens 8 Zeichen.',
        'code_t': 'Notfall-Code', 'code_s': 'Geht der Stick verloren oder kaputt, kommst du nur mit diesem Code an deine Daten. Schreib ihn jetzt auf und bewahre ihn nicht beim Computer auf. Er wird nicht noch einmal gezeigt.',
        'hint_code': 'Enter  ich habe ihn aufgeschrieben      Esc  zurück',
        'check_t': 'Richtig aufgeschrieben?', 'check_s': 'Tippe Gruppe %d und Gruppe %d des Codes von deinem Zettel ab.', 'check_err': 'Das stimmt nicht. Esc zeigt den Code noch einmal.',
        'luks_title': 'Passphrase der Festplatte',
        'luks_desc': 'Du tippst sie bei jedem Start, bevor PrivOS bootet. Vergisst du sie, sind die Daten weg. Mindestens 8 Zeichen.',
        'host_t': 'Computername', 'host_s': 'Ein kurzer Name für diesen Computer: Buchstaben, Ziffern und Bindestriche.',
        'host_err': 'Nur Buchstaben, Ziffern und Bindestriche; kein Bindestrich am Anfang.',
        'roles_t': 'Welche Partition wofür?', 'roles_s': 'Festplatte %s. Enter wählt eine Partition, Leertaste schaltet Formatieren um, C öffnet cfdisk wieder.',
        'role_root': 'Root (das System)', 'role_esp': 'EFI-Systempartition', 'role_home': 'Home (optional)', 'role_swap': 'Swap (optional)',
        'role_none': 'nicht gewählt', 'role_format': 'formatieren', 'role_keep': 'behalten', 'role_continue': 'Weiter',
        'hint_roles': '↑ ↓  wählen      Enter  aussuchen      Leertaste  formatieren/behalten      X  leeren      C  cfdisk      Esc  zurück',
        'need_root': 'Wähle zuerst die Root-Partition.', 'need_esp': 'Dieser Computer startet im UEFI-Modus: wähle die EFI-Systempartition.',
        'pick_part': 'Partition wählen', 'pick_part_s': 'Für: %s',
        'cfdisk_t': 'Die Platte partitionieren', 'cfdisk_s': 'Als Nächstes öffnet sich cfdisk. Lege mindestens eine Root-Partition an (Linux, 8 GiB oder mehr)%s. Schreibe die Tabelle und beende cfdisk.',
        'cfdisk_efi': ' und, auf einem UEFI-Computer, eine EFI-Systempartition (FAT32, etwa 512 MiB), falls es keine gibt',
        'cfdisk_go': 'Enter  cfdisk öffnen      Esc  zurück',
        'sum_t': 'Bereit zum Installieren', 'sum_s': 'Bitte prüfe das. Es wurde noch nichts verändert.',
        'sum_wipe': 'Die ganze Platte %s LÖSCHEN', 'sum_free': 'Freien Platz auf %s nutzen (%s). Die anderen Partitionen bleiben.',
        'sum_manual': 'Auf den gewählten Partitionen installieren (Platte %s):', 'sum_fmt': 'wird formatiert, die Daten werden GELÖSCHT', 'sum_keep': 'bleibt unverändert',
        'sum_enc': 'Das System wird verschlüsselt (LUKS2).', 'sum_boot': 'Bootloader: %s',
        'sum_stick': 'Es startet nur mit dem Schlüssel-Stick %s oder mit dem Notfall-Code.', 'sum_both': 'Es startet nur mit dem Schlüssel-Stick %s und der Passphrase oder mit dem Notfall-Code.',
        'sum_stick_erase': 'ALLES auf dem Stick %s wird gelöscht',
        'sum_where': 'Computername %s · Sprache %s · Tastatur %s · Zeitzone %s', 'sum_pw': 'Die Passwörter von root und user sind gesetzt.',
        'hint_sum': 'J  jetzt installieren      Esc  zurück',
        'checking': 'Prüfe…',
        'prog_t': 'PrivOS wird installiert', 'prog_wait': 'Bitte schalte den Computer nicht aus.',
        'p_stick': 'Der Schlüssel-Stick wird vorbereitet', 'p_partition': 'Die Platte wird partitioniert', 'p_format': 'Die Dateisysteme werden angelegt', 'p_mount': 'Vorbereitung',
        'p_copy': 'Das System wird kopiert', 'p_configure': 'Deine Auswahl wird eingerichtet', 'p_bootloader': 'Der Bootloader wird installiert',
        'p_finish': 'Abschluss',
        'err_t': 'Die Installation ist fehlgeschlagen', 'hint_err': 'Enter  zurück zur Übersicht      Esc  zurück zum Menü',
        'done_t': 'PrivOS ist installiert', 'done_s': 'Entferne das Installationsmedium und starte neu. Melde dich mit den gewählten Passwörtern an.',
        'hint_done': 'Enter  jetzt neu starten      P  ausschalten      Esc  dieses System weiter benutzen',
        'done_stick': 'Lass den Schlüssel-Stick stecken: PrivOS startet nur mit ihm. Einen zweiten als Ersatz machst du unter Einstellungen > Privatsphäre und Sicherheit.',
        'boot_first': 'Der Starteintrag für PrivOS steht in der Startreihenfolge dieses Computers an erster Stelle.',
        'boot_pos': 'Die Firmware hat den Starteintrag für PrivOS an Stelle %d von %d der Startreihenfolge gesetzt.',
        'boot_none': 'PrivOS steht nicht in der Startreihenfolge dieses Computers (der UEFI-Starteintrag ließ sich nicht anlegen, oder die Firmware hat ihn nicht behalten). Bietet die Firmware PrivOS im Boot-Menü nicht an, lege in den Firmware-Einstellungen einen Eintrag für \\EFI\\PrivOS\\grubx64.efi an.',
        'boot_how': 'Startet statt PrivOS ein anderes System: Drücke gleich nach dem Einschalten die Boot-Menü-Taste (oft F11, F12 oder Esc) und wähle PrivOS. Manche Firmware sortiert die Starteinträge von selbst neu.',
        'fw_uefi': 'UEFI', 'fw_bios': 'BIOS (Legacy)',
    },
}
for _l in IN:
    S.STR[_l].update(IN[_l])

LANGS = [('en', 'English'), ('de', 'Deutsch')]
# (label, console keymap, xkb layout, xkb variant). Entries whose console keymap is missing in the image are not offered.
KEYBOARDS = [
    ('English (US)', 'us', 'us', ''), ('English (UK)', 'uk', 'gb', ''), ('English (US, Dvorak)', 'dvorak', 'us', 'dvorak'),
    ('German', 'de-latin1', 'de', ''), ('German (no dead keys)', 'de-latin1-nodeadkeys', 'de', 'nodeadkeys'),
    ('Austrian', 'de-latin1', 'at', ''), ('Swiss (German)', 'sg-latin1', 'ch', ''), ('Swiss (French)', 'fr_CH-latin1', 'ch', 'fr'),
    ('French', 'fr-latin9', 'fr', ''), ('French (Belgian)', 'be-latin1', 'be', ''), ('Canadian (French)', 'cf', 'ca', ''),
    ('Spanish', 'es', 'es', ''), ('Spanish (Latin American)', 'la-latin1', 'latam', ''),
    ('Portuguese', 'pt-latin1', 'pt', ''), ('Portuguese (Brazil)', 'br-abnt2', 'br', ''),
    ('Italian', 'it', 'it', ''), ('Dutch', 'nl', 'nl', ''), ('Swedish', 'sv-latin1', 'se', ''), ('Norwegian', 'no-latin1', 'no', ''),
    ('Danish', 'dk-latin1', 'dk', ''), ('Finnish', 'fi', 'fi', ''), ('Icelandic', 'is-latin1', 'is', ''), ('Irish', 'ie', 'ie', ''),
    ('Polish', 'pl2', 'pl', ''), ('Czech', 'cz-lat2', 'cz', ''), ('Slovak', 'sk-qwertz', 'sk', ''), ('Hungarian', 'hu', 'hu', ''),
    ('Romanian', 'ro', 'ro', ''), ('Croatian', 'croat', 'hr', ''), ('Slovenian', 'slovene', 'si', ''), ('Greek', 'gr', 'gr', ''),
    ('Turkish', 'trq', 'tr', ''), ('Russian', 'ru', 'ru', ''), ('Ukrainian', 'ua-utf', 'ua', ''), ('Bulgarian', 'bg_bds-utf8', 'bg', ''),
    ('Japanese', 'jp106', 'jp', ''),
]
DEFAULTS = {'en': ('us', 'UTC'), 'de': ('de-latin1', 'Europe/Berlin')}


# --------------------------------------------------------------------------------------------------- data
def keymap_names():
    names = set()
    for dp, _dn, fn in os.walk('/usr/share/keymaps'):
        for f in fn:
            names.add(f.split('.map')[0])
    return names


def keyboards():
    have = keymap_names()
    return [k for k in KEYBOARDS if k[1] in have]


def timezones():
    """[(zone, country)] from the tz database; UTC first."""
    countries = {}
    try:
        for ln in open('/usr/share/zoneinfo/iso3166.tab', encoding='utf-8'):
            if not ln.startswith('#') and '\t' in ln:
                cc, name = ln.rstrip('\n').split('\t', 1)
                countries[cc] = name
    except OSError:
        pass
    zones = []
    try:
        for ln in open('/usr/share/zoneinfo/zone.tab', encoding='utf-8'):
            if ln.startswith('#'):
                continue
            f = ln.rstrip('\n').split('\t')
            if len(f) >= 3:
                zones.append((f[2], countries.get(f[0], f[0]) + (' - ' + f[3] if len(f) > 3 and f[3] else '')))
    except OSError:
        pass
    zones.sort()
    return [('UTC', 'Coordinated Universal Time')] + zones


def gib(b):
    return '%.1f GiB' % (b / GIB)


def plugged():
    """the disks that are there now: another stick is another number, also under the same name"""
    out = []
    for n in sorted(os.listdir('/sys/block')) if os.path.isdir('/sys/block') else []:
        try:
            out.append((n, open('/sys/block/%s/diskseq' % n).read(), open('/sys/block/%s/size' % n).read()))
        except OSError:
            pass
    return out


def have_cryptsetup():
    """Encryption is offered only when the image can open the volume again at boot."""
    return any(os.access(d + '/cryptsetup', os.X_OK) for d in ('/usr/sbin', '/usr/bin', '/sbin', '/bin'))


def backend(*args, plan=None, timeout=120):
    """Runs privos-install; the plan (with the passwords) goes in through stdin. -> (returncode, stdout)"""
    r = subprocess.run([BACKEND, *args], input=json.dumps(plan) if plan is not None else None, text=True, capture_output=True, timeout=timeout)
    return r.returncode, r.stdout


# --------------------------------------------------------------------------------------------------- drawing helpers
def text_of(v):
    return v() if callable(v) else v


def header(ui, x, w, title, sub, step, draw=True):
    """Title, optional sentence under it, step counter. -> y below the header (draw=False: only measure)"""
    fb = ui.fb
    if draw:
        fb.text(x, ui.px(30), title, ui.fs(28), TEXT, BG, True)
        if step:
            fb.text(x + w, ui.px(38), ui.T('inst_step', *step), ui.fs(14), DIM, BG, False, 'r')
    y = ui.px(30) + ui.fs(28) + ui.px(14)
    for ln in ui.wrap(sub or '', ui.fs(16), w):
        if draw:
            fb.text(x, y, ln, ui.fs(16), SUB, BG)
        y += int(ui.fs(16) * 1.45)
    return y + ui.px(16)


def fit(ui, s, size, width, bold=False):
    """s, shortened with an ellipsis until it is not wider than width."""
    if ui.fb.measure(s, size, bold)[0] <= width:
        return s
    while s and ui.fb.measure(s + '…', size, bold)[0] > width:
        s = s[:-1]
    return s.rstrip() + '…'


def hint_lines(ui, hint, size, width):
    """The key hints ("Enter  next      Esc  back": groups separated by 3+ spaces) spread over as many centred lines as needed."""
    lines, cur = [], ''
    for seg in (g for g in re.split(r'\s{3,}', hint.strip()) if g):
        trial = cur + '      ' + seg if cur else seg
        if cur and ui.fb.measure(trial, size)[0] > width:
            lines.append(cur)
            cur = seg
        else:
            cur = trial
    return lines + [cur] if cur else lines


def footer_reserve(ui, hint):
    """How much room from the bottom edge the hint takes."""
    n = max(1, len(hint_lines(ui, hint, ui.fs(14), ui.fb.w - 2 * ui.px(24))))
    return ui.px(46) + (n - 1) * int(ui.fs(14) * 1.5) + ui.px(12)


def footer(ui, hint):
    fb = ui.fb
    size, lh = ui.fs(14), int(ui.fs(14) * 1.5)
    lines = hint_lines(ui, hint, size, fb.w - 2 * ui.px(24))
    top = fb.h - ui.px(46) - (len(lines) - 1) * lh
    fb.rect(0, top - ui.px(12), fb.w, fb.h - top + ui.px(12), BG)
    for i, ln in enumerate(lines):
        fb.text(fb.w // 2, top + i * lh, ln, size, SUB, BG, False, 'c')


def column(ui):
    """-> (x, width) of the content column."""
    fb = ui.fb
    margin = max(ui.px(28), fb.w // 12)
    w = min(fb.w - 2 * margin, ui.px(980))
    return (fb.w - w) // 2, w


class ListPage(Scene):
    """A list to choose from. items: dicts {value, label, right='', detail='', off=''}; `off` is the reason an item cannot be chosen.
    Returns ('next', value) or 'back'. filterable: typing narrows the list down."""
    interval = 0.5

    def __init__(self, ui, title, sub, items, sel=0, filterable=False, step=None, on_move=None, empty=''):
        super().__init__(ui)
        self.title, self.sub, self.items, self.filterable, self.step = title, sub, items, filterable, step
        self.on_move, self.empty = on_move, empty
        self.filter = ''
        self.view = list(items)
        self.sel = max(0, min(sel, len(self.view) - 1))
        self.top = 0
        self._geo = None
        self.fit()

    def geo(self):
        if self._geo is None:
            ui, fb = self.ui, self.fb
            x, w = column(ui)
            y = header(ui, x, w, text_of(self.title), text_of(self.sub), self.step, draw=False)
            filt_h = ui.px(44)
            list_y = y + (filt_h + ui.px(10) if self.filterable else 0)
            pad, gap = ui.px(18), ui.px(3)
            lsize, dsize = ui.fs(17), ui.fs(14)
            dmax = max([min(2, len(ui.wrap(it['detail'], dsize, w - 2 * pad))) for it in self.items if it.get('detail')] or [0])
            if dmax:                                                       # two-line rows: name + up to two lines of explanation
                rh = 2 * gap + ui.px(8) + int(lsize * 1.5) + dmax * int(dsize * 1.45) + ui.px(8)
            else:
                rh = max(ui.px(38), int(lsize * 2.0))
            note_h = 2 * int(ui.fs(16) * 1.45) + ui.px(12) if any(it.get('off') for it in self.items) else 0
            bottom = fb.h - footer_reserve(ui, ui.T('hint_filter' if self.filterable else 'hint_list')) - note_h
            n_vis = max(2, (bottom - list_y) // rh)
            self._geo = dict(x=x, w=w, y=y, filt_y=y, filt_h=filt_h, list_y=list_y, rh=rh, n_vis=n_vis, note_h=note_h, pad=pad, gap=gap)
        return self._geo

    def fit(self):
        g = self.geo()
        if self.sel < self.top:
            self.top = self.sel
        if self.sel >= self.top + g['n_vis']:
            self.top = self.sel - g['n_vis'] + 1
        self.top = max(0, min(self.top, max(0, len(self.view) - g['n_vis'])))

    # ---- drawing
    def draw(self):
        ui, fb = self.ui, self.fb
        self._geo = None
        fb.clear(BG)
        g = self.geo()
        header(ui, g['x'], g['w'], text_of(self.title), text_of(self.sub), self.step)
        footer(ui, ui.T('hint_filter' if self.filterable else 'hint_list'))
        if self.filterable:
            self.draw_filter()
        self.draw_list()

    def draw_filter(self):
        ui, fb = self.ui, self.fb
        g = self.geo()
        fb.card(g['x'], g['filt_y'], g['w'], g['filt_h'], 0, CARD, ACCENT, ui.px(1), BG)
        ty = g['filt_y'] + (g['filt_h'] - ui.fs(17)) // 2 - ui.px(2)
        shown = self.filter + '_'
        fb.text(g['x'] + ui.px(16), ty, shown, ui.fs(17), TEXT, CARD)
        fb.text(g['x'] + g['w'] - ui.px(16), ty, '%d' % len(self.view), ui.fs(15), DIM, CARD, False, 'r')

    def draw_list(self):
        ui, fb = self.ui, self.fb
        g = self.geo()
        fb.rect(g['x'] - ui.px(6), g['list_y'] - ui.px(2), g['w'] + ui.px(12), g['n_vis'] * g['rh'] + g['note_h'] + ui.px(16), BG)
        if not self.view:
            fb.text(g['x'] + ui.px(8), g['list_y'] + ui.px(8), self.empty or ui.T('disk_none'), ui.fs(17), AMBER, BG)
            return
        for r in range(g['n_vis']):
            i = self.top + r
            if i < len(self.view):
                self.draw_row(i)
        if len(self.view) > g['n_vis']:                                   # scroll bar
            tot = g['n_vis'] * g['rh']
            bar = max(ui.px(18), tot * g['n_vis'] // len(self.view))
            pos = (tot - bar) * self.top // max(1, len(self.view) - g['n_vis'])
            fb.rrect(g['x'] + g['w'] + ui.px(6), g['list_y'] + pos, ui.px(4), bar, 0, LINE, BG)
        self.draw_note()

    def draw_row(self, i):
        ui, fb = self.ui, self.fb
        g = self.geo()
        it = self.view[i]
        y = g['list_y'] + (i - self.top) * g['rh']
        sel, off = i == self.sel, bool(it.get('off'))
        gap, pad = g['gap'], g['pad']
        fb.rect(g['x'] - ui.px(2), y, g['w'] + ui.px(4), g['rh'], BG)
        fill = CARD_SEL if sel else CARD
        fb.card(g['x'], y + gap, g['w'], g['rh'] - 2 * gap, 0, fill, ACCENT if sel else LINE, ui.px(1), BG)
        fg = DIM if off else TEXT
        inner = g['w'] - 2 * pad
        right, rw = '', 0
        if it.get('right'):
            right = fit(ui, it['right'], ui.fs(15), inner // 2)
            rw = fb.measure(right, ui.fs(15))[0] + ui.px(16)
        label = fit(ui, it['label'], ui.fs(17), inner - rw, True)
        if it.get('detail'):
            fb.text(g['x'] + pad, y + gap + ui.px(8), label, ui.fs(17), fg, fill, True)
            for k, ln in enumerate(ui.wrap(it['detail'], ui.fs(14), inner)[:2]):
                fb.text(g['x'] + pad, y + gap + ui.px(8) + int(ui.fs(17) * 1.5) + k * int(ui.fs(14) * 1.45), ln, ui.fs(14), DIM if off else SUB, fill)
        else:
            fb.text(g['x'] + pad, y + (g['rh'] - ui.fs(17)) // 2 - ui.px(2), label, ui.fs(17), fg, fill, sel)
        if right:
            fb.text(g['x'] + g['w'] - pad, y + (g['rh'] - ui.fs(15)) // 2 - ui.px(2), right, ui.fs(15), DIM, fill, False, 'r')

    def draw_note(self):
        """Why the item under the cursor cannot be chosen (up to two lines, below the list)."""
        ui, fb = self.ui, self.fb
        g = self.geo()
        if not g['note_h']:
            return
        ny = g['list_y'] + min(g['n_vis'], len(self.view)) * g['rh'] + ui.px(8)
        fb.rect(0, ny, fb.w, g['note_h'], BG)
        if self.view and self.view[self.sel].get('off'):
            for k, ln in enumerate(ui.wrap(self.view[self.sel]['off'], ui.fs(16), g['w'])[:2]):
                fb.text(fb.w // 2, ny + k * int(ui.fs(16) * 1.45), ln, ui.fs(16), AMBER, BG, False, 'c')

    # ---- keys
    def refilter(self):
        words = self.filter.lower().split()
        self.view = [it for it in self.items if all(w in (it['label'] + ' ' + it.get('right', '')).lower() for w in words)]
        self.sel, self.top = 0, 0

    def key(self, k):
        g = self.geo()
        n, old = len(self.view), self.sel
        if k == 'up':
            self.sel = max(0, self.sel - 1)
        elif k == 'down':
            self.sel = min(n - 1, self.sel + 1)
        elif k == 'pageup':
            self.sel = max(0, self.sel - g['n_vis'])
        elif k == 'pagedown':
            self.sel = min(n - 1, self.sel + g['n_vis'])
        elif k == 'home':
            self.sel = 0
        elif k == 'end':
            self.sel = max(0, n - 1)
        elif k == 'enter':
            if self.view and not self.view[self.sel].get('off'):
                return ('next', self.view[self.sel]['value'])
            return None
        elif k == 'esc':
            if self.filterable and self.filter:
                self.filter = ''
                self.refilter()
                self.draw_filter()
                self.draw_list()
                return None
            return 'back'
        elif self.filterable and (k == 'backspace' or k == 'ctrl-u' or (len(k) == 1 and k >= ' ')):
            self.filter = '' if k == 'ctrl-u' else self.filter[:-1] if k == 'backspace' else self.filter + k
            self.refilter()
            self.draw_filter()
            self.draw_list()
            return None
        else:
            return None
        if self.sel != old:
            self.fit()
            self.draw_list()
            if self.on_move and self.view:
                self.on_move(self.view[self.sel]['value'], self)
        return None


class StickPage(ListPage):
    """The sticks that are plugged in, also those that come while the page is open. source() -> the items"""

    def __init__(self, ui, title, sub, source, step=None):
        self.source, self.there = source, plugged()
        super().__init__(ui, title, sub, source(), step=step, empty=ui.T('stick_none'))
        self.sel = next((i for i, it in enumerate(self.view) if not it['off']), 0)
        self.fit()

    def tick(self):
        now = plugged()
        if now == self.there:
            return None
        self.there = now
        subprocess.run(['udevadm', 'settle', '--timeout=5'], capture_output=True)
        old = self.view[self.sel]['value'] if self.view else None
        self.items = self.source()
        self.view = list(self.items)
        new = [i for i, it in enumerate(self.view) if not it['off']]
        self.sel = next((i for i, it in enumerate(self.view) if it['value'] == old and not it['off']), new[0] if new else 0)
        self.top, self._geo = 0, None
        self.fit()
        self.draw()
        return None


class CodePage(Scene):
    """The emergency code, big enough to write it down. Returns 'next' or 'back'."""

    def __init__(self, ui, code, step=None):
        super().__init__(ui)
        self.code, self.step = code, step

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        x, w = column(ui)
        y = header(ui, x, w, ui.T('code_t'), ui.T('code_s'), self.step)
        footer(ui, ui.T('hint_code'))
        groups = self.code.split('-')
        cols, size = 3, ui.fs(40)
        rows = -(-len(groups) // cols)
        cw = w // cols
        rh = int(size * 1.35) + ui.px(40)
        room = fb.h - footer_reserve(ui, ui.T('hint_code')) - ui.px(12) - y
        if rows * rh > room:
            rh = room // rows
            size = min(size, max(ui.fs(20), int((rh - ui.px(24)) / 1.5)))
        for i, g in enumerate(groups):
            gx, gy = x + (i % cols) * cw, y + (i // cols) * rh
            fb.card(gx + ui.px(4), gy + ui.px(4), cw - ui.px(8), rh - ui.px(8), 0, CARD, LINE, ui.px(1), BG)
            fb.text(gx + ui.px(16), gy + ui.px(12), '%d' % (i + 1), ui.fs(14), DIM, CARD)
            fb.text(gx + cw // 2, gy + (rh - size) // 2 - ui.px(3), g, size, TEXT, CARD, True, 'c')

    def key(self, k):
        return {'enter': 'next', 'esc': 'back'}.get(k)


class TextPage(Scene):
    """One line of text. validate(text) -> '' or an error message. Returns ('next', text) or 'back'."""

    def __init__(self, ui, title, sub, value='', validate=None, step=None, maxlen=63):
        super().__init__(ui)
        self.title, self.sub, self.value, self.validate, self.step, self.maxlen = title, sub, value, validate, step, maxlen
        self.error = ''

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        x, w = column(ui)
        self.y = header(ui, x, w, self.title, self.sub, self.step)
        footer(ui, ui.T('hint_text'))
        self.dynamic()

    def dynamic(self):
        ui, fb = self.ui, self.fb
        x, w = column(ui)
        h = ui.px(52)
        w = min(w, ui.px(520))
        fb.rect(x - ui.px(6), self.y - ui.px(6), w + ui.px(12), h + ui.px(70), BG)
        fb.card(x, self.y, w, h, 0, CARD, RED if self.error else ACCENT, ui.px(1), BG)
        shown = self.value + '_'
        fb.text(x + ui.px(20), self.y + (h - ui.fs(20)) // 2 - ui.px(2), shown, ui.fs(20), TEXT, CARD)
        if self.error:
            fb.text(x, self.y + h + ui.px(14), self.error, ui.fs(16), RED, BG)

    def key(self, k):
        if k == 'esc':
            return 'back'
        if k == 'enter':
            err = self.validate(self.value) if self.validate else ''
            if not err:
                return ('next', self.value)
            self.error = err
        elif k == 'backspace':
            self.value, self.error = self.value[:-1], ''
        elif k == 'ctrl-u':
            self.value, self.error = '', ''
        elif len(k) == 1 and k >= ' ' and len(self.value) < self.maxlen:
            self.value, self.error = self.value + k, ''
        self.dynamic()
        return None


class InfoPage(Scene):
    """Text + an optional list of lines, answered with keys. keys: {key: result}."""

    def __init__(self, ui, title, sub, hint, keys, lines=(), color=TEXT, step=None):
        super().__init__(ui)
        self.title, self.sub, self.hint, self.keys, self.lines, self.color, self.step = title, sub, hint, keys, lines, color, step

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        x, w = column(ui)
        y = header(ui, x, w, self.title, self.sub, self.step)
        footer(ui, self.hint)
        if self.lines:
            self.draw_lines(x, w, y)

    def draw_lines(self, x, w, y):
        """lines: (text, color, bold) tuples in a card."""
        ui, fb = self.ui, self.fb
        lh = int(ui.fs(16) * 1.6)
        wrapped = []
        for text, color, bold in self.lines:
            for i, ln in enumerate(ui.wrap(text.lstrip(), ui.fs(16), w - ui.px(60), bold)):
                wrapped.append((('    ' if text.startswith(' ') else '') + ln, color, bold))
        maxh = fb.h - footer_reserve(ui, self.hint) - ui.px(12) - y
        wrapped = wrapped[:max(1, maxh // lh - 1)]
        fb.card(x, y, w, len(wrapped) * lh + ui.px(28), 0, CARD, LINE, ui.px(1), BG)
        yy = y + ui.px(14)
        for ln, color, bold in wrapped:
            fb.text(x + ui.px(22), yy, ln, ui.fs(16), color, CARD, bold)
            yy += lh

    def key(self, k):
        return self.keys.get(k)


class RolesPage(Scene):
    """Manual partitioning: which partition is root / EFI / home / swap, and whether it is formatted."""

    def __init__(self, ui, disk, uefi, assign, fmt, step=None, message='', sel=0):
        super().__init__(ui)
        self.disk, self.uefi, self.assign, self.fmt, self.step, self.message = disk, uefi, assign, fmt, step, message
        self.rows = ['root'] + (['esp'] if uefi else []) + ['home', 'swap', 'go']
        self.sel = max(0, min(sel, len(self.rows) - 1))

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        x, w = column(ui)
        self.y = header(ui, x, w, ui.T('roles_t'), ui.T('roles_s', self.disk), self.step)
        footer(ui, ui.T('hint_roles'))
        self.rows_draw()

    def rows_draw(self):
        ui, fb = self.ui, self.fb
        x, w = column(ui)
        rh = max(ui.px(56), int(ui.fs(17) * 3.0))
        fb.rect(0, self.y - ui.px(4), fb.w, len(self.rows) * rh + ui.px(60), BG)
        for i, role in enumerate(self.rows):
            y = self.y + i * rh
            sel = i == self.sel
            fill = CARD_SEL if sel else CARD
            gap = ui.px(3)
            fb.card(x, y + gap, w, rh - 2 * gap, 0, fill, ACCENT if sel else LINE, ui.px(1), BG)
            if role == 'go':
                fb.text(x + w // 2, y + (rh - ui.fs(18)) // 2 - ui.px(2), ui.T('role_continue'), ui.fs(18), SOFT if sel else TEXT, fill, True, 'c')
                continue
            pad = ui.px(18)
            inner = w - 2 * pad
            ty = y + (rh - ui.fs(16)) // 2 - ui.px(2)
            fb.text(x + pad, y + (rh - ui.fs(17)) // 2 - ui.px(2), fit(ui, ui.T('role_' + role), ui.fs(17), int(inner * 0.36), True), ui.fs(17), TEXT, fill, True)
            part = self.assign.get(role)
            sw = 0
            if part:
                f = self.fmt.get(role)
                status = ui.T('role_format' if f else 'role_keep')
                sw = fb.measure(status, ui.fs(16))[0] + ui.px(16)
                fb.text(x + w - pad, ty, status, ui.fs(16), AMBER if f else GREEN, fill, False, 'r')
            lx = x + pad + int(inner * 0.38)
            label = fit(ui, part['label'] if part else ui.T('role_none'), ui.fs(16), x + w - pad - sw - lx)
            fb.text(lx, ty, label, ui.fs(16), SUB if part else DIM, fill)
        if self.message:
            fb.text(fb.w // 2, self.y + len(self.rows) * rh + ui.px(12), self.message, ui.fs(16), AMBER, BG, False, 'c')

    def key(self, k):
        n = len(self.rows)
        role = self.rows[self.sel]
        self.message = ''
        if k == 'up':
            self.sel = (self.sel - 1) % n
        elif k in ('down', 'tab'):
            self.sel = (self.sel + 1) % n
        elif k == 'home':
            self.sel = 0
        elif k == 'end':
            self.sel = n - 1
        elif k == 'esc':
            return 'back'
        elif k in ('c', 'C'):
            return ('cfdisk', None)
        elif k == 'enter':
            if role != 'go':
                return ('pick', role)
            if not self.assign.get('root'):
                self.message = self.ui.T('need_root')
            elif self.uefi and not self.assign.get('esp'):
                self.message = self.ui.T('need_esp')
            else:
                return ('next', None)
        elif k == ' ' and role != 'go' and self.assign.get(role):
            self.fmt[role] = not self.fmt.get(role)
        elif k in ('x', 'X', 'delete', 'backspace') and role != 'go':
            self.assign[role] = None
        else:
            return None
        self.rows_draw()
        return None


class ProgressPage(Scene):
    """Runs privos-install and shows how far it is. Returns ('done', where the UEFI boot entry ended up: the dict of the done event or None)
    or ('error', message)."""
    interval = 0.1

    def __init__(self, ui, plan):
        super().__init__(ui)
        self.pct, self.step, self.logs, self.buf, self.err = 0.0, 'partition', [], b'', ''
        self.result = None
        self.proc = subprocess.Popen([BACKEND, 'apply', '-'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.proc.stdin.write(json.dumps(plan).encode())
        self.proc.stdin.close()
        self.shown = (-1, '', '')
        self.t0 = time.time()

    def draw(self):
        ui, fb = self.ui, self.fb
        fb.clear(BG)
        x, w = column(ui)
        header(ui, x, w, ui.T('prog_t'), ui.T('prog_wait'), None)
        self.shown = (-1, '', '')
        self.update(force=True)

    def update(self, force=False):
        ui, fb = self.ui, self.fb
        x, w = column(ui)
        label = ui.T('p_' + self.step) if ('p_' + self.step) in S.STR['en'] else self.step
        note = self.logs[-1] if self.logs else ''
        state = (int(self.pct * 2), label, note)
        if state == self.shown and not force:
            return
        self.shown = state
        y = int(fb.h * 0.40)
        fb.rect(0, y - ui.px(10), fb.w, ui.px(150), BG)
        if note:
            fb.text(x, y + ui.px(84), fit(ui, note, ui.fs(14), w), ui.fs(14), DIM, BG)
        fb.text(x, y, label, ui.fs(22), TEXT, BG, True)
        fb.text(x + w, y + ui.px(2), '%d %%' % self.pct, ui.fs(20), SOFT, BG, False, 'r')
        by, bh = y + ui.px(52), max(ui.px(14), 6)
        fb.rrect(x, by, w, bh, 0, LINE, BG)
        fill = int(w * min(100.0, self.pct) / 100.0)
        if fill >= bh:
            fb.rrect(x, by, fill, bh, 0, ACCENT, BG)
        elif fill > 0:
            fb.rect(x, by, fill, bh, ACCENT)

    def pump(self):
        """Reads what the installer has written so far. -> True at the end of its output."""
        eof = False
        while True:
            r, _, _ = select.select([self.proc.stdout], [], [], 0)
            if not r:
                break
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                eof = True
                break
            self.buf += chunk
        while b'\n' in self.buf:
            line, self.buf = self.buf.split(b'\n', 1)
            try:
                ev = json.loads(line.decode('utf-8', 'replace'))
            except ValueError:
                self.logs.append(line.decode('utf-8', 'replace')[-200:])
                continue
            kind = ev.get('event')
            if kind == 'step':
                self.step, self.pct = ev['name'], max(self.pct, float(ev['pct']))
            elif kind == 'progress':
                self.pct = max(self.pct, float(ev['pct']))
            elif kind == 'log':
                self.logs.append(ev.get('text', ''))
            elif kind == 'done':
                self.result = ('done', ev.get('boot'))
            elif kind == 'error':
                self.result = ('error', ev.get('message', '?'))
        return eof

    def tick(self):
        eof = self.pump()
        self.update()
        if self.result:
            self.proc.wait()
            return self.result
        if eof or self.proc.poll() is not None:
            self.pump()
            if self.result:
                self.proc.wait()
                return self.result
            self.proc.wait()
            return ('error', (self.logs[-1] if self.logs else '') or 'the installer stopped (code %s)' % self.proc.returncode)
        return None

    def key(self, k):
        self.ui.con.buf = b''
        return None


# --------------------------------------------------------------------------------------------------- the wizard
class Wizard:
    ORDER = ['language', 'keyboard', 'timezone', 'disk', 'method', 'cfdisk', 'roles', 'crypt', 'stick', 'files', 'phrase', 'code', 'hostname', 'rootpw', 'userpw', 'summary', 'install']

    def __init__(self, ui):
        self.ui = ui
        d_kb, d_tz = DEFAULTS.get(ui.lang, DEFAULTS['en'])
        self.st = dict(lang=ui.lang, kb=None, tz=d_tz, disk=None, layout='wipe', encrypt=False, passphrase='', unlock='phrase', stick=None, erase=False, code='', hostname='privos',
                       root_pw='', user_pw='', assign={}, fmt={'root': True, 'esp': False, 'home': False, 'swap': True})
        self.disks, self.firmware, self.keyboards, self.msg = [], 'bios', [], ''

    # ---- helpers
    def T(self, *a):
        return self.ui.T(*a)

    def skip(self, name):
        st = self.st
        if name in ('cfdisk', 'roles'):
            return st['layout'] != 'manual'
        if name == 'crypt':
            return st['layout'] == 'manual' or not have_cryptsetup()
        if name in ('stick', 'files', 'phrase', 'code'):
            return self.skip('crypt') or not st['encrypt'] or name in {'phrase': ('stick', 'files', 'code'), 'stick': ('phrase',), 'both': ()}[st['unlock']]
        return False

    def steps_shown(self):
        return [n for n in self.ORDER if not self.skip(n) and n not in ('install',)]

    def stepno(self, name):
        shown = self.steps_shown()
        return (shown.index(name) + 1, len(shown)) if name in shown else None

    def load_system(self):
        rc, out = backend('list')
        data = json.loads(out) if rc == 0 and out.strip() else {'firmware': 'bios', 'disks': []}
        self.firmware = data['firmware']
        self.disks = [d for d in data['disks'] if not d['readonly']]
        self.keyboards = keyboards() or [('English (US)', 'us', 'us', '')]

    def disk(self):
        return next((d for d in self.disks if d['path'] == self.st['disk']), None)

    def apply_keymap(self):
        kb = self.st['kb']
        if kb:
            subprocess.run(['loadkeys', kb[1]], capture_output=True, timeout=15)

    # ---- the pages
    def p_language(self):
        ui = self.ui
        items = [dict(value=c, label=name) for c, name in LANGS]

        def moved(value, page):                              # the page itself switches language while you move
            ui.lang = value
            page.draw()
        r = ui.run(ListPage(ui, lambda: ui.T('lang_t'), lambda: ui.T('lang_s'), items, sel=[c for c, _ in LANGS].index(ui.lang),
                            step=self.stepno('language'), on_move=moved))
        if r == 'back':
            return 'cancel'
        self.st['lang'] = ui.lang = r[1]
        d_kb, d_tz = DEFAULTS.get(r[1], DEFAULTS['en'])
        if not self.st.get('kb_touched'):                      # the layout and the zone follow the language until you choose them yourself
            self.st['kb'] = next((k for k in self.keyboards if k[1] == d_kb), self.keyboards[0])
        if not self.st.get('tz_touched'):
            self.st['tz'] = d_tz
        return 'next'

    def p_keyboard(self):
        ui = self.ui
        items = [dict(value=i, label=k[0], right='%s / %s%s' % (k[1], k[2], ':' + k[3] if k[3] else '')) for i, k in enumerate(self.keyboards)]
        cur = self.keyboards.index(self.st['kb']) if self.st['kb'] in self.keyboards else 0
        r = ui.run(ListPage(ui, ui.T('kb_t'), ui.T('kb_s'), items, sel=cur, filterable=True, step=self.stepno('keyboard')))
        if r == 'back':
            return 'back'
        self.st['kb'], self.st['kb_touched'] = self.keyboards[r[1]], True
        self.apply_keymap()
        return 'next'

    def p_timezone(self):
        ui = self.ui
        zones = timezones()
        items = [dict(value=z, label=z, right=c) for z, c in zones]
        cur = next((i for i, (z, _) in enumerate(zones) if z == self.st['tz']), 0)
        r = ui.run(ListPage(ui, ui.T('tz_t'), ui.T('tz_s'), items, sel=cur, filterable=True, step=self.stepno('timezone')))
        if r == 'back':
            return 'back'
        self.st['tz'], self.st['tz_touched'] = r[1], True
        return 'next'

    def disk_items(self):
        ui = self.ui
        items = []
        for d in self.disks:
            known = ['%s%s' % (q['fstype'], ' "%s"' % q['label'] if q['label'] else '') for q in d['partitions'] if q['fstype']]
            if not d['partitions']:
                detail = ui.T('disk_empty')
            elif known:
                detail = ui.T('disk_parts', len(d['partitions']), ', '.join(known[:4]) + (', …' if len(known) > 4 else ''))
            else:
                detail = ui.T('disk_parts_nofs', len(d['partitions']))
            off = ''
            if d['live']:
                off = ui.T('disk_live')
            elif d['size'] < 10 * GIB:
                off = ui.T('disk_small', 10)
            label = '%s   %s   %s' % (d['path'], gib(d['size']), d['model'] or (d['tran'] or ''))
            items.append(dict(value=d['path'], label=label.strip(), detail=detail, off=off))
        return items

    def p_disk(self):
        ui = self.ui
        self.load_system()
        items = self.disk_items()
        first = next((i for i, it in enumerate(items) if not it['off']), 0)
        mode = ui.T('disk_mode_uefi' if self.firmware == 'uefi' else 'disk_mode_bios')
        r = ui.run(ListPage(ui, ui.T('disk_t'), ui.T('disk_s') + ' ' + mode, items, sel=first, step=self.stepno('disk'), empty=ui.T('disk_none')))
        if r == 'back':
            return 'back'
        if self.st['disk'] != r[1]:
            self.st.update(disk=r[1], assign={}, layout='wipe')
        self.st['disk'] = r[1]
        return 'next'

    def p_method(self):
        ui, d = self.ui, self.disk()
        big = max([x['size'] for x in d['free']] or [0])
        items = []
        off = ui.T('m_mounted') if d['mounted'] else ''
        items.append(dict(value='wipe', label=ui.T('m_wipe'), detail=ui.T('m_wipe_d'), off=off))
        if d['partitions']:
            free_off = ''
            if d['pttype'] not in ('gpt', None):
                free_off = ui.T('m_free_mbr')
            elif big < MIN_FREE_GIB * GIB:
                free_off = ui.T('m_free_none', MIN_FREE_GIB)
            items.insert(0, dict(value='free', label=ui.T('m_free'), detail=ui.T('m_free_d', gib(big)), off=free_off))
        items.append(dict(value='manual', label=ui.T('m_manual'), detail=ui.T('m_manual_d')))
        first = next((i for i, it in enumerate(items) if not it['off']), 0)
        r = ui.run(ListPage(ui, ui.T('method_t'), ui.T('method_s', d['path']), items, sel=first, step=self.stepno('method')))
        if r == 'back':
            return 'back'
        self.st['layout'] = r[1]
        return 'next'

    def p_cfdisk(self):
        ui, d = self.ui, self.disk()
        efi = ui.T('cfdisk_efi') if self.firmware == 'uefi' else ''
        r = ui.run(InfoPage(ui, ui.T('cfdisk_t'), ui.T('cfdisk_s', efi), ui.T('cfdisk_go'), {'enter': 'go', 'esc': 'back'}, step=self.stepno('cfdisk')))
        if r == 'back':
            return 'back'
        self.run_cfdisk(d['path'])
        return 'next'

    def run_cfdisk(self, path):
        """cfdisk needs the text console: leave graphics mode, run it, come back."""
        ui = self.ui
        ui.con.stop()
        try:
            subprocess.run([next((p for p in ('/usr/sbin/cfdisk', '/usr/bin/cfdisk') if os.path.exists(p)), 'cfdisk'), path], stdin=ui.con.fd, stdout=ui.con.fd, stderr=ui.con.fd, env={'TERM': 'linux', 'PATH': '/usr/bin:/usr/sbin'})
        finally:
            subprocess.run(['udevadm', 'settle', '--timeout=10'], capture_output=True)
            ui.con.start()
            ui.con.dirty = False
        self.load_system()

    def partitions(self):
        """Every partition that could be used: not on the installation medium, not mounted."""
        out = []
        for d in self.disks:
            if d['live']:
                continue
            for q in d['partitions']:
                if not q['mounts']:
                    out.append((d, q))
        return out

    def p_roles(self):
        ui = self.ui
        st = self.st
        sel = 0
        while True:
            page = RolesPage(ui, st['disk'], self.firmware == 'uefi', st['assign'], st['fmt'], step=self.stepno('roles'), message=self.msg, sel=sel)
            self.msg = ''
            r = ui.run(page)
            sel = page.sel
            if r == 'back':
                return 'back'
            kind, role = r
            if kind == 'next':
                return 'next'
            if kind == 'cfdisk':
                self.run_cfdisk(st['disk'])
                st['assign'] = {k: v for k, v in st['assign'].items() if v and any(q['path'] == v['path'] for _, q in self.partitions())}
                continue
            # kind == 'pick'
            items = []
            for d, q in self.partitions():
                what = '%s%s' % (q['fstype'] or '?', ' "%s"' % q['label'] if q['label'] else '')
                items.append(dict(value=q['path'], label='%s   %s' % (q['path'], gib(q['size'])), right=what, q=q, d=d))
            if not items:
                self.msg = ui.T('disk_none')
                continue
            pr = ui.run(ListPage(ui, ui.T('pick_part'), ui.T('pick_part_s', ui.T('role_' + role)), items, step=None, filterable=False))
            if pr == 'back':
                continue
            it = next(x for x in items if x['value'] == pr[1])
            q = it['q']
            st['assign'][role] = dict(path=q['path'], label='%s  %s  %s' % (q['path'], gib(q['size']), q['fstype'] or '?'), disk=it['d']['path'])
            # defaults: format what is not usable as it is; keep an EFI partition that is FAT32 and may hold other systems
            usable = {'root': q['fstype'] in ('ext4', 'ext3', 'ext2'), 'esp': q['fstype'] == 'vfat', 'home': q['fstype'] in ('ext4', 'ext3', 'ext2'), 'swap': False}
            st['fmt'][role] = (role == 'root') or (not usable[role])
            if role == 'root':
                st['disk'] = it['d']['path']
            sel = min(sel + 1, len(page.rows) - 1)                      # the cursor moves on to the next row

    def p_crypt(self):
        ui = self.ui
        ways = ['', 'phrase', 'stick', 'both']
        items = [dict(value=v, label=ui.T(k), detail=ui.T(k + '_d')) for v, k in zip(ways, ('enc_no', 'enc_yes', 'enc_stick', 'enc_both'))]
        r = ui.run(ListPage(ui, ui.T('enc_t'), ui.T('enc_s'), items, sel=ways.index(self.st['unlock'] if self.st['encrypt'] else ''), step=self.stepno('crypt')))
        if r == 'back':
            return 'back'
        self.st['encrypt'] = bool(r[1])
        self.st['unlock'] = r[1] or 'phrase'
        return 'next'

    def stick_name(self, d):
        return ('%s   %s   %s' % (d['path'], gib(d['size']), d['model'])).strip()

    def stick_items(self):
        """Every USB stick and memory card except the disk PrivOS goes to; `off` is why one cannot be the key."""
        ui, items = self.ui, []
        for d in self.disks:
            s = d.get('stick')
            if not s or d['path'] == self.st['disk']:
                continue
            why = s['why']
            off = ui.T('stick_' + why) if why in ('live', 'mounted', 'readonly', 'small', 'error') else ''
            detail = ui.T({'': 'stick_keep', 'empty': 'stick_empty'}.get(why, 'stick_erase')) + (' ' + ui.T('stick_boots') if s['boots'] and not why else '') if not off else off
            items.append(dict(value=d['path'], label=self.stick_name(d), detail=detail, off=off))
        return items

    def p_stick(self):
        ui = self.ui

        def source():
            self.load_system()
            return self.stick_items()
        r = ui.run(StickPage(ui, ui.T('stick_t'), ui.T('stick_s'), source, step=self.stepno('stick')))
        if r == 'back':
            return 'back'
        self.st['stick'] = next(d for d in self.disks if d['path'] == r[1])
        return 'next'

    def p_files(self):
        """Whether what is on the stick stays. An empty one is not asked about."""
        ui, d = self.ui, self.st['stick']
        why = d['stick']['why']
        if why == 'empty':
            self.st['erase'] = True
            return self.direction
        items = [dict(value=False, label=ui.T('sf_keep'), detail=ui.T('sf_keep_d'), off=ui.T('stick_erase') if why else ''),
                 dict(value=True, label=ui.T('sf_erase'), detail=ui.T('sf_erase_d'))]
        r = ui.run(ListPage(ui, ui.T('sf_t'), self.stick_name(d), items, sel=1 if why else 0, step=self.stepno('files')))
        if r == 'back':
            return 'back'
        self.st['erase'] = r[1]
        return 'next'

    def p_phrase(self):
        ui = self.ui
        pw = S.PasswordPage(ui, 'luks', commit=lambda a, p: self.store('passphrase', p), title=ui.T('luks_title'),
                            desc=ui.T('both_desc' if self.st['unlock'] == 'both' else 'luks_desc'), min_len=8, back=True)
        return 'next' if ui.run(pw) == 'saved' else 'back'

    def p_code(self):
        """The emergency code: shown once, and two groups of it are asked for, so that it really is on paper."""
        ui, st = self.ui, self.st
        if not st['code']:
            st['code'] = stick.new_code()
        groups = st['code'].split('-')
        while True:
            if ui.run(CodePage(ui, st['code'], step=self.stepno('code'))) == 'back':
                return 'back'
            a, b = sorted(random.SystemRandom().sample(range(len(groups)), 2))
            want = groups[a] + groups[b]
            r = ui.run(TextPage(ui, ui.T('check_t'), ui.T('check_s', a + 1, b + 1), '', lambda v: '' if re.sub(r'[\s-]', '', v.lower()) == want else ui.T('check_err'),
                                step=self.stepno('code'), maxlen=20))
            if r != 'back':
                return 'next'

    def store(self, key, value):
        self.st[key] = value
        return True

    def p_hostname(self):
        ui = self.ui

        def check(v):
            return '' if re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9-]{0,62}', v) else ui.T('host_err')
        r = ui.run(TextPage(ui, ui.T('host_t'), ui.T('host_s'), self.st['hostname'], check, step=self.stepno('hostname')))
        if r == 'back':
            return 'back'
        self.st['hostname'] = r[1]
        return 'next'

    def p_pw(self, who, key):
        ui = self.ui
        r = ui.run(S.PasswordPage(ui, who, commit=lambda a, p: self.store(key, p), back=True))
        return 'next' if r == 'saved' else 'back'

    def p_rootpw(self):
        return self.p_pw('root', 'root_pw')

    def p_userpw(self):
        return self.p_pw('user', 'user_pw')

    # ---- plan, summary, installation
    def plan(self):
        st = self.st
        kb = st['kb']
        plan = dict(disk=st['disk'], layout=st['layout'], encrypt=st['encrypt'], passphrase=st['passphrase'] if st['unlock'] != 'stick' else '', swap_mib=0,
                    hostname=st['hostname'], language=st['lang'], keymap=kb[1], kb_layout=kb[2], kb_variant=kb[3], timezone=st['tz'],
                    root_password=st['root_pw'], user_password=st['user_pw'], firmware='auto')
        if st['encrypt'] and st['unlock'] != 'phrase':
            plan.update(unlock=st['unlock'], stick={'path': st['stick']['path'], 'erase': st['erase']}, code=st['code'])
        if st['layout'] == 'manual':
            a = st['assign']
            plan['manual'] = {r: a[r]['path'] for r in ('root', 'esp', 'home', 'swap') if a.get(r)}
            plan['manual']['format'] = [r for r in ('root', 'esp', 'home', 'swap') if a.get(r) and st['fmt'].get(r)]
            plan['disk'] = a['root']['disk']
        return plan

    def summary_lines(self):
        ui, st = self.ui, self.st
        d = self.disk()
        lines = []
        if st['layout'] == 'wipe':
            lines.append((ui.T('sum_wipe', '%s (%s)' % (st['disk'], gib(d['size']))), RED, True))
            if d['partitions']:
                lines.append(('   ' + ', '.join('%s %s%s' % (os.path.basename(q['path']), q['fstype'] or '?', ' "%s"' % q['label'] if q['label'] else '') for q in d['partitions']), DIM, False))
        elif st['layout'] == 'free':
            big = max(x['size'] for x in d['free'])
            lines.append((ui.T('sum_free', st['disk'], gib(big)), TEXT, True))
        else:
            lines.append((ui.T('sum_manual', self.plan()['disk']), TEXT, True))
            for r in ('root', 'esp', 'home', 'swap'):
                p = st['assign'].get(r)
                if p:
                    erase = st['fmt'].get(r)
                    lines.append(('   %s: %s - %s' % (ui.T('role_' + r), p['path'], ui.T('sum_fmt' if erase else 'sum_keep')), RED if erase else SUB, False))
        if st['encrypt'] and not self.skip('crypt'):
            if st['unlock'] == 'phrase':
                lines.append((ui.T('sum_enc'), TEXT, False))
            else:
                name = '%s (%s%s)' % (st['stick']['path'], gib(st['stick']['size']), ', ' + st['stick']['model'] if st['stick']['model'] else '')
                if st['erase']:
                    lines.append((ui.T('sum_stick_erase', name), RED, True))
                lines.append((ui.T('sum_enc') + ' ' + ui.T('sum_' + st['unlock'], st['stick']['path'] if st['erase'] else name), TEXT, False))
        lines.append((ui.T('sum_boot', ui.T('fw_uefi' if self.firmware == 'uefi' else 'fw_bios')), TEXT, False))
        lines.append((ui.T('sum_where', st['hostname'], dict(LANGS)[st['lang']], st['kb'][0], st['tz']), TEXT, False))
        lines.append((ui.T('sum_pw'), SUB, False))
        return lines

    def p_summary(self):
        ui = self.ui
        ui.message(ui.T('checking'), SUB, 20)
        rc, out = backend('describe', '-', plan=self.plan())
        try:
            res = json.loads(out)
        except ValueError:
            res = {'error': out.strip()[-300:] or 'the installer did not answer'}
        if isinstance(res, dict) and res.get('error'):
            r = ui.run(InfoPage(ui, ui.T('err_t'), res['error'][:400], ui.T('hint_text'), {'enter': 'back', 'esc': 'back'}, color=RED))
            return 'back'
        page = InfoPage(ui, ui.T('sum_t'), ui.T('sum_s'), ui.T('hint_sum'), {'y': 'go', 'Y': 'go', 'j': 'go', 'J': 'go', 'esc': 'back'},
                        lines=self.summary_lines(), step=self.stepno('summary'))
        r = ui.run(page)
        return 'next' if r == 'go' else 'back'

    def boot_lines(self, boot):
        """The last page, for a UEFI installation: where the boot entry ended up in the firmware's boot order (read back after it was written)
        and how to pick PrivOS when the firmware starts something else anyway. `boot` = the dict of the done event; None (BIOS) -> nothing."""
        ui = self.ui
        if not boot:
            return ()
        pos = boot.get('position', 0)
        if boot.get('error') or pos < 1:
            first = (ui.T('boot_none'), AMBER, False)
        elif pos == 1:
            first = (ui.T('boot_first'), GREEN, False)
        else:
            first = (ui.T('boot_pos', pos, boot.get('count', pos)), AMBER, False)
        return (first, (ui.T('boot_how'), SUB, False))

    def p_install(self):
        ui = self.ui
        r = ui.run(ProgressPage(ui, self.plan()))
        self.st['root_pw'] = self.st['user_pw'] = self.st['passphrase'] = ''           # not needed any more
        if r[0] == 'done':
            key = ((ui.T('done_stick'), TEXT, False),) if self.st['encrypt'] and self.st['unlock'] != 'phrase' else ()
            self.result = ui.run(InfoPage(ui, ui.T('done_t'), ui.T('done_s'), ui.T('hint_done'),
                                          {'enter': 'restart', 'p': 'poweroff', 'P': 'poweroff', 'esc': 'back'}, lines=key + tuple(self.boot_lines(r[1]))))
            return 'finish'
        again = ui.run(InfoPage(ui, ui.T('err_t'), r[1][:400], ui.T('hint_err'), {'enter': 'again', 'esc': 'back'}))
        self.st['root_pw'] = self.st['user_pw'] = ''
        return 'redo' if again == 'again' else 'cancel'

    # ---- the loop
    def run(self):
        self.load_system()
        self.result = 'back'
        i, direction = 0, 1
        while 0 <= i < len(self.ORDER):
            name = self.ORDER[i]
            if self.skip(name):
                i += direction
                continue
            self.direction = 'next' if direction > 0 else 'back'          # (a page with nothing to ask goes on in the same direction)
            r = getattr(self, 'p_' + name)()
            if r == 'next':
                i, direction = i + 1, 1
            elif r == 'back':
                i, direction = i - 1, -1
            elif r == 'redo':
                i, direction = self.ORDER.index('crypt' if self.st['encrypt'] else 'rootpw'), 1       # the passwords were wiped: ask again
            elif r in ('cancel', 'finish'):
                break
        return self.result


def run(ui):
    """-> 'restart' | 'poweroff' | 'back'"""
    before = ui.lang
    result = Wizard(ui).run()
    if result == 'back':
        ui.lang = before                  # the language chosen here is for the installed system only
    return result
