#!/bin/bash
# Packaging-26.3
# PKG: Packaging-26.3
pip3 wheel -w dist --no-cache-dir --no-build-isolation --no-deps $PWD

pip3 install --no-index --find-links dist packaging
