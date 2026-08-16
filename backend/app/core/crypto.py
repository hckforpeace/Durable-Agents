from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet

from app.core.config import settings


# MultiFernet rather than Fernet so rotating a key is a config change plus a backfill: the new key
# goes first and encrypts, every older key still decrypts. There is no default key anywhere — a
# committed default is not a key — so this fails loudly the first time it is used unconfigured.
@lru_cache
def _fernet() -> MultiFernet:
    keys = [k.strip() for k in settings.token_encryption_keys.split(",") if k.strip()]
    if not keys:
        raise RuntimeError("TOKEN_ENCRYPTION_KEYS is not configured")
    return MultiFernet([Fernet(k) for k in keys])


def encrypt(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode()).decode()
