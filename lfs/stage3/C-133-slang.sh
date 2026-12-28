#!/bin/bash
source /recipes/stage3/lib-B.sh
rm -rf /opt/slang; install -d /opt/slang
tar --no-same-owner -xf /sources/slang-2026.24.2-linux-x86_64-glibc-2.28.tar.gz -C /opt/slang
/opt/slang/bin/slangc -version
