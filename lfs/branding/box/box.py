#!/usr/bin/python3 -I
"""privos-box helper: the launcher side of privos-box (apps, set, profiles, wrap-desktop).

This file never restricts anything and never starts a program. The restriction is done by /usr/bin/privos-box (C);
a launcher entry only carries a wrapped command line:   Exec=privos-box --profile browser -- zen %u
Everything here is about making that wrapper easy to see and to change:

  privos-box apps [--json]                     the launcher entries and the profile each one runs in
  privos-box set APP PROFILE|none|default      box one app (writes ~/.local/share/applications/APP.desktop),
                                               run it unboxed on purpose, or go back to what the system ships
  privos-box profiles [--json]                 the profiles that can be used
  privos-box wrap-desktop PROFILE FILE...      wrap the Exec lines of .desktop files in place (for packaging recipes)

The user's own entry is a copy of the system entry with a wrapped Exec line. The launcher reads the user's folder before
the system's, so no change to the launcher is needed. A file is touched only if this tool wrote it (X-PrivOS-Box-Managed).
"""
import json, os, re, subprocess, sys, tempfile

BIN = os.environ.get('PRIVOS_BOX_BIN') or '/usr/bin/privos-box'
NAME_RE = re.compile(r'^[a-z0-9][a-z0-9._-]{0,31}$')
ID_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$')
KEY, MANAGED = 'X-PrivOS-Box', 'X-PrivOS-Box-Managed'
GROUP_RE = re.compile(r'^\[([^\]]*)\]\s*$')

DE = {
    'unknown command: {0}': 'unbekannter Befehl: {0}',
    'no launcher entry named {0}': 'es gibt keinen Starter-Eintrag namens {0}',
    '{0} is not a profile name (lower-case letters, digits, . _ -)': '{0} ist kein Profilname (Kleinbuchstaben, Ziffern, . _ -)',
    '{0} is not a valid app id': '{0} ist keine gültige App-Kennung',
    '{0} exists and was not made by privos-box: not touched. Remove it yourself to use "privos-box set".':
        '{0} existiert und stammt nicht von privos-box: nicht angefasst. Entferne die Datei selbst, um "privos-box set" zu benutzen.',
    '{0} now runs in the box "{1}".': '{0} läuft jetzt in der Box "{1}".',
    '{0} now runs without a box (your choice).': '{0} läuft jetzt ohne Box (deine Entscheidung).',
    '{0} is back to what the system ships.': '{0} ist wieder so, wie das System es mitliefert.',
    'nothing to do: {0} already runs in the box "{1}".': 'nichts zu tun: {0} läuft schon in der Box "{1}".',
    'nothing to do: {0} runs without a box.': 'nichts zu tun: {0} läuft ohne Box.',
    'nothing to do: {0} has no setting of yours.': 'nichts zu tun: für {0} gibt es keine Einstellung von dir.',
    'the launcher entry has no Exec line': 'der Starter-Eintrag hat keine Exec-Zeile',
    'cannot wrap this Exec line automatically: {0}': 'diese Exec-Zeile lässt sich nicht automatisch umhüllen: {0}',
    'profile check failed:': 'Profilprüfung fehlgeschlagen:',
    'usage: privos-box set APP PROFILE|none|default': 'Aufruf: privos-box set APP PROFIL|none|default',
    'cannot write {0}: {1}': '{0} lässt sich nicht schreiben: {1}',
}


def tr(text, *args):
    lang = os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') or os.environ.get('LANG') or ''
    s = DE.get(text, text) if lang.startswith('de') else text
    return s.format(*args) if args else s


class Fail(Exception):
    pass


# ---- folders --------------------------------------------------------------------------------------------------------
def home():
    return os.environ.get('HOME') or os.path.expanduser('~')


def data_home():
    d = os.environ.get('XDG_DATA_HOME')
    return d if d and os.path.isabs(d) else os.path.join(home(), '.local', 'share')


def data_dirs():
    d = os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share'
    return [x for x in d.split(':') if x and os.path.isabs(x)]


def app_dirs():
    return [os.path.join(data_home(), 'applications')] + [os.path.join(d, 'applications') for d in data_dirs()]


def system_dir():
    return os.environ.get('PRIVOS_BOX_SYSTEM_DIR') or '/etc/privos/box'


def user_dir():
    d = os.environ.get('PRIVOS_BOX_USER_DIR')
    if d:
        return d
    c = os.environ.get('XDG_CONFIG_HOME')
    c = c if c and os.path.isabs(c) else os.path.join(home(), '.config')
    return os.path.join(c, 'privos', 'box')


# ---- desktop entries ------------------------------------------------------------------------------------------------
def entry_files():
    """id -> list of paths, highest priority first (user folder, then the system folders)."""
    found = {}
    for base in app_dirs():
        if not os.path.isdir(base):
            continue
        for root, dirs, files in os.walk(base):
            dirs.sort()
            for f in sorted(files):
                if not f.endswith('.desktop'):
                    continue
                rel = os.path.relpath(os.path.join(root, f), base)
                ident = rel[:-len('.desktop')].replace(os.sep, '-')
                found.setdefault(ident, []).append(os.path.join(root, f))
    return found


def read_entry(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return f.read().split('\n')


def groups(lines):
    """[(name, first_line, end_line)] for every [group] (end is exclusive)."""
    out = []
    for i, line in enumerate(lines):
        m = GROUP_RE.match(line)
        if m:
            if out:
                out[-1][2] = i
            out.append([m.group(1), i, len(lines)])
    return out


def entry_values(lines):
    vals = {}
    for name, a, b in groups(lines):
        if name != 'Desktop Entry':
            continue
        for line in lines[a + 1:b]:
            if line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            vals.setdefault(k.strip(), v.strip())
        break
    return vals


def localized(vals, key):
    lang = (os.environ.get('LC_ALL') or os.environ.get('LC_MESSAGES') or os.environ.get('LANG') or '').split('.')[0]
    for cand in (lang, lang.split('_')[0]):
        if cand and '%s[%s]' % (key, cand) in vals:
            return vals['%s[%s]' % (key, cand)]
    return vals.get(key, '')


def tokens(exec_line):
    """Words of an Exec value as (start, end, text): blanks separate, "..." quotes (backslash escapes " ` $ \\ inside)."""
    out, i, n = [], 0, len(exec_line)
    while i < n:
        while i < n and exec_line[i] in ' \t':
            i += 1
        if i >= n:
            break
        start, text, quoted = i, [], False
        while i < n and (quoted or exec_line[i] not in ' \t'):
            c = exec_line[i]
            if c == '"':
                quoted = not quoted
            elif quoted and c == '\\' and i + 1 < n:
                i += 1
                text.append(exec_line[i])
            else:
                text.append(c)
            i += 1
        if quoted:
            raise Fail(tr('cannot wrap this Exec line automatically: {0}', 'unterminated quote'))
        out.append((start, i, ''.join(text)))
    return out


def is_box(word):
    return word in ('privos-box', '/usr/bin/privos-box')


def program_index(toks):
    """index of the program word: after "env" and NAME=value words."""
    i = 0
    if toks and os.path.basename(toks[0][2]) == 'env':
        i = 1
        while i < len(toks) and re.match(r'^[A-Za-z_][A-Za-z0-9_]*=', toks[i][2]):
            i += 1
        if i < len(toks) and toks[i][2].startswith('-'):
            raise Fail(tr('cannot wrap this Exec line automatically: {0}', 'env with options'))
    return i


def box_profile(exec_line):
    """The profile names a wrapped Exec line asks for, or None."""
    try:
        toks = tokens(exec_line)
        i = program_index(toks)
    except Fail:
        return None
    if i >= len(toks) or not is_box(toks[i][2]):
        return None
    names, j = [], i + 1
    while j < len(toks) and toks[j][2] != '--':
        w = toks[j][2]
        if w == '--profile' and j + 1 < len(toks):
            names.append(toks[j + 1][2])
            j += 1
        elif w.startswith('--profile='):
            names.append(w[len('--profile='):])
        j += 1
    return ','.join(names) if names else None


def unwrap_exec(exec_line):
    toks = tokens(exec_line)
    i = program_index(toks)
    if i >= len(toks) or not is_box(toks[i][2]):
        return exec_line
    for j in range(i + 1, len(toks)):
        if toks[j][2] == '--':
            rest = exec_line[toks[j][1]:].lstrip(' \t')
            return exec_line[:toks[i][0]] + rest
    raise Fail(tr('cannot wrap this Exec line automatically: {0}', 'privos-box without --'))


def wrap_exec(exec_line, profile):
    exec_line = unwrap_exec(exec_line.strip())
    toks = tokens(exec_line)
    if not toks:
        raise Fail(tr('the launcher entry has no Exec line'))
    i = program_index(toks)
    if i >= len(toks):
        raise Fail(tr('cannot wrap this Exec line automatically: {0}', 'no program'))
    cut = toks[i][0]
    return '%sprivos-box --profile %s -- %s' % (exec_line[:cut], profile, exec_line[cut:])


def rewrite_entry(lines, profile, managed):
    """profile: a name (wrap), 'none' (unwrap, remember the choice) or None (leave Exec alone, no marker change)."""
    out = list(lines)
    wrapped_any = False
    for name, a, b in reversed(groups(out)):
        if name != 'Desktop Entry' and not name.startswith('Desktop Action '):
            continue
        for k in range(a + 1, b):
            if out[k].startswith('Exec='):
                value = out[k][len('Exec='):]
                out[k] = 'Exec=' + (wrap_exec(value, profile) if profile != 'none' else unwrap_exec(value.strip()))
                wrapped_any = True
        if name == 'Desktop Entry':
            keep = [l for l in out[a + 1:b] if not (l.startswith(KEY + '=') or l.startswith(MANAGED + '=') or l.startswith('DBusActivatable='))]
            while keep and keep[-1] == '':
                keep.pop()
            extra = ['DBusActivatable=false', '%s=%s' % (KEY, profile)]
            if managed:
                extra.append('%s=true' % MANAGED)
            out[a + 1:b] = keep + extra + ['']
    if not wrapped_any:
        raise Fail(tr('the launcher entry has no Exec line'))
    return out


def write_atomic(path, text):
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o755, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.privos-box-', suffix='.tmp', dir=d)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise Fail(tr('cannot write {0}: {1}', path, e.strerror))


def is_managed(path):
    try:
        return entry_values(read_entry(path)).get(MANAGED) == 'true'
    except OSError:
        return False


# ---- profiles -------------------------------------------------------------------------------------------------------
def profile_names():
    found = {}
    for origin, d in (('system', system_dir()), ('user', user_dir())):
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for f in names:
            if f.endswith('.conf') and NAME_RE.match(f[:-5]):
                found.setdefault(f[:-5], []).append((origin, os.path.join(d, f)))
    return found


def description(name, files):
    for _, path in files:
        try:
            with open(path, encoding='utf-8', errors='replace') as f:
                for line in f:
                    line = line.rstrip('\n')
                    if line.startswith('#'):
                        text = line.lstrip('# ').strip()
                        if text.startswith(name + ' - '):
                            text = text[len(name) + 3:]
                        return text
                    if line.strip():
                        break
        except OSError:
            pass
    return ''


def cmd_profiles(args):
    as_json = '--json' in args
    rest = [a for a in args if a != '--json']
    if rest:
        raise Fail('usage: privos-box profiles [--json]')
    rows = []
    for name, files in sorted(profile_names().items()):
        rows.append({'name': name, 'description': description(name, files), 'origin': sorted({o for o, _ in files})})
    if as_json:
        print(json.dumps(rows, ensure_ascii=False))
    else:
        for r in rows:
            print('%-16s %-8s %s' % (r['name'], '+'.join(r['origin']), r['description']))
    return 0


# ---- apps -----------------------------------------------------------------------------------------------------------
def describe(ident, paths):
    path = paths[0]
    lines = read_entry(path)
    vals = entry_values(lines)
    exec_line = vals.get('Exec', '')
    marker = vals.get(KEY)
    profile = box_profile(exec_line)               # what the Exec line really does: nothing but the wrapper restricts anything
    disabled = marker == 'none' and profile is None
    requested = marker if marker and marker != 'none' and marker != profile else None      # a key nobody applied: not in a box
    managed = vals.get(MANAGED) == 'true'
    user = os.path.dirname(path).startswith(os.path.join(data_home(), 'applications'))
    return {
        'id': ident,
        'name': localized(vals, 'Name') or ident,
        'exec': exec_line,
        'profile': profile,
        'requested': requested,
        'source': 'user-set' if managed else ('user' if user else 'system'),
        'disabled': disabled,
        'terminal': vals.get('Terminal', '').lower() == 'true',
        'hidden': vals.get('NoDisplay', '').lower() == 'true' or vals.get('Hidden', '').lower() == 'true',
        'file': path,
    }


def cmd_apps(args):
    as_json = '--json' in args
    rest = [a for a in args if a != '--json']
    if rest:
        raise Fail('usage: privos-box apps [--json]')
    rows = []
    for ident, paths in sorted(entry_files().items()):
        try:
            rows.append(describe(ident, paths))
        except (OSError, Fail):
            continue
    rows.sort(key=lambda r: (r['hidden'], r['name'].lower()))
    if as_json:
        print(json.dumps(rows, ensure_ascii=False))
    else:
        for r in rows:
            note = 'unboxed by you' if r['disabled'] else ('NOT APPLIED: asks for %s' % r['requested'] if r['requested'] else r['source'])
            print('%-32s %-14s %-14s %s' % (r['id'][:32], r['profile'] or '-', note, r['name']))
    return 0


def find_base(ident):
    """The entry that "set" copies: the highest one that is not a file of ours."""
    for path in entry_files().get(ident, []):
        if not is_managed(path):
            return path
    return None


def check_profile(name):
    if not NAME_RE.match(name):
        raise Fail(tr('{0} is not a profile name (lower-case letters, digits, . _ -)', name))
    r = subprocess.run([BIN, 'check', name], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise Fail(tr('profile check failed:') + '\n' + (r.stderr or r.stdout).strip())


def cmd_set(args):
    if len(args) != 2:
        raise Fail(tr('usage: privos-box set APP PROFILE|none|default'))
    ident, what = args
    ident = ident[:-8] if ident.endswith('.desktop') else ident
    if not ID_RE.match(ident):
        raise Fail(tr('{0} is not a valid app id', ident))
    mine = os.path.join(data_home(), 'applications', ident + '.desktop')
    has_mine = os.path.lexists(mine)
    if has_mine and not is_managed(mine):
        raise Fail(tr('{0} exists and was not made by privos-box: not touched. Remove it yourself to use "privos-box set".', mine))
    if what == 'default':
        if not has_mine:
            print(tr('nothing to do: {0} has no setting of yours.', ident))
            return 0
        os.unlink(mine)
        print(tr('{0} is back to what the system ships.', ident))
        return 0
    base = find_base(ident)
    if not base:
        raise Fail(tr('no launcher entry named {0}', ident))
    vals = entry_values(read_entry(base))
    current = box_profile(vals.get('Exec', ''))
    if what == 'none':
        if current is None and not has_mine:
            print(tr('nothing to do: {0} runs without a box.', ident))
            return 0
    else:
        check_profile(what)
        if current == what and not has_mine:
            print(tr('nothing to do: {0} already runs in the box "{1}".', ident, what))
            return 0
    text = '\n'.join(rewrite_entry(read_entry(base), what, True))
    text = text.replace('[Desktop Entry]\n', '[Desktop Entry]\n# Written by "privos-box set"; "privos-box set %s default" removes this file.\n' % ident, 1)
    write_atomic(mine, text if text.endswith('\n') else text + '\n')
    if what == 'none':
        print(tr('{0} now runs without a box (your choice).', ident))
    else:
        print(tr('{0} now runs in the box "{1}".', ident, what))
    return 0


def cmd_wrap_desktop(args):
    if len(args) < 2:
        raise Fail('usage: privos-box wrap-desktop PROFILE FILE...')
    profile, files = args[0], args[1:]
    check_profile(profile)
    for path in files:
        if not os.path.isfile(path) or os.path.islink(path):
            raise Fail('%s: not a regular file' % path)
        text = '\n'.join(rewrite_entry(read_entry(path), profile, False))
        write_atomic(path, text if text.endswith('\n') else text + '\n')
        print('%s: Exec wrapped for the box "%s"' % (path, profile))
    return 0


COMMANDS = {'apps': cmd_apps, 'set': cmd_set, 'profiles': cmd_profiles, 'wrap-desktop': cmd_wrap_desktop}


def main(argv):
    if len(argv) < 2 or argv[1] in ('-h', '--help'):
        print(__doc__.strip())
        return 0 if len(argv) >= 2 else 2
    fn = COMMANDS.get(argv[1])
    if not fn:
        print('privos-box: ' + tr('unknown command: {0}', argv[1]), file=sys.stderr)
        return 2
    try:
        return fn(argv[2:])
    except Fail as e:
        print('privos-box: %s' % e, file=sys.stderr)
        return 1
    except BrokenPipeError:
        return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
