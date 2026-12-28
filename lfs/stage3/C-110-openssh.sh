#!/bin/bash
# PKG: openssh-10.6p2
source /recipes/stage3/lib-B.sh
./configure --prefix=/usr --sysconfdir=/etc/ssh --localstatedir=/var --with-privsep-path=/var/empty \
            --with-pid-dir=/run --without-pam --with-default-path=/usr/bin \
            --with-superuser-path=/usr/sbin:/usr/bin --disable-strip
make -j"$J"
# plain "make install" would generate host keys INSIDE the image: every VM has to make its own (first boot)
make install-nokeys
install -v -m700 -d /var/empty
rm -f /etc/ssh/ssh_host_*
ssh -V
