#!/bin/bash
# Wheel-0.48.0
# PKG: Wheel-0.48.0
pip3 wheel -w dist --no-cache-dir --no-build-isolation --no-deps $PWD

pip3 install --no-index --find-links dist wheel
