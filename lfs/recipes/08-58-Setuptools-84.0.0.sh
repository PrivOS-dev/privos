#!/bin/bash
# Setuptools-84.0.0
# PKG: Setuptools-84.0.0
pip3 wheel -w dist --no-cache-dir --no-build-isolation --no-deps $PWD

pip3 install --no-index --find-links dist setuptools
