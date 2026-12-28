#!/bin/bash
# MarkupSafe-3.0.3
# PKG: MarkupSafe-3.0.3
pip3 wheel -w dist --no-cache-dir --no-build-isolation --no-deps $PWD

pip3 install --no-index --find-links dist Markupsafe
