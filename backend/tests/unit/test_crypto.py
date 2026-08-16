import pytest
from cryptography.fernet import Fernet, InvalidToken

from app.core import crypto


@pytest.fixture(autouse=True)
def _clear_key_cache():
    crypto._fernet.cache_clear()
    yield
    crypto._fernet.cache_clear()


def _set_keys(monkeypatch, *keys: str):
    monkeypatch.setattr(crypto.settings, "token_encryption_keys", ",".join(keys))


def test_round_trip(monkeypatch):
    _set_keys(monkeypatch, Fernet.generate_key().decode())
    assert crypto.decrypt(crypto.encrypt("1//refresh-token")) == "1//refresh-token"


def test_ciphertext_is_not_the_plaintext(monkeypatch):
    _set_keys(monkeypatch, Fernet.generate_key().decode())
    assert "1//refresh-token" not in crypto.encrypt("1//refresh-token")


def test_tampered_ciphertext_is_rejected(monkeypatch):
    _set_keys(monkeypatch, Fernet.generate_key().decode())
    ciphertext = crypto.encrypt("1//refresh-token")
    tampered = ciphertext[:-4] + ("aaaa" if ciphertext[-4:] != "aaaa" else "bbbb")
    with pytest.raises(InvalidToken):
        crypto.decrypt(tampered)


def test_a_rotated_key_still_decrypts_old_ciphertext(monkeypatch):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    _set_keys(monkeypatch, old)
    ciphertext = crypto.encrypt("1//refresh-token")

    crypto._fernet.cache_clear()
    _set_keys(monkeypatch, new, old)
    assert crypto.decrypt(ciphertext) == "1//refresh-token"


def test_a_retired_key_no_longer_decrypts(monkeypatch):
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    _set_keys(monkeypatch, old)
    ciphertext = crypto.encrypt("1//refresh-token")

    crypto._fernet.cache_clear()
    _set_keys(monkeypatch, new)
    with pytest.raises(InvalidToken):
        crypto.decrypt(ciphertext)


def test_missing_key_fails_loudly(monkeypatch):
    _set_keys(monkeypatch)
    with pytest.raises(RuntimeError, match="TOKEN_ENCRYPTION_KEYS"):
        crypto.encrypt("1//refresh-token")
