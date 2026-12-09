import logging
import secrets
import time

from sqlalchemy import select

from ai_native.config import configure_logging, get_settings
from ai_native.db.core import database
from ai_native.db.models import Game, Job, User, Version
from ai_native.runtime.package import build_bundle
from ai_native.runtime.poster import poster_png
from ai_native.runtime.showcase import SHOWCASE_JOB, SHOWCASE_OWNER, demo_cover, demo_entry, demo_game
from ai_native.services.audit import audit
from ai_native.services.catalog import publish, save_draft, stable_id, upload_bundle
from ai_native.services.jobs import submit
from ai_native.services.security import password_hash
from ai_native.storage.s3 import ObjectStore

log = logging.getLogger(__name__)
OWNER_ID = SHOWCASE_OWNER
JOB_ID = SHOWCASE_JOB


def seed(factory, store: ObjectStore, timeout: int = 220) -> None:
    with factory.begin() as db:
        if db.get(User, OWNER_ID) is None:
            db.add(
                User(
                    id=OWNER_ID,
                    email_normalized='arcade-showcase-v2@example.invalid',
                    display_name='Arcade Studio',
                    password_hash=password_hash(secrets.token_urlsafe(36)),
                )
            )
    for slug in ('relay', 'salvage'):
        game_id = stable_id('showcase-v2:game:' + slug)
        version_id = stable_id('showcase-v2:version:' + slug)
        with factory.begin() as db:
            if db.get(Version, version_id) is None:
                design, _ = demo_game(slug)
                bundle = build_bundle(design, demo_entry(slug).decode(), poster_png(demo_cover(slug)))
                fields = upload_bundle(store, game_id, version_id, bundle)
                save_draft(db, OWNER_ID, game_id, version_id, fields)
            game = db.get(Game, game_id)
            if game.visibility == 'active':
                publish(db, OWNER_ID, game_id, version_id)
    with factory.begin() as db:
        if db.get(Job, JOB_ID) is None:
            submit(db, OWNER_ID, '磁轨机关局', [], job_id=JOB_ID)
            audit(db, 'job.submit', job=JOB_ID, actor=OWNER_ID, data={'source': 'curated'})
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
                if db.get(Game, version.game_id).visibility == 'active':
                    publish(db, OWNER_ID, version.game_id, version.id)
                log.info('sample generation job_id=%s version_id=%s published', JOB_ID, version.id)
                return
        time.sleep(1)
    raise TimeoutError('Sample generation exceeded the startup deadline')


if __name__ == '__main__':
    configure_logging()
    settings = get_settings()
    seed(database(settings.database_url), ObjectStore(settings))
