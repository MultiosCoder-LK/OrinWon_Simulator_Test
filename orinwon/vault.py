import base64
import hashlib
import hmac

from cryptography.fernet import Fernet


class Vault:
    """Hashes and encrypts with the secret from .env.

    Because the hashes are keyed, a copy of the database alone isn't enough to
    guess a passcode or to test whether someone's email address is in it.
    """

    def __init__(self, secret: str) -> None:
        self._secret = secret.encode()
        self._cipher = Fernet(base64.urlsafe_b64encode(self.hash("encryption", "")))

    def hash(self, purpose: str, value: str) -> bytes:
        return hmac.digest(self._secret, f"{purpose}:{value}".encode(), hashlib.sha256)

    def encrypt(self, value: str) -> bytes:
        return self.encrypt_file(value.encode())

    def decrypt(self, value: bytes) -> str:
        return self.decrypt_file(value).decode()

    def encrypt_file(self, content: bytes) -> bytes:
        return self._cipher.encrypt(content)

    def decrypt_file(self, content: bytes) -> bytes:
        return self._cipher.decrypt(content)
