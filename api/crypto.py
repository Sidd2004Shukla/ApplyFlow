from cryptography.fernet import Fernet, InvalidToken

from config import get_settings


def _get_fernet(secret: str | None = None) -> Fernet:
    key = secret if secret is not None else get_settings().key_encryption_secret
    if not key:
        raise RuntimeError("Missing KEY_ENCRYPTION_SECRET environment variable")
    return Fernet(key.encode("utf-8"))


def encrypt_secret(plain_text: str, secret: str | None = None) -> str:
    cleaned = plain_text.strip()
    if not cleaned:
        raise ValueError("Secret value must not be empty")
    return _get_fernet(secret).encrypt(cleaned.encode("utf-8")).decode("utf-8")


def decrypt_secret(encrypted_text: str, secret: str | None = None) -> str:
    if not encrypted_text:
        raise ValueError("Encrypted value must not be empty")
    try:
        return _get_fernet(secret).decrypt(encrypted_text.encode("utf-8")).decode("utf-8")
    except InvalidToken as exc:
        raise ValueError("Failed to decrypt secret: invalid token or encryption key") from exc


def mask_key(plain_key: str) -> str:
    cleaned = plain_key.strip()
    if len(cleaned) <= 8:
        return "****"
    return f"{cleaned[:4]}...{cleaned[-4:]}"
