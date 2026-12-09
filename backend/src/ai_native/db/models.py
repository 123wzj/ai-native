from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return str(uuid4())


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = 'users'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email_normalized: Mapped[str] = mapped_column(String(254), unique=True)
    display_name: Mapped[str] = mapped_column(String(100))
    role: Mapped[str] = mapped_column(String(16), default='creator', server_default='creator')
    password_hash: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class SessionToken(Base):
    __tablename__ = 'sessions'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Asset(Base):
    __tablename__ = 'assets'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    object_key: Mapped[str] = mapped_column(String(254), unique=True)
    mime_type: Mapped[str] = mapped_column(String(30))
    byte_size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Job(Base):
    __tablename__ = 'generation_jobs'
    __table_args__ = (
        CheckConstraint("status IN ('pending', 'running', 'succeeded', 'failed')", name='ck_job_status'),
        Index('ix_job_claim', 'status', 'lease_until', 'created_at'),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    retry_of: Mapped[str | None] = mapped_column(String(36), unique=True)
    prompt: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default='pending')
    current_step: Mapped[str | None] = mapped_column(String(16))
    failure_code: Mapped[str | None] = mapped_column(String(40))
    failure_summary: Mapped[str | None] = mapped_column(String(240))
    lease_epoch: Mapped[int] = mapped_column(Integer, default=0)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now, onupdate=now)


class JobAsset(Base):
    __tablename__ = 'generation_job_assets'
    __table_args__ = (UniqueConstraint('job_id', 'position', name='uq_job_asset_position'),)
    job_id: Mapped[str] = mapped_column(ForeignKey('generation_jobs.id'), primary_key=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey('assets.id'), primary_key=True)
    position: Mapped[int] = mapped_column(Integer)


class JobStep(Base):
    __tablename__ = 'job_steps'
    job_id: Mapped[str] = mapped_column(ForeignKey('generation_jobs.id'), primary_key=True)
    stage: Mapped[str] = mapped_column(String(16), primary_key=True)
    attempt: Mapped[int] = mapped_column(Integer, primary_key=True)
    state: Mapped[str] = mapped_column(String(16))
    summary: Mapped[str] = mapped_column(String(240))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class Game(Base):
    __tablename__ = 'games'
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    visibility: Mapped[str] = mapped_column(String(16), default='active', server_default='active')
    content_hold: Mapped[str | None] = mapped_column(String(32))
    package_hold_version_id: Mapped[str | None] = mapped_column(String(36))
    listing: Mapped[dict | None] = mapped_column(JSON)
    published_version_id: Mapped[str | None] = mapped_column(
        ForeignKey('game_versions.id', use_alter=True, name='fk_game_current_version'), unique=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Version(Base):
    __tablename__ = 'game_versions'
    __table_args__ = (CheckConstraint("state IN ('draft', 'published')", name='ck_version_state'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    game_id: Mapped[str] = mapped_column(ForeignKey('games.id'), index=True)
    generation_job_id: Mapped[str | None] = mapped_column(ForeignKey('generation_jobs.id'), unique=True)
    manifest_key: Mapped[str] = mapped_column(String(254))
    entry_key: Mapped[str] = mapped_column(String(254))
    cover_key: Mapped[str] = mapped_column(String(254))
    artifact_sha256: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    runtime_version: Mapped[int] = mapped_column(Integer, default=1)
    title: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(String(280))
    tags: Mapped[list[str]] = mapped_column(JSON)
    controls: Mapped[str] = mapped_column(String(240))
    state: Mapped[str] = mapped_column(String(16), default='draft')
    published_at: Mapped[datetime | None] = mapped_column(DateTime)


class RuntimeIncident(Base):
    __tablename__ = 'runtime_incidents'
    __table_args__ = (UniqueConstraint('play_session_id', 'event_id', name='uq_play_event'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    event_id: Mapped[str] = mapped_column(String(36))
    play_session_id: Mapped[str] = mapped_column(String(36))
    game_version_id: Mapped[str] = mapped_column(ForeignKey('game_versions.id'), index=True)
    stage: Mapped[str] = mapped_column(String(16))
    error_code: Mapped[str] = mapped_column(String(32))
    summary: Mapped[str] = mapped_column(String(240))
    replay_context_key: Mapped[str | None] = mapped_column(String(254))
    replay_status: Mapped[str | None] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class MaintainerInvite(Base):
    __tablename__ = 'maintainer_invites'
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(254))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime)


class Activity(Base):
    __tablename__ = 'activity_events'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action: Mapped[str] = mapped_column(String(32))
    actor_id: Mapped[str | None] = mapped_column(String(36))
    request_id: Mapped[str | None] = mapped_column(String(36))
    job_id: Mapped[str | None] = mapped_column(String(36), index=True)
    version_id: Mapped[str | None] = mapped_column(String(36), index=True)
    play_id: Mapped[str | None] = mapped_column(String(36), index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now, index=True)
