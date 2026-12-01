from alembic import op
import sqlalchemy as sa

from dictionary.lookup import lookup_entries


revision = "0002"
down_revision = "0001"


def upgrade():
    lookup = op.create_table(
        "lookup_keys",
        sa.Column("kind", sa.String(24), primary_key=True),
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("record_id", sa.String(36), primary_key=True),
        sa.Column("value", sa.String()),
    )
    op.create_index("ix_lookup_keys_record_id", "lookup_keys", ["record_id"])
    conn = op.get_bind()
    for kind, fields in (
        ("terms", (sa.column("physical_name", sa.String()), sa.column("synonyms", sa.JSON()))),
        ("words", (sa.column("forbidden_aliases", sa.JSON()),)),
    ):
        source = sa.table(kind, sa.column("id"), sa.column("name", sa.String()), *fields)
        records = conn.execute(sa.select(source)).mappings()
        for batch in records.partitions(500):
            entries = [entry for row in batch for entry in lookup_entries(kind, row["id"], row)]
            if entries:
                conn.execute(lookup.insert(), entries)


def downgrade():
    op.drop_index("ix_lookup_keys_record_id", table_name="lookup_keys")
    op.drop_table("lookup_keys")
