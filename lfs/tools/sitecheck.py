#!/usr/bin/env python3
"""The check of the website as a test of the suite (host only, no VM): builds site/ three times into a temporary folder and looks at the
result. All the work is done by site/build.py check; see site/README.md for what it looks at.

    python3 -I tools/sitecheck.py"""
import os
import subprocess
import sys

SITE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'site', 'build.py')
if not os.path.isfile(SITE):
    print('sitecheck: there is no site/ folder next to lfs/: nothing to check')
    sys.exit(0)
sys.exit(subprocess.run([sys.executable, '-I', '-B', SITE, 'check']).returncode)
