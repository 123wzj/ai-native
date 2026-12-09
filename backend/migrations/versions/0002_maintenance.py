from alembic import op
import sqlalchemy as sa

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('users', sa.Column('role', sa.String(16), nullable=False, server_default='creator'))
    op.add_column('games', sa.Column('visibility', sa.String(16), nullable=False, server_default='active'))
    op.add_column('games', sa.Column('listing', sa.JSON(), nullable=True))
    op.add_column('generation_jobs', sa.Column('retry_of', sa.String(36), nullable=True))
    op.create_unique_constraint('uq_generation_retry', 'generation_jobs', ['retry_of'])
    op.create_table('maintainer_invites', sa.Column('digest', sa.String(64), primary_key=True),
                    sa.Column('email', sa.String(254), nullable=False),
                    sa.Column('expires_at', sa.DateTime(), nullable=False), sa.Column('used_at', sa.DateTime()))
    op.create_table('activity_events', sa.Column('id', sa.Integer(), primary_key=True),
                    sa.Column('action', sa.String(32), nullable=False), sa.Column('actor_id', sa.String(36)),
                    sa.Column('request_id', sa.String(36)), sa.Column('job_id', sa.String(36)),
                    sa.Column('version_id', sa.String(36)), sa.Column('play_id', sa.String(36)),
                    sa.Column('data', sa.JSON(), nullable=False), sa.Column('created_at', sa.DateTime(), nullable=False))
    for key in ('job_id', 'version_id', 'created_at'):
        op.create_index(f'ix_activity_events_{key}', 'activity_events', [key])


def downgrade() -> None:
    op.drop_table('activity_events')
    op.drop_table('maintainer_invites')
    op.drop_constraint('uq_generation_retry', 'generation_jobs', type_='unique')
    op.drop_column('generation_jobs', 'retry_of')
    op.drop_column('games', 'listing')
    op.drop_column('games', 'visibility')
    op.drop_column('users', 'role')
