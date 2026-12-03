from alembic import op
import sqlalchemy as sa


revision = "0005"
down_revision = "0004"


def upgrade():
    op.create_table(
        "mcp_access_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("claim_digest", sa.String(64), nullable=False),
        sa.Column("applicant", sa.String(), nullable=False),
        sa.Column("contact", sa.String(), nullable=False),
        sa.Column("purpose", sa.String(), nullable=False),
        sa.Column("created_at", sa.BigInteger(), nullable=False),
        sa.Column("decision", sa.String(), nullable=False),
        sa.Column("reviewed_by", sa.String(), sa.ForeignKey("users.username")),
        sa.Column("reviewed_at", sa.BigInteger()),
        sa.Column("expires_in_days", sa.Integer()),
        sa.Column("claimed_at", sa.BigInteger()),
        sa.Column("token_digest", sa.String(64), unique=True),
        sa.Column("expires_at", sa.BigInteger()),
        sa.Column("revoked_at", sa.BigInteger()),
        sa.Column("revoked_by", sa.String(), sa.ForeignKey("users.username")),
    )


def downgrade():
    op.drop_table("mcp_access_requests")
