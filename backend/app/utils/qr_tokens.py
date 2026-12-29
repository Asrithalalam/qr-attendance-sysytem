import hashlib
import secrets


def generate_raw_qr_token() -> str:
    """Generate a cryptographically secure URL-safe QR token (256 bits entropy)."""
    return secrets.token_urlsafe(32)


def hash_qr_token(raw_token: str) -> str:
    """Return the lowercase 64-character SHA-256 hex digest of a raw QR token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
