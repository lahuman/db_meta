import sqlalchemy as sa
from alembic import op


revision = "0004"
down_revision = "0003"


def upgrade():
    with op.batch_alter_table("credentials") as batch:
        batch.alter_column("expires_at", existing_type=sa.Integer(), nullable=True)


def downgrade():
    credentials = sa.table("credentials", sa.column("expires_at", sa.Integer()), sa.column("revoked", sa.Boolean()))
    op.execute(credentials.update().where(credentials.c.expires_at.is_(None)).values(expires_at=0, revoked=True))
    with op.batch_alter_table("credentials") as batch:
        batch.alter_column("expires_at", existing_type=sa.Integer(), nullable=False)
