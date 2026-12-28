#!/usr/bin/env python3
"""German texts of the shell: every I18n.tr("...") in branding/shell/*.qml (and tr("...") in its *.js) must have an entry in the German table of I18n.qml
(English is the text itself). Lists the missing ones with file and line, and the entries of the table that no file uses any more.

    python3 -I tools/i18ncheck.py          exit status 1 when a text has no German translation"""
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
SHELL = os.path.normpath(os.path.join(HERE, '..', 'branding', 'shell'))
STR = r'"((?:[^"\\]|\\.)*)"'
# words that are the same in German: no table entry needed
SAME = {'Status', 'Tor', 'Test', 'System', 'Kernel', 'Normal', 'Terminal', 'Terminal (kitty)', 'Screenshot', 'Screenshots'}


def unescape(s):
    try:
        return json.loads('"%s"' % s)
    except ValueError:
        return s


def main():
    table = {}
    for m in re.finditer(r'^\s*' + STR + r'\s*:\s*' + STR + r'\s*,?\s*$', open(os.path.join(SHELL, 'I18n.qml'), encoding='utf-8').read(), re.M):
        table[unescape(m.group(1))] = unescape(m.group(2))
    used, missing = {}, []
    for name in sorted(os.listdir(SHELL)):
        if not name.endswith(('.qml', '.js')) or name == 'I18n.qml':
            continue
        for n, line in enumerate(open(os.path.join(SHELL, name), encoding='utf-8'), 1):
            for m in re.finditer((r'I18n\.tr\(\s*' if name.endswith('.qml') else r'\btr\(\s*') + STR + r'\s*\)', line):
                text = unescape(m.group(1))
                used.setdefault(text, (name, n))
                if text not in table and text not in SAME:
                    missing.append((name, n, text))
    for name, n, text in missing:
        print('missing German text: %s:%d  %s' % (name, n, text[:90]))
    unused = [t for t in table if t not in used]
    for t in unused:
        print('unused table entry: %s' % t[:90])
    print('i18ncheck: %d texts in the shell, %d in the table, %d missing, %d unused' % (len(used), len(table), len(missing), len(unused)))
    return 1 if missing else 0


if __name__ == '__main__':
    sys.exit(main())
