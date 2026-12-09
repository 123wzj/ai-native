import json
import logging
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import select
from sqlalchemy.orm import Session

from ai_native.db.models import Game, User, Version, now
from ai_native.runtime.package import Bundle
from ai_native.services.security import utc_iso
from ai_native.storage.s3 import ObjectStore

log = logging.getLogger(__name__)


class CatalogError(RuntimeError):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


def stable_id(label: str) -> str:
    return str(uuid5(NAMESPACE_URL, 'ai-native:' + label))


def upload_bundle(storage: ObjectStore, game_id: str, version_id: str, bundle: Bundle) -> dict:
    prefix = f'games/{game_id}/{version_id}'
    keys = {
        'manifest_key': prefix + '/manifest.json',
        'entry_key': prefix + '/index.html',
        'cover_key': prefix + '/cover.png',
    }
    storage.put(keys['entry_key'], bundle.entry, 'text/html; charset=utf-8')
    storage.put(keys['cover_key'], bundle.cover, 'image/png')
    storage.put(
        keys['manifest_key'], json.dumps(bundle.manifest, ensure_ascii=False).encode(), 'application/json'
    )
    fields = (
        'title',
        'description',
        'controls',
        'tags',
        'artifact_sha256',
        'schema_version',
        'runtime_version',
    )
    return keys | {field: bundle.manifest[field] for field in fields}


def save_draft(
    db: Session, owner: str, game_id: str, version_id: str, fields: dict, job_id: str | None = None
) -> Version:
    prior = db.get(Version, version_id)
    if prior:
        return prior
    if db.get(Game, game_id) is None:
        db.add(Game(id=game_id, owner_id=owner))
        db.flush()
    version = Version(id=version_id, game_id=game_id, generation_job_id=job_id, **fields)
    db.add(version)
    db.flush()
    return version


def owned_version(db: Session, owner: str, game_id: str, version_id: str) -> tuple[Game, Version]:
    result = db.execute(
        select(Game, Version)
        .join(Version, Version.game_id == Game.id)
        .where(
            Game.id == game_id,
            Game.owner_id == owner,
            Version.id == version_id,
        )
    ).first()
    if result is None:
        raise CatalogError(404, 'version_missing', '找不到该游戏版本')
    if result[0].visibility != 'active':
        raise CatalogError(404, 'game_hidden', '游戏已下架')
    return result[0], result[1]


def publish(db: Session, owner: str, game_id: str, version_id: str) -> Version:
    game = db.scalar(select(Game).where(Game.id == game_id, Game.owner_id == owner).with_for_update())
    version = db.get(Version, version_id)
    if not game or game.visibility != 'active' or not version or version.game_id != game.id:
        raise CatalogError(404, 'version_missing', '找不到该游戏版本')
    if game.published_version_id == version.id:
        return version
    if version.state != 'draft':
        raise CatalogError(409, 'publish_conflict', '该历史版本无法重新发布')
    version.state = 'published'
    version.published_at = now()
    game.published_version_id = version.id
    db.flush()
    log.info('published game_id=%s version_id=%s', game.id, version.id)
    return version


def current_version(db: Session, game_id: str) -> Version:
    version = db.scalar(
        select(Version)
        .join(Game, Game.published_version_id == Version.id)
        .where(
            Game.id == game_id,
            Version.game_id == Game.id,
            Game.visibility == 'active',
            Version.state == 'published',
        )
    )
    if not version:
        raise CatalogError(404, 'game_missing', '这个游戏还没有公开版本')
    return version


def cards(db: Session) -> list[dict]:
    rows = db.execute(
        select(Game, Version, User.display_name)
        .join(
            Version,
            Game.published_version_id == Version.id,
        )
        .join(User, Game.owner_id == User.id)
        .where(
            Game.visibility == 'active',
            Version.state == 'published',
            Version.game_id == Game.id,
        )
        .order_by(Version.published_at.desc(), Game.id)
        .limit(100)
    )
    return [
        {
            'game_id': game.id,
            'version_id': version.id,
            'title': (game.listing or {}).get('title', version.title),
            'cover_url': f'/api/games/{game.id}/cover',
            'author': author,
            'description': (game.listing or {}).get('description', version.description),
            'tags': (game.listing or {}).get('tags', version.tags),
            'published_at': utc_iso(version.published_at),
        }
        for game, version, author in rows
    ]
