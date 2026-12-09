from datetime import timedelta
import hashlib
import hmac
import secrets

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_native.db.models import Activity, MaintainerInvite, now
from ai_native.services.security import sha256


def audit(db: Session, action: str, *, actor: str | None = None, request: str | None = None,
          job: str | None = None, version: str | None = None, play: str | None = None,
          data: dict | None = None) -> None:
    db.add(Activity(action=action, actor_id=actor, request_id=request, job_id=job, version_id=version,
                    play_id=play, data=data or {}))


def fingerprint(secret: str, content: bytes) -> str:
    return hmac.new(secret.encode(), content, hashlib.sha256).hexdigest()


def make_invite(db: Session, email: str) -> str:
    token = secrets.token_urlsafe(32)
    db.add(MaintainerInvite(digest=sha256(token.encode()), email=email, expires_at=now() + timedelta(hours=2)))
    return token


def use_invite(db: Session, email: str, token: str) -> bool:
    row = db.scalar(select(MaintainerInvite).where(MaintainerInvite.digest == sha256(token.encode()),
                                                  MaintainerInvite.email == email,
                                                  MaintainerInvite.expires_at > now(),
                                                  MaintainerInvite.used_at.is_(None)).with_for_update())
    if row is None:
        return False
    row.used_at = now()
    return True
