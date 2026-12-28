#!/bin/bash
# PKG: go1.27.5.linux-amd64
source /recipes/stage3/lib-B.sh
rm -rf /opt/go; install -d /opt; cp -a . /opt/go
/opt/go/bin/go version
