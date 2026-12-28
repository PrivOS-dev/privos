#!/usr/bin/python3 -I
"""privos role (runs as root): which desktop the start screen has started: "desktop", or "gateway", the one with the Tor control centre
(circuits, bridges, a new identity). Both have the same firewall. The Private session counts as "desktop".

    role start gateway | desktop
    role status                     prints it, or none

Exit status of "start gateway": 2 when this VM sits behind a Tor gateway VM (Tor runs there, not here)."""
import os, sys

RUN = '/run/privos'


def read(name):
    try:
        with open(os.path.join(RUN, name)) as f:
            return f.read().strip()
    except OSError:
        return ''


def main(argv):
    if argv == ['status']:
        print(read('role') or 'none')
        return 0
    if argv not in (['start', 'gateway'], ['start', 'desktop']):
        print(__doc__)
        return 1
    if argv[1] == 'gateway' and read('mode') != 'standalone':
        print('this VM sits behind a Tor gateway VM: Tor runs there')
        return 2
    with open(RUN + '/role.new', 'w') as f:
        f.write(argv[1] + '\n')
        os.fchmod(f.fileno(), 0o644)
    os.replace(RUN + '/role.new', RUN + '/role')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
