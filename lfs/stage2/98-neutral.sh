#!/bin/bash
# Last step of `./stage2.sh config`: nothing in the image may say which PC built it. All the work is in neutral.py (read its header).
# stage2.sh passes BUILD_PC_NAME and BUILD_PC_KERNEL (name and kernel release of the PC that runs it) for this one step only.
set -euo pipefail
python3 -I /recipes/stage2/neutral.py /
