from io import BytesIO
from uuid import UUID
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Request, Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from ai_native.config import Settings
from ai_native.db.models import Activity, Game, Job, JobAsset, RuntimeIncident, User, Version
from ai_native.runtime.package import COVER_LIMIT, ENTRY_LIMIT, PackageError, load_bundle
from ai_native.services import jobs
from ai_native.services.audit import audit
from ai_native.services.catalog import CatalogError
from ai_native.services.security import sha256, utc_iso
from ai_native.storage.s3 import ObjectStore, StorageError


class Moderation(BaseModel):
    action: Literal['quarantine', 'restore', 'archive']
    reason: Literal['unsafe_content', 'invalid_bundle', 'manual_review', 'catalog_refresh', 'verified']


class ContentDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['quarantine', 'restore']
    reason: Literal['unsafe_content', 'manual_review', 'verified']


class PackageDecision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['quarantine', 'restore']


class Listing(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=280)
    tags: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]] = Field(
        min_length=1, max_length=5,
    )


def inspect_version(storage: ObjectStore, version: Version) -> dict:
    prefix = f'games/{version.game_id}/{version.id}/'
    paths = {'index.html': version.entry_key, 'manifest.json': version.manifest_key, 'cover.png': version.cover_key}
    if any(key != prefix + name for name, key in paths.items()):
        return {'state': 'invalid_key', 'objects': paths}
    try:
        entry = storage.get(version.entry_key, ENTRY_LIMIT)
        cover = storage.get(version.cover_key, COVER_LIMIT)
        manifest = storage.get(version.manifest_key, 32768)
        bundle = load_bundle(entry, cover, manifest)
        with Image.open(BytesIO(cover), formats=('PNG',)) as image:
            if max(image.size) > 1920:
                raise PackageError('封面尺寸超限')
            image.verify()
        if any(bundle.manifest[field] != getattr(version, field) for field in
               ('title', 'description', 'controls', 'tags', 'artifact_sha256', 'schema_version', 'runtime_version')):
            raise PackageError('清单与数据库版本不一致')
        if sha256(entry) != version.artifact_sha256:
            raise PackageError('入口摘要不一致')
    except StorageError:
        return {'state': 'unavailable', 'objects': paths}
    except (PackageError, OSError, Image.DecompressionBombError):
        return {'state': 'invalid', 'objects': paths}
    return {'state': 'valid', 'objects': paths, 'sha256': version.artifact_sha256,
            'bytes': {'index.html': len(entry), 'manifest.json': len(manifest), 'cover.png': len(cover)}}


def install_maintenance(app: FastAPI, connection, maintainer, storage: ObjectStore, settings: Settings) -> None:
    def task_queue(db: Session, status: str | None = None) -> dict:
        counts = dict(db.execute(select(Job.status, func.count()).group_by(Job.status)).all())
        query = select(Job)
        if status:
            query = query.where(Job.status == status)
        recent = db.scalars(query.order_by(Job.created_at.desc(), Job.id).limit(50)).all()
        retry_of = {source: successor for source, successor in db.execute(
            select(Job.retry_of, Job.id).where(Job.retry_of.in_([job.id for job in recent]))
        )}
        return {'counts': counts, 'jobs': [
            {'id': job.id, 'status': job.status, 'stage': job.current_step, 'updated_at': utc_iso(job.updated_at),
             'failure': job.failure_code, 'retry_job_id': retry_of.get(job.id), 'retry_of': job.retry_of}
            for job in recent
        ]}

    def version_row(game: Game, version: Version) -> dict:
        listing = game.listing or {'title': version.title, 'description': version.description, 'tags': version.tags}
        return {'game_id': game.id, 'id': version.id, 'visibility': game.visibility, 'state': version.state,
                'job_id': version.generation_job_id, 'current': version.id == game.published_version_id,
                'package_target': game.published_version_id in (None, version.id),
                'content_hold': game.content_hold, 'package_hold_version_id': game.package_hold_version_id,
                **listing}

    def package_queue(db: Session) -> dict:
        versions = db.execute(select(Game, Version).join(Version, Version.game_id == Game.id)
                              .order_by(Game.created_at.desc(), Game.id, Version.id).limit(100)).all()
        incidents = db.scalars(select(RuntimeIncident).order_by(RuntimeIncident.created_at.desc()).limit(25)).all()
        return {'versions': [version_row(game, version) for game, version in versions],
                'incidents': [{'id': item.id, 'version_id': item.game_version_id, 'stage': item.stage,
                               'code': item.error_code, 'play_id': item.play_session_id,
                               'summary': item.summary, 'replay_status': item.replay_status} for item in incidents]}

    @app.get('/api/ops')
    def overview(_: User = Depends(maintainer), db: Session = Depends(connection)):
        return task_queue(db) | package_queue(db)

    @app.get('/api/ops/tasks')
    def list_tasks(status: Literal['failed', 'pending', 'running', 'succeeded', 'all'] = 'failed',
                   _: User = Depends(maintainer), db: Session = Depends(connection)):
        return task_queue(db, None if status == 'all' else status)

    @app.get('/api/ops/packages')
    def list_packages(_: User = Depends(maintainer), db: Session = Depends(connection)):
        return package_queue(db)

    def content_versions():
        draft = aliased(Version)
        first_draft = (select(draft.id).where(draft.game_id == Game.id).order_by(draft.id)
                       .limit(1).correlate(Game).scalar_subquery())
        return (select(Game, Version)
                .join(Version, Version.id == func.coalesce(Game.published_version_id, first_draft))
                .where(Game.visibility != 'archived'))

    @app.get('/api/ops/content')
    def list_content(_: User = Depends(maintainer), db: Session = Depends(connection)):
        rows = db.execute(content_versions().order_by(Game.content_hold.is_not(None).desc(),
                                                      Game.created_at.desc(), Game.id).limit(100))
        return {'games': [version_row(game, version) for game, version in rows]}

    @app.get('/api/ops/content/{game_id}/cover')
    def review_cover(game_id: UUID, _: User = Depends(maintainer), db: Session = Depends(connection)):
        row = db.execute(content_versions().where(Game.id == str(game_id))).one_or_none()
        if not row:
            raise CatalogError(404, 'game_missing', '游戏不存在')
        game, version = row
        cover_key = f'games/{game.id}/{version.id}/cover.png'
        if cover_key != version.cover_key:
            raise CatalogError(409, 'invalid_key', '封面路径不可用')
        return Response(storage.get(cover_key, COVER_LIMIT), media_type='image/png',
                        headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'})

    def timeline(db: Session, *conditions) -> list[dict]:
        events = db.scalars(select(Activity).where(*conditions).order_by(Activity.id.desc()).limit(150))
        return [{'action': event.action, 'actor': event.actor_id, 'request_id': event.request_id,
                 'job_id': event.job_id, 'version_id': event.version_id, 'play_id': event.play_id,
                 'time': utc_iso(event.created_at), 'data': event.data} for event in events]

    @app.get('/api/ops/jobs/{job_id}')
    def inspect_job(job_id: UUID, _: User = Depends(maintainer), db: Session = Depends(connection)):
        job = db.get(Job, str(job_id))
        if not job:
            raise CatalogError(404, 'job_missing', '任务不存在')
        detail = jobs.detail(db, job.id, job.owner_id)
        return detail | {'retry_of': job.retry_of, 'timeline': timeline(db, Activity.job_id == job.id)}

    @app.get('/api/ops/versions/{version_id}')
    def inspect(version_id: UUID, request: Request, user: User = Depends(maintainer),
                db: Session = Depends(connection)):
        version = db.get(Version, str(version_id))
        if not version:
            raise CatalogError(404, 'version_missing', '版本不存在')
        check = inspect_version(storage, version)
        audit(db, 'ops.inspect', actor=user.id, request=request.state.request_id, version=version.id,
              job=version.generation_job_id, data={'result': check['state']})
        db.commit()
        game = db.get(Game, version.game_id)
        return version_row(game, version) | check | {
                                                    'timeline': timeline(db, Activity.version_id == version.id)}

    @app.post('/api/ops/games/{game_id}/listing')
    def update_listing(game_id: UUID, data: Listing, request: Request, user: User = Depends(maintainer),
                       db: Session = Depends(connection)):
        game = db.scalar(select(Game).where(Game.id == str(game_id)).with_for_update())
        if not game or game.visibility == 'archived' or not game.published_version_id:
            raise CatalogError(404, 'game_missing', '没有可维护的公开目录元信息')
        game.listing = data.model_dump()
        version = db.get(Version, game.published_version_id)
        audit(db, 'ops.listing', actor=user.id, request=request.state.request_id, version=version.id,
              job=version.generation_job_id, data={'game_id': game.id, 'fields': list(game.listing)})
        db.commit()
        return game.listing

    def lock_game(db: Session, game_id: str) -> Game:
        game = db.scalar(select(Game).where(Game.id == game_id).with_for_update())
        if not game:
            raise CatalogError(404, 'game_missing', '游戏不存在')
        return game

    def apply_decision(db: Session, game: Game, version: Version | None, user: User, request: Request,
                       category: str, action: str, reason: str) -> dict:
        before = game.visibility
        if action != 'archive' and before == 'archived':
            raise CatalogError(409, 'archived_game', '游戏已经归档')
        if category == 'content':
            if (action == 'restore') != (reason == 'verified'):
                raise CatalogError(422, 'invalid_reason', '恢复内容需要确认审核通过')
            if action == 'restore' and not game.package_hold_version_id and version:
                if inspect_version(storage, version)['state'] != 'valid':
                    raise CatalogError(409, 'bundle_unverified', '请先在异常包工作页检查并处理该版本')
            game.content_hold = reason if action == 'quarantine' else None
        elif category == 'package':
            if not version or (game.published_version_id and version.id != game.published_version_id):
                raise CatalogError(409, 'version_not_current', '处置对象须为当前发布版本或未发布的草稿')
            if game.package_hold_version_id and game.package_hold_version_id != version.id:
                raise CatalogError(409, 'other_package_hold', '请先处理已隔离的版本')
            if action == 'restore' and inspect_version(storage, version)['state'] != 'valid':
                raise CatalogError(409, 'bundle_unverified', '复检通过后才可解除异常包隔离')
            game.package_hold_version_id = version.id if action == 'quarantine' else None
        game.visibility = 'archived' if action == 'archive' else (
            'quarantined' if game.content_hold or game.package_hold_version_id else 'active'
        )
        audit(db, 'ops.visibility', actor=user.id, request=request.state.request_id,
              version=version.id if version else None, job=version.generation_job_id if version else None,
              data={'game_id': game.id, 'old': before, 'new': game.visibility, 'reason': reason,
                    'category': category, 'action': action, 'content_hold': game.content_hold,
                    'package_hold_version_id': game.package_hold_version_id})
        db.commit()
        return {'visibility': game.visibility, 'content_hold': game.content_hold,
                'package_hold_version_id': game.package_hold_version_id}

    @app.post('/api/ops/content/{game_id}/decision')
    def review_content(game_id: UUID, data: ContentDecision, request: Request, user: User = Depends(maintainer),
                       db: Session = Depends(connection)):
        game = lock_game(db, str(game_id))
        version = db.get(Version, game.published_version_id) if game.published_version_id else None
        return apply_decision(db, game, version, user, request, 'content', data.action, data.reason)

    @app.post('/api/ops/packages/{version_id}/decision')
    def resolve_package(version_id: UUID, data: PackageDecision, request: Request, user: User = Depends(maintainer),
                        db: Session = Depends(connection)):
        version = db.get(Version, str(version_id))
        if not version:
            raise CatalogError(404, 'version_missing', '版本不存在')
        game = lock_game(db, version.game_id)
        reason = 'invalid_bundle' if data.action == 'quarantine' else 'verified'
        return apply_decision(db, game, version, user, request, 'package', data.action, reason)

    @app.post('/api/ops/games/{game_id}/visibility')
    def change(game_id: UUID, data: Moderation, request: Request, user: User = Depends(maintainer),
               db: Session = Depends(connection)):
        game = lock_game(db, str(game_id))
        version_id = game.published_version_id or game.package_hold_version_id
        version = db.get(Version, version_id) if version_id else db.scalar(
            select(Version).where(Version.game_id == game.id).order_by(Version.id).limit(1)
        )
        if data.action == 'archive':
            category = 'catalog'
        elif data.action == 'restore':
            if data.reason != 'verified':
                raise CatalogError(422, 'invalid_reason', '恢复需要确认审核通过')
            if game.content_hold and game.package_hold_version_id:
                raise CatalogError(409, 'multiple_holds', '请分别处理内容与异常包隔离')
            category = 'package' if game.package_hold_version_id else 'content'
        else:
            category = 'package' if data.reason == 'invalid_bundle' else 'content'
        return apply_decision(db, game, version, user, request, category, data.action, data.reason)

    @app.post('/api/ops/jobs/{job_id}/retry', status_code=202)
    def retry(job_id: UUID, request: Request, user: User = Depends(maintainer), db: Session = Depends(connection)):
        original = db.scalar(select(Job).where(Job.id == str(job_id)).with_for_update())
        if not original or original.status != 'failed':
            raise CatalogError(409, 'job_not_failed', '只能重试失败的任务')
        if previous := db.scalar(select(Job).where(Job.retry_of == original.id)):
            return {'job_id': previous.id, 'status': previous.status}
        jobs.check_budget(db, original.owner_id, settings.active_job_limit, settings.daily_job_limit)
        assets = db.scalars(select(JobAsset.asset_id).where(JobAsset.job_id == original.id)).all()
        copy = jobs.submit(db, original.owner_id, original.prompt, [UUID(value) for value in assets])
        copy.retry_of = original.id
        for job, action in ((original, 'ops.retry'), (copy, 'job.retry')):
            audit(db, action, actor=user.id, request=request.state.request_id, job=job.id,
                  data={'source_job_id': original.id, 'retry_job_id': copy.id})
        db.commit()
        return {'job_id': copy.id, 'status': copy.status}
