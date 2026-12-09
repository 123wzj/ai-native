import logging
import time
from pathlib import Path
from threading import Event, Thread
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from ai_native.agent.model import Model, ModelError
from ai_native.agent.showcase import ShowcaseModel
from ai_native.agent.tracing import model_trace
from ai_native.agent.workflow import graph
from ai_native.config import Settings, configure_logging, get_settings
from ai_native.db.core import database
from ai_native.db.models import Activity, Asset, Job, JobAsset
from ai_native.runtime.showcase import SHOWCASE_JOB
from ai_native.services.audit import audit
from ai_native.services.jobs import LeaseLost, claim, fenced_job, finalize, renew, step
from ai_native.services.security import redact_summary
from ai_native.storage.s3 import ObjectStore

log = logging.getLogger(__name__)


class Worker:
    def __init__(
        self, settings: Settings, db: sessionmaker[Session], storage: ObjectStore, model: Model | None = None
    ):
        self.settings = settings
        self.db = db
        self.storage = storage
        self.model = model or Model(settings)

    def run_one(self, saver: SqliteSaver) -> bool:
        with self.db.begin() as db:
            claimed = claim(db, self.settings.lease_seconds)
        if not claimed:
            return False
        self.handle(saver, *claimed)
        return True

    def handle(self, saver: SqliteSaver, job_id: str, epoch: int) -> None:
        with self.db() as db:
            job = db.get(Job, job_id)
            if job is None:
                return
            key = db.scalar(
                select(Asset.object_key)
                .join(JobAsset, JobAsset.asset_id == Asset.id)
                .where(
                    JobAsset.job_id == job_id,
                    Asset.owner_id == job.owner_id,
                )
                .order_by(JobAsset.position)
                .limit(1)
            )
            inputs = {'job_id': job_id, 'prompt': job.prompt, 'asset_key': key}
        stopped = Event()

        def heartbeat() -> None:
            while not stopped.wait(max(1, self.settings.lease_seconds / 3)):
                try:
                    with self.db.begin() as db:
                        renew(db, job_id, epoch, self.settings.lease_seconds)
                except (LeaseLost, SQLAlchemyError):
                    log.warning('lease renewal ended job_id=%s epoch=%s', job_id, epoch)
                    return

        scope: dict[str, str | int] = {}

        def record(stage: str, attempt: int, status: str, summary: str) -> None:
            scope.update(stage=stage, attempt=attempt)
            with self.db.begin() as db:
                step(db, job_id, epoch, stage, attempt, status, redact_summary(summary))

            log.info('step job_id=%s stage=%s attempt=%d state=%s', job_id, stage, attempt, status)

        def record_model(event: str, data: dict) -> None:
            with self.db.begin() as db:
                fenced_job(db, job_id, epoch)
                if event == 'model.start':
                    used = db.scalar(select(func.count()).select_from(Activity).where(
                        Activity.job_id == job_id, Activity.action == 'model.start',
                    ))
                    if used >= self.settings.model_call_limit:
                        raise ModelError('任务已用尽模型调用预算')
                    scope['call'] = used + 1
                audit(db, event, job=job_id, data=scope | data)

        thread = Thread(target=heartbeat, name='job-heartbeat', daemon=True)
        thread.start()
        config: Any = {'configurable': {'thread_id': job_id}}
        trace_token = model_trace.set(record_model)
        try:
            model = ShowcaseModel(self.settings) if job_id == SHOWCASE_JOB else self.model
            app = graph(model, self.storage, saver, record, self.settings.verify_browser)
            prior = saver.get_tuple(config)
            if prior is None:
                result = app.invoke(inputs, config, durability='sync')
            else:
                snapshot = app.get_state(config)
                result = app.invoke(None, config, durability='sync') if snapshot.next else snapshot.values
            try:
                with self.db.begin() as db:
                    finalize(db, job_id, epoch, result)
            except IntegrityError:
                summary = '版本元信息未能保存，草稿未创建'
                with self.db.begin() as db:
                    step(db, job_id, epoch, 'store', result.get('attempt', 1), 'failed', summary)
                    finalize(
                        db, job_id, epoch, {'failure_code': 'metadata_failed', 'failure_summary': summary}
                    )
            log.info('job finished job_id=%s epoch=%s', job_id, epoch)
        except LeaseLost:
            log.warning('job lease lost job_id=%s epoch=%s', job_id, epoch)
        finally:
            model_trace.reset(trace_token)
            stopped.set()
            thread.join(timeout=1)

    def serve(self) -> None:
        path = Path(self.settings.checkpoint_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with SqliteSaver.from_conn_string(str(path)) as saver:
            while True:
                try:
                    worked = self.run_one(saver)
                except Exception as exc:
                    log.error('worker will retry after lease expiry error_type=%s', type(exc).__name__)
                    worked = False
                if not worked:
                    time.sleep(self.settings.poll_seconds)


def main() -> None:
    configure_logging()
    settings = get_settings()
    Worker(settings, database(settings.database_url), ObjectStore(settings)).serve()


if __name__ == '__main__':
    main()
