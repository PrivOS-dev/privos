#!/bin/bash
# Flit-Core-4.0.2
# PKG: flit_core-4.0.2
pip3 wheel -w dist --no-cache-dir --no-build-isolation --no-deps $PWD

pip3 install --no-index --find-links dist flit_core
