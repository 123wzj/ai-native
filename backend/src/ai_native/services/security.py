import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import UTC, datetime

EMAIL = re.compile(r'[^\s@]+@[^\s@]+\.[^\s@]+')


def password_hash(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f'{salt.hex()}:{derive_password(password, salt).hex()}'


def derive_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=16384, r=8, p=1, dklen=32)


def verify_password(password: str, stored: str) -> bool:
    salt, digest = stored.split(':', 1)
    return hmac.compare_digest(derive_password(password, bytes.fromhex(salt)).hex(), digest)


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def issue(key: str, purpose: str, claims: dict, lifetime: int = 1200) -> str:
    payload = b64(json.dumps({**claims, 'use': purpose, 'exp': int(time.time()) + lifetime}).encode())
    signature = b64(hmac.digest(key.encode(), payload.encode(), 'sha256'))
    return f'{payload}.{signature}'


def read_token(key: str, purpose: str, token: str) -> dict | None:
    if not isinstance(token, str) or len(token) > 2048:
        return None
    try:
        payload, signature = token.split('.', 1)
        expected = b64(hmac.digest(key.encode(), payload.encode(), 'sha256'))
        if not hmac.compare_digest(signature, expected):
            return None
        data = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        if data['use'] != purpose or data['exp'] <= time.time():
            return None
    except (ValueError, TypeError, KeyError, UnicodeError):
        return None
    return data


def utc_iso(value: datetime | None) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if value else None


def redact_summary(summary: str) -> str:
    return re.sub(r'(?i)https?://\S+|bearer\s+\S+|[^\s@]+@[^\s@]+|[A-Za-z0-9_./+-]{24,}',
                  '[redacted]', ' '.join(summary.split()))[:240]
