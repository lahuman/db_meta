from alembic import op
import sqlalchemy as sa


revision = "0006"
down_revision = "0005"

SEED_SOURCE = "MOIS_2025_11"
SEED_REASON = "행정안전부 공공데이터 공통표준 8차(2025.11) 초기 등록"
MAPPING_REASON = "공공 표준 도메인 Oracle 23ai·MySQL 8.4 기본 타입 매핑 추가"


def upgrade():
    audit = sa.table(
        "audit", sa.column("record_id"), sa.column("kind"), sa.column("revision"),
        sa.column("reason"), sa.column("after", sa.JSON()),
    )
    for kind in ("words", "domains", "terms"):
        op.add_column(kind, sa.Column("public_approved", sa.Boolean(), nullable=False, server_default=sa.false()))
        record = sa.table(kind, sa.column("id"), sa.column("status"), sa.column("source"),
                          sa.column("record_version"), sa.column("public_approved", sa.Boolean()))
        seeded = (audit.c.kind == kind) & (audit.c.revision == 1) & (audit.c.reason == SEED_REASON)
        legacy_approval = seeded
        if kind == "domains":
            legacy_approval |= ((audit.c.kind == kind) & (audit.c.reason == MAPPING_REASON)
                                & audit.c.record_id.in_(sa.select(audit.c.record_id).where(seeded)))
        seed_versions = sa.select(audit.c.record_id, audit.c.after["record_version"].as_integer()).where(legacy_approval)
        release_record = audit.c.after["record"]
        release_versions = sa.select(audit.c.record_id, release_record["record_version"].as_integer(),
                                     release_record["source"].as_string()).where(
            audit.c.kind == "public_release", audit.c.after["key"][0].as_string() == kind,
            release_record["status"].as_string() == "ACTIVE",
        )
        op.execute(record.update().where(
            record.c.status == "ACTIVE",
            sa.or_(
                (record.c.source == SEED_SOURCE) & sa.tuple_(record.c.id, record.c.record_version).in_(seed_versions),
                sa.tuple_(record.c.id, record.c.record_version, record.c.source).in_(release_versions),
            ),
        ).values(public_approved=True))


def downgrade():
    for kind in ("terms", "domains", "words"):
        op.drop_column(kind, "public_approved")
