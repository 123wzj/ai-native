import json
import logging
import re
import secrets
from datetime import timedelta
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import Depends, FastAPI, File, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ai_native.config import Settings, configure_logging, get_settings
from ai_native.db.core import database
from ai_native.db.models import Activity, Asset, Game, RuntimeIncident, SessionToken, User, Version, new_id, now
from ai_native.runtime.package import COVER_LIMIT, CSP, ENTRY_LIMIT, instrument, normalize_image
from ai_native.services import catalog, jobs
from ai_native.services.audit import audit, use_invite
from ai_native.services.maintenance import install_maintenance
from ai_native.services.request_budget import RequestBudget
from ai_native.services.security import (
    EMAIL,
    issue,
    password_hash,
    read_token,
    sha256,
    utc_iso,
    verify_password,
)
from ai_native.storage.s3 import ObjectStore, StorageError

log = logging.getLogger(__name__)
COOKIE = 'arcade_session'
SESSION_TTL = 7 * 24 * 3600


class Credentials(BaseModel):
    role: Literal['player', 'creator', 'maintainer'] | None = None
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator('email')
    @classmethod
    def normalize_email(cls, value: str) -> str:
        value = value.strip().casefold()
        if not EMAIL.fullmatch(value):
            raise ValueError('邮箱格式无效')
        return value


class Registration(Credentials):
    invite: str = Field(default='', max_length=128)


class JobRequest(BaseModel):
    prompt: str = Field(max_length=2000)
    asset_ids: list[UUID] = Field(default_factory=list, max_length=1)

    @field_validator('prompt')
    @classmethod
    def nonblank(cls, value: str) -> str:
        if not (value := value.strip()):
            raise ValueError('创意不能为空')
        return value


class PlayInput(BaseModel):
    frame: int = Field(ge=1, le=10000)
    code: Literal[
        'Space', 'Enter', 'ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown', 'KeyW', 'KeyA', 'KeyS', 'KeyD'
    ]


class EventRequest(BaseModel):
    event_token: str = Field(max_length=2048)
    event_id: UUID
    type: Literal['error', 'timeout']
    stage: Literal['load', 'play']
    summary: str = Field(max_length=240)
    inputs: list[PlayInput] = Field(default_factory=list, max_length=120)
    viewport: tuple[Annotated[int, Field(ge=1, le=4096)], Annotated[int, Field(ge=1, le=4096)]] | None = None
    browser: str = Field(default='', max_length=120)


class PlayAction(BaseModel):
    event_token: str = Field(max_length=2048)
    action: Literal['ready', 'restart']


def public_user(user: User) -> dict:
    return {'id': user.id, 'email': user.email_normalized, 'display_name': user.display_name, 'role': user.role}


def redact(summary: str) -> str:
    return re.sub(
        r'(?i)(?:https?://\S+|bearer\s+\S+|[\w./+-]{24,}|[^\s@]+@[^\s@]+)',
        '[redacted]',
        summary.replace('\r', ' ').replace('\n', ' '),
    )[:180]


def create_app(
    config: Settings | None = None,
    db_factory: sessionmaker[Session] | None = None,
    store: ObjectStore | None = None,
) -> FastAPI:
    settings = config or get_settings()
    factory = db_factory or database(settings.database_url)
    storage = store or ObjectStore(settings)
    key = settings.signing_key.get_secret_value()
    app = FastAPI(title='AI Native Arcade', version='1.0')
    app.add_middleware(RequestBudget, upload_limit=settings.upload_limit)

    def error(request: Request, status: int, code: str, message: str) -> JSONResponse:
        return JSONResponse(
            {'code': code, 'message': message, 'request_id': request.state.request_id}, status_code=status
        )

    @app.middleware('http')
    async def request_context(request: Request, call_next):
        request.state.request_id = new_id()
        origin = request.headers.get('origin')
        if request.method not in {'GET', 'HEAD', 'OPTIONS'} and origin:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {'http', 'https'}
                or parsed.netloc.lower() != request.headers.get('host', '').lower()
            ):
                return error(request, 403, 'invalid_origin', '请求来源不受信任')
        response = await call_next(request)
        response.headers['X-Request-Id'] = request.state.request_id
        if request.url.path.startswith('/api/'):
            response.headers.setdefault('Cache-Control', 'no-store')
        route = request.scope.get('route')
        log.info(
            'request_id=%s method=%s route=%s status=%s',
            request.state.request_id,
            request.method,
            getattr(route, 'path', '<unmatched>'),
            response.status_code,
        )
        return response

    @app.exception_handler(catalog.CatalogError)
    async def business_error(request: Request, exc: catalog.CatalogError):
        return error(request, exc.status, exc.code, str(exc))

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        return error(request, 422, 'invalid_input', '请检查输入格式和必填项')

    @app.exception_handler(StorageError)
    async def unavailable_store(request: Request, exc: StorageError):
        return error(request, 503, 'storage_unavailable', str(exc))

    @app.exception_handler(SQLAlchemyError)
    async def unavailable_db(request: Request, exc: SQLAlchemyError):
        log.error(
            'request_id=%s database operation failed type=%s', request.state.request_id, type(exc).__name__
        )
        return error(request, 503, 'database_unavailable', '数据服务暂不可用，请重试')

    def connection():
        with factory() as db:
            yield db

    def active_session(request: Request, db: Session) -> SessionToken | None:
        token = request.cookies.get(COOKIE)
        if not token or len(token) > 100:
            return None
        return db.scalar(
            select(SessionToken).where(
                SessionToken.token_hash == sha256(token.encode()),
                SessionToken.expires_at > now(),
                SessionToken.revoked_at.is_(None),
            )
        )

    def authorized(request: Request, db: Session = Depends(connection)) -> User:
        entry = active_session(request, db)
        if entry and (user := db.get(User, entry.user_id)):
            return user
        raise catalog.CatalogError(401, 'login_required', '请先登录')

    def creator(user: User = Depends(authorized)) -> User:
        if user.role != 'creator':
            raise catalog.CatalogError(403, 'creator_required', '需要创作者账号')
        return user

    def maintainer(user: User = Depends(authorized)) -> User:
        if user.role != 'maintainer':
            raise catalog.CatalogError(403, 'maintainer_required', '需要平台维护者账号')
        return user

    install_maintenance(app, connection, maintainer, storage, settings)

    def cookie_old(response: Response) -> None:
        response.delete_cookie(
            COOKIE, path='/api', httponly=True, samesite='lax', secure=settings.cookie_secure
        )

    @app.get('/api/health')
    def health(db: Session = Depends(connection)):
        db.execute(text('SELECT 1'))
        return {'status': 'ok', 'model_mode': settings.llm_mode}

    @app.post('/api/auth/register', status_code=201)
    def register(data: Registration, request: Request, db: Session = Depends(connection)):
        role = data.role or 'creator'
        if role == 'maintainer' and not use_invite(db, data.email, data.invite):
            raise catalog.CatalogError(403, 'invite_required', '需要有效的维护者邀请码')
        user = User(
            role=role, email_normalized=data.email,
            display_name=data.email.split('@')[0][:100],
            password_hash=password_hash(data.password),
        )
        db.add(user)
        try:
            db.flush()
            audit(db, 'auth.register', actor=user.id, request=request.state.request_id, data={'role': role})
            db.commit()
        except IntegrityError:
            raise catalog.CatalogError(409, 'email_registered', '这个邮箱已注册') from None
        return public_user(user)

    @app.post('/api/auth/login')
    def login(data: Credentials, response: Response, request: Request, db: Session = Depends(connection)):
        user = db.scalar(select(User).where(User.email_normalized == data.email))
        if not user or not verify_password(data.password, user.password_hash):
            raise catalog.CatalogError(401, 'invalid_credentials', '邮箱或密码不正确')
        if data.role and data.role != user.role:
            raise catalog.CatalogError(403, 'role_mismatch', '请选择账号注册时的角色')
        token = secrets.token_urlsafe(32)
        db.add(
            SessionToken(
                user_id=user.id,
                token_hash=sha256(token.encode()),
                expires_at=now() + timedelta(seconds=SESSION_TTL),
            )
        )
        audit(db, 'auth.login', actor=user.id, request=request.state.request_id)
        db.commit()
        response.set_cookie(
            COOKIE,
            token,
            max_age=SESSION_TTL,
            path='/api',
            httponly=True,
            samesite='lax',
            secure=settings.cookie_secure,
        )
        return public_user(user)

    @app.get('/api/auth/me')
    def me(user: User = Depends(authorized)):
        return public_user(user)

    @app.post('/api/auth/logout', status_code=204)
    def logout(request: Request, response: Response, db: Session = Depends(connection)):
        if entry := active_session(request, db):
            entry.revoked_at = now()
            audit(db, 'auth.logout', actor=entry.user_id, request=request.state.request_id)
            db.commit()
        cookie_old(response)

    @app.post('/api/assets', status_code=201)
    def upload(
        file: Annotated[UploadFile, File()], request: Request,
        user: User = Depends(creator),
        db: Session = Depends(connection),
    ):
        try:
            data, mime = normalize_image(
                file.file.read(settings.upload_limit + 1), file.content_type or '', settings.upload_limit
            )
        except (OverflowError, TypeError, ValueError) as exc:
            status = 413 if isinstance(exc, OverflowError) else 415 if isinstance(exc, TypeError) else 422
            raise catalog.CatalogError(status, 'invalid_image', str(exc)) from None
        asset_id = new_id()
        object_key = f'uploads/{user.id}/{asset_id}'
        storage.put(object_key, data, mime)
        db.add(
            Asset(
                id=asset_id,
                owner_id=user.id,
                object_key=object_key,
                mime_type=mime,
                byte_size=len(data),
                sha256=sha256(data),
            )
        )
        audit(db, 'asset.upload', actor=user.id, request=request.state.request_id,
              data={'asset_id': asset_id, 'mime': mime, 'bytes': len(data)})
        db.commit()
        return {'asset_id': asset_id, 'mime_type': mime, 'byte_size': len(data)}

    @app.post('/api/jobs', status_code=202)
    def create_job(data: JobRequest, request: Request, user: User = Depends(creator),
                   db: Session = Depends(connection)):
        jobs.check_budget(db, user.id, settings.active_job_limit, settings.daily_job_limit)
        job = jobs.submit(db, user.id, data.prompt, data.asset_ids)
        audit(db, 'job.submit', actor=user.id, job=job.id, request=request.state.request_id,
              data={'asset_ids': [str(value) for value in data.asset_ids]})
        db.commit()
        return {'job_id': job.id, 'status': job.status}

    @app.get('/api/jobs/{job_id}')
    def task(job_id: UUID, user: User = Depends(authorized), db: Session = Depends(connection)):
        return jobs.detail(db, str(job_id), user.id)

    @app.get('/api/jobs/{job_id}/report')
    @app.get('/api/jobs/{job_id}/campaign')
    def generation_report(job_id: UUID, user: User = Depends(authorized), db: Session = Depends(connection)):
        draft = jobs.detail(db, str(job_id), user.id)['draft']
        if not draft or not draft['report_url']:
            raise catalog.CatalogError(404, 'report_missing', '找不到该版本的验收报告')
        filename = 'campaign-report.json' if draft['report_url'].endswith('/campaign') else 'generation-report.json'
        key = draft['entry_key'].removesuffix('index.html') + filename
        return Response(storage.get(key, 512 * 1024), media_type='application/json',
                        headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})

    def make_play(version: Version, mode: str) -> dict:
        session_id = new_id()
        claims = {'sid': session_id, 'version': version.id, 'mode': mode}
        return {
            'play_session_id': session_id,
            'version_id': version.id,
            'title': version.title,
            'controls': version.controls,
            'runtime_url': '/runtime/' + issue(key, 'play', claims),
            'event_token': issue(key, 'event', claims),
            'expires_in': 1200,
        }

    @app.post('/api/games/{game_id}/versions/{version_id}/preview')
    def preview(
        game_id: UUID, version_id: UUID, request: Request, user: User = Depends(creator),
        db: Session = Depends(connection)
    ):
        _, version = catalog.owned_version(db, user.id, str(game_id), str(version_id))
        session = make_play(version, 'preview')
        audit(db, 'game.preview', actor=user.id, request=request.state.request_id,
              job=version.generation_job_id, version=version.id, play=session['play_session_id'])
        db.commit()
        return session

    @app.get('/api/games/{game_id}/versions/{version_id}/cover')
    def draft_cover(
        game_id: UUID, version_id: UUID, user: User = Depends(authorized), db: Session = Depends(connection)
    ):
        _, version = catalog.owned_version(db, user.id, str(game_id), str(version_id))
        return Response(
            storage.get(version.cover_key, COVER_LIMIT), media_type='image/png',
            headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'private, no-store'},
        )

    @app.post('/api/games/{game_id}/versions/{version_id}/publish')
    def publish(
        game_id: UUID, version_id: UUID, request: Request, user: User = Depends(creator),
        db: Session = Depends(connection)
    ):
        version = catalog.publish(db, user.id, str(game_id), str(version_id))
        audit(db, 'game.publish', actor=user.id, request=request.state.request_id,
              job=version.generation_job_id, version=version.id)
        db.commit()
        return {
            'game_id': version.game_id,
            'version_id': version.id,
            'published_at': utc_iso(version.published_at),
        }

    @app.get('/api/games')
    def home(db: Session = Depends(connection)):
        return catalog.cards(db)

    @app.get('/api/games/{game_id}/cover')
    def cover(game_id: UUID, db: Session = Depends(connection)):
        version = catalog.current_version(db, str(game_id))
        return Response(
            storage.get(version.cover_key, COVER_LIMIT),
            media_type='image/png',
            headers={'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-cache'},
        )

    @app.get('/api/games/{game_id}/play')
    def play(game_id: UUID, request: Request, db: Session = Depends(connection)):
        version = catalog.current_version(db, str(game_id))
        session = make_play(version, 'public')
        listing = db.get(Game, version.game_id).listing
        if listing:
            session['title'] = listing['title']
        login_session = active_session(request, db)
        audit(db, 'game.play', actor=login_session.user_id if login_session else None,
              request=request.state.request_id, job=version.generation_job_id,
              version=version.id, play=session['play_session_id'])
        db.commit()
        return session

    @app.get('/runtime/{play_token}')
    def runtime(play_token: str, request: Request, db: Session = Depends(connection)):
        claims = read_token(key, 'play', play_token)
        version = db.get(Version, claims['version']) if claims else None
        game = db.get(Game, version.game_id) if version else None
        if not game or game.visibility != 'active' or (claims['mode'] == 'public' and version.state != 'published'):
            raise catalog.CatalogError(404, 'invalid_play_session', '游戏运行授权已失效')
        entry = storage.get(version.entry_key, ENTRY_LIMIT)
        if sha256(entry) != version.artifact_sha256:
            raise catalog.CatalogError(503, 'invalid_artifact', '游戏入口校验失败')
        log.info(
            'runtime request_id=%s version_id=%s object_key=%s',
            request.state.request_id,
            version.id,
            version.entry_key,
        )
        return Response(
            instrument(entry, claims['sid']),
            media_type='text/html',
            headers={
                'Content-Security-Policy': CSP,
                'Referrer-Policy': 'no-referrer',
                'Cache-Control': 'no-store',
                'X-Content-Type-Options': 'nosniff',
            },
        )

    @app.post('/api/runtime/actions', status_code=204)
    def play_action(data: PlayAction, request: Request, db: Session = Depends(connection)):
        claims = read_token(key, 'event', data.event_token)
        version = db.get(Version, claims['version']) if claims else None
        if not version:
            raise catalog.CatalogError(401, 'invalid_event_session', '运行记录授权已失效')
        game = db.get(Game, version.game_id)
        if game.visibility != 'active':
            raise catalog.CatalogError(404, 'game_hidden', '游戏已下架')
        action = f'play.{data.action}'
        count = db.scalar(select(func.count()).select_from(Activity).where(
            Activity.play_id == claims['sid'], Activity.action.in_(['play.ready', 'play.restart']),
        ))
        if count >= 20:
            raise catalog.CatalogError(429, 'event_limit', '本次游玩的记录已达上限')
        login_session = active_session(request, db)
        audit(db, action, actor=login_session.user_id if login_session else None,
              request=request.state.request_id, job=version.generation_job_id, version=version.id, play=claims['sid'])
        db.commit()

    @app.post('/api/runtime/events', status_code=202)
    def event(data: EventRequest, db: Session = Depends(connection)):
        claims = read_token(key, 'event', data.event_token)
        version = db.get(Version, claims['version']) if claims else None
        if not version:
            raise catalog.CatalogError(401, 'invalid_event_session', '运行记录授权已失效')
        event_id = str(data.event_id)
        previous = db.scalar(
            select(RuntimeIncident.id).where(
                RuntimeIncident.play_session_id == claims['sid'],
                RuntimeIncident.event_id == event_id,
            )
        )
        if previous:
            return {'incident_id': previous}
        count = db.scalar(
            select(func.count())
            .select_from(RuntimeIncident)
            .where(
                RuntimeIncident.play_session_id == claims['sid'],
            )
        )
        if count >= 25:
            raise catalog.CatalogError(429, 'event_limit', '本次游玩的记录已达上限')
        replay_key = None
        summary = redact(data.summary)
        if data.inputs and data.viewport:
            replay_key = f'replays/{claims["sid"]}/{event_id}.json'
            manifest = json.loads(storage.get(version.manifest_key, 8192))
            payload = {
                'version_id': version.id,
                'entry_key': version.entry_key,
                'seed': manifest['seed'],
                'artifact_sha256': version.artifact_sha256,
                'runtime_version': version.runtime_version,
                'summary': summary,
                'viewport': data.viewport,
                'browser': redact(data.browser),
                'inputs': [item.model_dump() for item in data.inputs],
            }
            storage.put(replay_key, json.dumps(payload, ensure_ascii=False).encode(), 'application/json')
        incident = RuntimeIncident(
            event_id=event_id,
            play_session_id=claims['sid'],
            game_version_id=version.id,
            stage=data.stage,
            error_code=data.type,
            summary=summary,
            replay_context_key=replay_key,
            replay_status=None if replay_key else 'insufficient_context',
        )
        db.add(incident)
        audit(db, 'play.incident', job=version.generation_job_id, version=version.id,
              play=claims['sid'], data={'code': data.type, 'stage': data.stage})
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            incident = db.scalar(
                select(RuntimeIncident).where(
                    RuntimeIncident.play_session_id == claims['sid'], RuntimeIncident.event_id == event_id
                )
            )
            if not incident:
                raise
        return {'incident_id': incident.id}

    return app


configure_logging()
app = create_app()
