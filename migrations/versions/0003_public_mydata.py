import json
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

import sqlalchemy as sa
from alembic import op


revision = "0003"
down_revision = "0002"

SOURCE = "PUBLIC_MYDATA"
SNAPSHOT = Path(__file__).resolve().parents[2] / "dictionary" / "data" / "public-mydata-2026-12-02.json"


def record_catalog_change(conn, before, after, reason):
    policy = sa.table("policy", sa.column("id", sa.Integer()), sa.column("revision", sa.Integer()))
    current = conn.scalar(sa.select(policy.c.revision).where(policy.c.id == 1).with_for_update())
    if current > 0:
        conn.execute(policy.update().where(policy.c.id == 1).values(revision=current + 1))
        audit = sa.table("audit", sa.column("revision", sa.Integer()), sa.column("record_id", sa.String()),
                         sa.column("kind", sa.String()), sa.column("actor", sa.String()), sa.column("reason", sa.String()),
                         sa.column("occurred_at", sa.String()), sa.column("before", sa.JSON()), sa.column("after", sa.JSON()))
        conn.execute(audit.insert().values(revision=current + 1, record_id=SOURCE, kind="public_mydata",
                                          actor="catalog_migration", reason=reason, occurred_at=sa.cast(sa.func.current_timestamp(), sa.String()),
                                          before=before, after=after))


def upgrade():
    data = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    table = op.create_table(
        "public_mydata_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("organization", sa.String(), nullable=False),
        sa.Column("as_of", sa.String(), nullable=False),
        sa.Column("code", sa.String()),
        sa.Column("detail_organization", sa.String()),
        sa.Column("categories", sa.JSON(), nullable=False),
        sa.Column("members", sa.JSON(), nullable=False),
    )
    conn = op.get_bind()
    record_catalog_change(conn, None, {"source": SOURCE, "as_of": data["as_of"],
                                       "items": len(data["items"]), "bundles": len(data["bundles"])}, "공공 마이데이터 공식 목록 등록")
    entries = []
    for key in ("items", "bundles"):
        kind = f"mydata_{key}"
        for row in data[key]:
            identity = [kind, row["code"]] if "code" in row else [kind, row["organization"], row["name"]]
            entries.append({"id": str(uuid5(NAMESPACE_URL, json.dumps(identity, ensure_ascii=False))),
                            "kind": kind, "name": row["name"], "organization": row["organization"], "as_of": data["as_of"],
                            "code": row.get("code"), "detail_organization": row.get("detail_organization"),
                            "categories": row.get("categories", []), "members": row.get("members", [])})
    conn.execute(table.insert(), entries)


def downgrade():
    record_catalog_change(op.get_bind(), {"source": SOURCE}, {"source": SOURCE, "removed": True}, "공공 마이데이터 목록 등록 마이그레이션 되돌림")
    op.drop_table("public_mydata_entries")
