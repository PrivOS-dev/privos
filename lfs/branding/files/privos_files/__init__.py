"""PrivOS Files: the helper behind the Files window of the shell (branding/shell/Files*.qml).

The window draws; this program does everything that touches files. It talks JSON lines on stdin and stdout (see backend.py) and it is
the only place that ever holds the key of the vault: locking the vault ends the process. No network code, nothing is logged.
"""
PROTOCOL = 1
VERSION = "0.1.0"
NAME = "PrivOS Files"
