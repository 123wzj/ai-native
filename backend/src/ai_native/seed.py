import logging
import secrets
import time

from sqlalchemy import select

from ai_native.config import configure_logging, get_settings
from ai_native.db.core import database
from ai_native.db.models import Job, User, Version
from ai_native.runtime.package import GameDesign, build_bundle, cover_art, fixture_entry
from ai_native.services.catalog import publish, save_draft, stable_id, upload_bundle
from ai_native.services.jobs import submit
from ai_native.services.security import password_hash
from ai_native.storage.s3 import ObjectStore

log = logging.getLogger(__name__)
OWNER_ID = stable_id('sample-owner')
JOB_ID = stable_id('sample-create-job')
SAMPLES = (
    (
        'lunar',
        '月面邮差',
        '驾驶运载船，在环形山上空收集遗失的邮袋。',
        ['星际', '跃迁'],
        17,
        'lane',
        '← → 切换航道，空格跃迁至闪光航标。',
    ),
    (
        'radio',
        '极光电台',
        '在发光的电波之间寻找信号，完成五次接收。',
        ['记忆', '霓虹'],
        22,
        'memory',
        '记住灯的位置，用 ← → 选择，空格确认。答错重新计分。',
    ),
)


def seed(factory, store: ObjectStore, timeout: int = 220) -> None:
    with factory.begin() as db:
        if db.get(User, OWNER_ID) is None:
            db.add(
                User(
                    id=OWNER_ID,
                    email_normalized='arcade-demo@example.invalid',
                    display_name='Arcade Studio',
                    password_hash=password_hash(secrets.token_urlsafe(36)),
                )
            )
    for slug, title, description, tags, palette, mode, controls in SAMPLES:
        game_id, version_id = stable_id('game:' + slug), stable_id('version:' + slug)
        with factory.begin() as db:
            if db.get(Version, version_id) is None:
                design = GameDesign(
                    title=title, description=description, tags=tags, controls=controls, mechanic=mode
                )
                entry = fixture_entry(design, palette)
                fields = upload_bundle(
                    store, game_id, version_id, build_bundle(design, entry, cover_art(palette), palette)
                )
                save_draft(db, OWNER_ID, game_id, version_id, fields)
            publish(db, OWNER_ID, game_id, version_id)
    with factory.begin() as db:
        if db.get(Job, JOB_ID) is None:
            submit(db, OWNER_ID, '星屑巡游', [], job_id=JOB_ID)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with factory.begin() as db:
            job = db.get(Job, JOB_ID)
            if job.status == 'failed':
                raise RuntimeError(f'Sample generation failed at {job.current_step}: {job.failure_summary}')
            if job.status == 'succeeded':
                version = db.scalar(select(Version).where(Version.generation_job_id == JOB_ID))
                if version is None:
                    raise RuntimeError('Sample job has no persisted version')
                publish(db, OWNER_ID, version.game_id, version.id)
                log.info('sample generation job_id=%s version_id=%s published', JOB_ID, version.id)
                return
        time.sleep(1)
    raise TimeoutError('Sample generation exceeded the startup deadline')


if __name__ == '__main__':
    configure_logging()
    settings = get_settings()
    seed(database(settings.database_url), ObjectStore(settings))
