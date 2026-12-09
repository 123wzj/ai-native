from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index('ix_activity_events_play_id', 'activity_events', ['play_id'])


def downgrade() -> None:
    op.drop_index('ix_activity_events_play_id', table_name='activity_events')
