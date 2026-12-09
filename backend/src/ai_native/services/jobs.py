from datetime import timedelta
from uuid import UUID

from sqlalchemy import or_, select, text
from sqlalchemy.orm import Session

from ai_native.db.models import Asset, Job, JobAsset, JobStep, User, Version, now
from ai_native.services.catalog import CatalogError, save_draft
from ai_native.services.security import redact_summary, utc_iso


class LeaseLost(RuntimeError):
    pass


def db_now(db: Session):
    if db.get_bind().dialect.name == 'mysql':
        return db.scalar(text('SELECT UTC_TIMESTAMP(6)'))
    return now()


def check_budget(db: Session, owner: str, active_limit: int, daily_limit: int) -> None:
    db.execute(select(User.id).where(User.id == owner).with_for_update()).scalar_one()
    active = db.scalars(select(Job.id).where(Job.owner_id == owner,
                        Job.status.in_(['pending', 'running'])).limit(active_limit).with_for_update()).all()
    daily = db.scalars(select(Job.id).where(Job.owner_id == owner,
                       Job.created_at >= db_now(db) - timedelta(days=1)).limit(daily_limit).with_for_update()).all()
    if len(active) >= active_limit or len(daily) >= daily_limit:
        raise CatalogError(429, 'job_budget', '创作任务已达到并发或每日上限')


def submit(db: Session, owner: str, prompt: str, asset_ids: list[UUID], job_id: str | None = None) -> Job:
    normalized = [str(asset_id) for asset_id in asset_ids]
    if (
        normalized
        and db.scalar(
            select(Asset.id).where(
                Asset.id == normalized[0],
                Asset.owner_id == owner,
            )
        )
        is None
    ):
        raise CatalogError(404, 'asset_missing', '找不到可用于本次任务的素材')
    job = Job(owner_id=owner, prompt=prompt)
    if job_id:
        job.id = job_id
    db.add(job)
    db.flush()
    for index, asset_id in enumerate(normalized):
        db.add(JobAsset(job_id=job.id, asset_id=asset_id, position=index))
    return job


def claim(db: Session, ttl: int) -> tuple[str, int] | None:
    job = db.scalar(
        select(Job)
        .where(
            or_(
                Job.status == 'pending',
                (Job.status == 'running') & (Job.lease_until <= db_now(db)),
            )
        )
        .order_by(Job.created_at)
        .limit(1)
        .with_for_update()
    )
    if not job:
        return None
    current = db_now(db)
    if job.status != 'pending' and (
        job.status != 'running' or not job.lease_until or job.lease_until > current
    ):
        return None
    job.status = 'running'
    job.lease_epoch += 1
    job.lease_until = current + timedelta(seconds=ttl)
    return job.id, job.lease_epoch


def fenced_job(db: Session, job_id: str, epoch: int) -> Job:
    job = db.scalar(select(Job).where(Job.id == job_id).with_for_update())
    current = db_now(db)
    if not job or job.status != 'running' or job.lease_epoch != epoch or not job.lease_until:
        raise LeaseLost(job_id)
    if job.lease_until <= current:
        raise LeaseLost(job_id)
    return job


def renew(db: Session, job_id: str, epoch: int, ttl: int) -> None:
    job = fenced_job(db, job_id, epoch)
    job.lease_until = db_now(db) + timedelta(seconds=ttl)


def step(db: Session, job_id: str, epoch: int, stage: str, attempt: int, status: str, summary: str) -> None:
    job = fenced_job(db, job_id, epoch)
    job.current_step = stage
    record = db.get(JobStep, (job_id, stage, attempt))
    if not record:
        record = JobStep(job_id=job_id, stage=stage, attempt=attempt)
        db.add(record)
    record.state, record.summary = status, summary
    record.finished_at = now() if status != 'running' else None


def finalize(db: Session, job_id: str, epoch: int, result: dict) -> None:
    job = fenced_job(db, job_id, epoch)
    if data := result.get('draft'):
        save_draft(db, job.owner_id, data['game_id'], data['version_id'], data['fields'], job.id)
        job.status = 'succeeded'
    else:
        job.status = 'failed'
        job.failure_code = result.get('failure_code', 'generation_failed')
        job.failure_summary = redact_summary(result.get('failure_summary', '生成任务未能完成'))
    job.lease_until = None


def detail(db: Session, job_id: str, owner: str) -> dict:
    job = db.get(Job, job_id)
    if not job or job.owner_id != owner:
        raise CatalogError(404, 'job_missing', '找不到该生成任务')
    steps = list(db.scalars(select(JobStep).where(JobStep.job_id == job.id).order_by(JobStep.started_at)))
    version = db.scalar(select(Version).where(Version.generation_job_id == job.id))
    assets = db.scalars(
        select(JobAsset.asset_id).where(JobAsset.job_id == job.id).order_by(JobAsset.position)
    )
    report_url = None
    reports = {step.stage for step in steps if step.state == 'succeeded'}
    if 'integrate' in reports:
        report_url = f'/api/jobs/{job.id}/campaign'
    elif 'report' in reports:
        report_url = f'/api/jobs/{job.id}/report'
    return {
        'job_id': job.id,
        'asset_ids': list(assets),
        'status': job.status,
        'current_step': job.current_step,
        'updated_at': utc_iso(job.updated_at),
        'steps': [
            {
                'stage': s.stage, 'attempt': s.attempt, 'state': s.state, 'summary': s.summary,
                'duration_ms': max(0, round((s.finished_at - s.started_at).total_seconds() * 1000))
                if s.finished_at else None,
            }
            for s in steps
        ],
        'draft': {
            'game_id': version.game_id,
            'version_id': version.id,
            'entry_key': version.entry_key,
            'cover_url': f'/api/games/{version.game_id}/versions/{version.id}/cover',
            'state': version.state,
            'report_url': report_url,
        }
        if version
        else None,
        'failure': {'code': job.failure_code, 'stage': job.current_step, 'summary': job.failure_summary}
        if job.failure_code
        else None,
    }
