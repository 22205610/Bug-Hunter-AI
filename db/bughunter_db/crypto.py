"""Encryption of stored site credentials (FR-5, NFR-8), shared by the API, which encrypts,
and the worker, which decrypts for a run.

Fernet: AES-128-CBC with an HMAC-SHA256 tag, so ciphertext cannot be read or altered without
the key. ``CREDENTIALS_KEY`` holds one or more comma-separated keys. The first encrypts and
all decrypt, so a key is rotated by putting a new key first, re-encrypting
(:meth:`CredentialCipher.rotate`), then removing the old key.
"""

from cryptography.fernet import Fernet, InvalidToken, MultiFernet


class InvalidKeyError(ValueError):
    """``CREDENTIALS_KEY`` is missing or not a list of Fernet keys."""


class DecryptionError(Exception):
    """The ciphertext was made with an unknown key or has been altered."""


GENERATE_HINT = (
    "generate one with: python -c "
    "'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'"
)


def parse_keys(keys: str) -> list[Fernet]:
    parts = [k.strip() for k in keys.split(",") if k.strip()]
    if not parts:
        raise InvalidKeyError(f"CREDENTIALS_KEY is empty; {GENERATE_HINT}")
    fernets = []
    for i, part in enumerate(parts, start=1):
        try:
            fernets.append(Fernet(part.encode()))
        except (ValueError, TypeError) as exc:
            # The message never contains the key itself.
            raise InvalidKeyError(
                f"CREDENTIALS_KEY key {i} is not a valid Fernet key (32 url-safe base64 "
                f"bytes); {GENERATE_HINT}"
            ) from exc
    return fernets


class CredentialCipher:
    def __init__(self, keys: str) -> None:
        self._fernet = MultiFernet(parse_keys(keys))

    def encrypt(self, plaintext: str) -> bytes:
        return self._fernet.encrypt(plaintext.encode())

    def decrypt(self, ciphertext: bytes) -> str:
        try:
            return self._fernet.decrypt(ciphertext).decode()
        except InvalidToken as exc:
            raise DecryptionError("stored credentials cannot be decrypted with the key") from exc

    def rotate(self, ciphertext: bytes) -> bytes:
        """Re-encrypt with the first key (after a new key was put first)."""
        try:
            return self._fernet.rotate(ciphertext)
        except InvalidToken as exc:
            raise DecryptionError("stored credentials cannot be decrypted with the key") from exc
