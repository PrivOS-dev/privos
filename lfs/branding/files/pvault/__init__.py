"""pvault: an encrypted folder format built from standard parts (AES-256-GCM, Argon2id, HKDF-SHA-256). See FORMAT.md and DESIGN.md."""
from .errors import (CryptoUnavailable, FormatError, IntegrityError, PVaultError, ReadOnlyError, VaultBusyError, VaultClosedError,
                     VaultOSError, WrongPasswordError)
from .keys import DEFAULT_KDF, MIN_KDF, KdfParams, format_recovery_key, parse_recovery_key, suggest_kdf
from .vault import FileWriter, StagedWriter, Stat, Vault, read_header_info, split_path

__version__ = "0.1.0"
FORMAT_VERSION = 1

__all__ = ["Vault", "FileWriter", "StagedWriter", "Stat", "KdfParams", "DEFAULT_KDF", "MIN_KDF", "suggest_kdf", "read_header_info", "split_path",
           "format_recovery_key", "parse_recovery_key", "PVaultError", "CryptoUnavailable", "FormatError", "IntegrityError",
           "WrongPasswordError", "VaultBusyError", "VaultClosedError", "ReadOnlyError", "VaultOSError", "__version__", "FORMAT_VERSION"]
