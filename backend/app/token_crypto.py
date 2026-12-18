"""Encryption of the stored GitHub access token (Fernet / AES). Shared by the sign-in flow and the repository code."""
import base64
import hashlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


def _fernet() -> Fernet:
    if settings.TOKEN_ENCRYPTION_KEY:
        return Fernet(settings.TOKEN_ENCRYPTION_KEY.encode())
    # No dedicated key: derive one from JWT_SECRET (so a leaked database alone does not reveal the tokens).
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"repolens-token-key:" + settings.JWT_SECRET.encode()).digest()))


def encrypt_token(token: str) -> str:
    return _fernet().encrypt(token.encode()).decode()


def decrypt_token(value: Optional[str]) -> Optional[str]:
    """Return the plain token, or None if it is missing or can no longer be decrypted (e.g. the secret changed)."""
    if not value:
        return None
    try:
        return _fernet().decrypt(value.encode()).decode()
    except (InvalidToken, ValueError):
        return None
