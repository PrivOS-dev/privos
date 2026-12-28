#!/usr/bin/env python3
"""Checks a resolved kernel .config against the PrivOS kernel fragments.

    python3 -I kcheck.py CONFIG REQUIRED.txt FRAGMENT [FRAGMENT ...]

* REQUIRED.txt (kernel-required.txt): lines CONFIG_X=y|m|n. A line that does not hold is an ERROR (exit 1): the boot
  chain, the hardening or the drivers a feature stands on would be missing.
* FRAGMENT: every CONFIG_X=value line in it should hold in the final .config. Kconfig silently drops a request when the
  option does not exist in this kernel version or a dependency is not met; each such line is a WARNING (listed, exit 0).

Why: a typo or a renamed option in a 600-line fragment would otherwise only show up as "the touchpad does not work" on
somebody's laptop."""
import re
import sys


def read_config(path):
    cfg = {}
    for line in open(path, encoding='utf-8', errors='replace'):
        m = re.match(r'^(CONFIG_[A-Za-z0-9_]+)=(.*)$', line.rstrip('\n'))
        if m:
            cfg[m.group(1)] = m.group(2).strip('"')
            continue
        m = re.match(r'^# (CONFIG_[A-Za-z0-9_]+) is not set$', line.rstrip('\n'))
        if m:
            cfg[m.group(1)] = 'n'
    return cfg


def wanted(path):
    out = []
    for line in open(path, encoding='utf-8'):
        m = re.match(r'^(CONFIG_[A-Za-z0-9_]+)=(\S+)\s*$', line)
        if m:
            out.append((m.group(1), m.group(2).strip('"')))
    return out


def main():
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    cfg = read_config(sys.argv[1])
    errors = []
    for sym, val in wanted(sys.argv[2]):
        have = cfg.get(sym, 'n')            # an option that is not in the file at all is "not set"
        if have != val:
            errors.append('%s: wanted %s, got %s' % (sym, val, have if sym in cfg else 'nothing (option unknown or dropped)'))
    warnings = []
    for frag in sys.argv[3:]:
        for sym, val in wanted(frag):
            have = cfg.get(sym, 'n')
            if have != val:
                warnings.append('%s=%s -> %s  (%s)' % (sym, val, have if sym in cfg else 'not in .config', frag.rsplit('/', 1)[-1]))
    for w in warnings:
        print('kcheck: warning: ' + w)
    for e in errors:
        print('kcheck: ERROR: ' + e)
    print('kcheck: %d required option(s) wrong, %d fragment line(s) did not take effect' % (len(errors), len(warnings)))
    return 1 if errors else 0


sys.exit(main())
