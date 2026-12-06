"""Credential encryption: confidentiality, integrity, key rotation, and clear key errors."""

import pytest
from cryptography.fernet import Fernet

from bughunter_db.crypto import CredentialCipher, DecryptionError, InvalidKeyError

KEY_A = Fernet.generate_key().decode()
KEY_B = Fernet.generate_key().decode()


def test_round_trip() -> None:
    cipher = CredentialCipher(KEY_A)
    assert cipher.decrypt(cipher.encrypt("hunter2 ünïcode")) == "hunter2 ünïcode"


def test_ciphertext_hides_the_plaintext_and_is_never_repeated() -> None:
    cipher = CredentialCipher(KEY_A)
    a, b = cipher.encrypt("secret-password"), cipher.encrypt("secret-password")
    assert b"secret-password" not in a
    assert a != b  # random IV per encryption


def test_another_key_cannot_decrypt() -> None:
    with pytest.raises(DecryptionError):
        CredentialCipher(KEY_B).decrypt(CredentialCipher(KEY_A).encrypt("x"))


def test_altered_ciphertext_is_rejected() -> None:
    cipher = CredentialCipher(KEY_A)
    token = bytearray(cipher.encrypt("secret"))
    token[len(token) // 2] ^= 1
    with pytest.raises(DecryptionError):
        cipher.decrypt(bytes(token))


def test_key_rotation() -> None:
    old = CredentialCipher(KEY_A).encrypt("secret")
    both = CredentialCipher(f"{KEY_B}, {KEY_A}")  # new key first, old still readable
    assert both.decrypt(old) == "secret"
    rotated = both.rotate(old)
    assert CredentialCipher(KEY_B).decrypt(rotated) == "secret"  # old key can now go
    with pytest.raises(DecryptionError):
        CredentialCipher(KEY_A).decrypt(rotated)


def test_rotating_garbage_is_a_decryption_error() -> None:
    with pytest.raises(DecryptionError):
        CredentialCipher(KEY_A).rotate(b"garbage")


@pytest.mark.parametrize("keys", ["", " , ", "not-a-key", f"{KEY_A},short"])
def test_bad_keys_are_refused_without_revealing_them(keys: str) -> None:
    with pytest.raises(InvalidKeyError, match="CREDENTIALS_KEY") as exc:
        CredentialCipher(keys)
    assert KEY_A not in str(exc.value)
    assert "Fernet.generate_key" in str(exc.value)
