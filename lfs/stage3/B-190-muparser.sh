#!/bin/bash
# PKG: muparser-2.3.5
source /recipes/stage3/lib-B.sh
cm -DBUILD_SHARED_LIBS=ON -DENABLE_SAMPLES=OFF -DENABLE_OPENMP=OFF
