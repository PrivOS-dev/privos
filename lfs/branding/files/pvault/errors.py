"""The exceptions pvault raises on purpose. Anything else escaping from this package is a bug."""
import errno as _errno


class PVaultError(Exception):
    """Base class of every error raised on purpose."""


class CryptoUnavailable(PVaultError):
    """No usable crypto library, or its self-test failed. Nothing is ever encrypted with a library that failed its test."""


class FormatError(PVaultError):
    """The data is not a pvault, is of a version this code does not know, or is structurally damaged."""


class IntegrityError(PVaultError):
    """Authentication failed: the data was changed or damaged, or it belongs to another key or place.

    Whatever the cause, the data is never returned.
    """


class WrongPasswordError(PVaultError):
    """No key slot opened with this password (or recovery key), or the header is damaged."""


class VaultBusyError(PVaultError):
    """Another process holds the vault (it is open for writing, or for reading while you want to write)."""


class VaultClosedError(PVaultError):
    """The vault object was closed (locked); open and unlock it again."""


class ReadOnlyError(PVaultError):
    """A change was asked of a vault that was opened read-only."""


class VaultOSError(PVaultError, OSError):
    """A file-system style error inside the vault (not found, exists, not a directory, ...). Has `.errno` like OSError."""

    def __init__(self, err, message, path=None):
        OSError.__init__(self, err, message, path) if path is not None else OSError.__init__(self, err, message)


def enoent(path):
    return VaultOSError(_errno.ENOENT, "no such file or directory", path)


def eexist(path):
    return VaultOSError(_errno.EEXIST, "already exists", path)


def enotdir(path):
    return VaultOSError(_errno.ENOTDIR, "not a directory", path)


def eisdir(path):
    return VaultOSError(_errno.EISDIR, "is a directory", path)


def enotempty(path):
    return VaultOSError(_errno.ENOTEMPTY, "directory not empty", path)


def einval(message, path=None):
    return VaultOSError(_errno.EINVAL, message, path)
