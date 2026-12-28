#!/bin/bash
# Creating the /etc/shells File
# PKG: 
cat > /etc/shells << "EOF"
# Begin /etc/shells

/bin/sh
/bin/bash

# End /etc/shells
EOF
