from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('games', sa.Column('content_hold', sa.String(32)))
    op.add_column('games', sa.Column('package_hold_version_id', sa.String(36)))
    db = op.get_bind()
    games = sa.table('games', sa.column('id'), sa.column('published_version_id'), sa.column('visibility'),
                     sa.column('content_hold'), sa.column('package_hold_version_id'))
    activity = sa.table('activity_events', sa.column('id'), sa.column('action'), sa.column('data', sa.JSON()))
    history = db.scalars(sa.select(activity.c.data).where(activity.c.action == 'ops.visibility')
                         .order_by(activity.c.id)).all()
    reasons = {item['game_id']: item.get('reason') for item in history if 'game_id' in item}
    quarantined = db.execute(sa.select(games.c.id, games.c.published_version_id)
                             .where(games.c.visibility == 'quarantined')).all()
    for game_id, version_id in quarantined:
        reason = reasons.get(game_id)
        if reason == 'invalid_bundle' and version_id:
            values = {'package_hold_version_id': version_id}
        else:
            values = {'content_hold': 'unsafe_content' if reason == 'unsafe_content' else 'manual_review'}
        db.execute(games.update().where(games.c.id == game_id).values(**values))


def downgrade() -> None:
    op.drop_column('games', 'package_hold_version_id')
    op.drop_column('games', 'content_hold')
