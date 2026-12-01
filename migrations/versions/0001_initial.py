import sqlalchemy as sa
from alembic import op

revision = '0001'
down_revision = None


def upgrade():
    op.create_table('audit',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('record_id', sa.String(), nullable=False),
    sa.Column('actor', sa.String(), nullable=False),
    sa.Column('reason', sa.String(), nullable=False),
    sa.Column('occurred_at', sa.String(), nullable=False),
    sa.Column('before', sa.JSON(), nullable=True),
    sa.Column('after', sa.JSON(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('domains',
    sa.Column('logical_type', sa.String(), nullable=False),
    sa.Column('length', sa.Integer(), nullable=True),
    sa.Column('length_unit', sa.String(), nullable=True),
    sa.Column('precision', sa.Integer(), nullable=True),
    sa.Column('scale', sa.Integer(), nullable=True),
    sa.Column('allowed_values', sa.JSON(), nullable=False),
    sa.Column('format_description', sa.String(), nullable=False),
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('definition', sa.String(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('source', sa.String(), nullable=False),
    sa.Column('record_version', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=False),
    sa.Column('updated_by', sa.String(), nullable=False),
    sa.Column('created_at', sa.String(), nullable=False),
    sa.Column('updated_at', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('uq_domain_name', 'domains', ['name'], unique=True)
    op.create_table('policy',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('naming', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('users',
    sa.Column('username', sa.String(), nullable=False),
    sa.Column('password_hash', sa.String(), nullable=False),
    sa.Column('role', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('username')
    )
    op.create_table('words',
    sa.Column('english_name', sa.String(), nullable=False),
    sa.Column('abbreviation', sa.String(), nullable=False),
    sa.Column('synonyms', sa.JSON(), nullable=False),
    sa.Column('forbidden_aliases', sa.JSON(), nullable=False),
    sa.Column('is_type_word', sa.Boolean(), nullable=False),
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('definition', sa.String(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('source', sa.String(), nullable=False),
    sa.Column('record_version', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=False),
    sa.Column('updated_by', sa.String(), nullable=False),
    sa.Column('created_at', sa.String(), nullable=False),
    sa.Column('updated_at', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('uq_active_word_name', 'words', ['name'], unique=True, postgresql_where=sa.text("status = 'ACTIVE'"), sqlite_where=sa.text("status = 'ACTIVE'"))
    op.create_index('uq_active_word_abbreviation', 'words', [sa.text('lower(abbreviation)')], unique=True, postgresql_where=sa.text("status = 'ACTIVE'"), sqlite_where=sa.text("status = 'ACTIVE'"))
    op.create_table('credentials',
    sa.Column('digest', sa.String(length=64), nullable=False),
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('owner', sa.String(), nullable=False),
    sa.Column('scope', sa.String(), nullable=False),
    sa.Column('label', sa.String(), nullable=False),
    sa.Column('expires_at', sa.Integer(), nullable=False),
    sa.Column('revoked', sa.Boolean(), nullable=False),
    sa.ForeignKeyConstraint(['owner'], ['users.username'], ),
    sa.PrimaryKeyConstraint('digest'),
    sa.UniqueConstraint('id')
    )
    op.create_table('domain_mappings',
    sa.Column('domain_id', sa.String(length=36), nullable=False),
    sa.Column('dbms', sa.String(), nullable=False),
    sa.Column('verified_version', sa.String(), nullable=False),
    sa.Column('physical_type', sa.String(), nullable=False),
    sa.Column('length', sa.Integer(), nullable=True),
    sa.Column('precision', sa.Integer(), nullable=True),
    sa.Column('scale', sa.Integer(), nullable=True),
    sa.Column('conditions', sa.String(), nullable=False),
    sa.Column('verification', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['domain_id'], ['domains.id'], ),
    sa.PrimaryKeyConstraint('domain_id', 'dbms')
    )
    op.create_table('terms',
    sa.Column('physical_name', sa.String(), nullable=False),
    sa.Column('domain_id', sa.String(length=36), nullable=False),
    sa.Column('synonyms', sa.JSON(), nullable=False),
    sa.Column('usage_notes', sa.String(), nullable=False),
    sa.Column('replacement_term_id', sa.String(length=36), nullable=True),
    sa.Column('id', sa.String(length=36), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('definition', sa.String(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('source', sa.String(), nullable=False),
    sa.Column('record_version', sa.Integer(), nullable=False),
    sa.Column('created_by', sa.String(), nullable=False),
    sa.Column('updated_by', sa.String(), nullable=False),
    sa.Column('created_at', sa.String(), nullable=False),
    sa.Column('updated_at', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['domain_id'], ['domains.id'], ),
    sa.ForeignKeyConstraint(['replacement_term_id'], ['terms.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_terms_domain_id'), 'terms', ['domain_id'], unique=False)
    op.create_index('uq_term_name', 'terms', ['name'], unique=True)
    op.create_index('uq_term_physical', 'terms', [sa.text('lower(physical_name)')], unique=True)
    op.create_table('term_words',
    sa.Column('term_id', sa.String(length=36), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.Column('word_id', sa.String(length=36), nullable=False),
    sa.ForeignKeyConstraint(['term_id'], ['terms.id'], ),
    sa.ForeignKeyConstraint(['word_id'], ['words.id'], ),
    sa.PrimaryKeyConstraint('term_id', 'position')
    )
    op.create_index(op.f('ix_term_words_word_id'), 'term_words', ['word_id'], unique=False)
    op.bulk_insert(sa.table('policy', sa.column('id', sa.Integer), sa.column('revision', sa.Integer), sa.column('naming', sa.String)), [{'id': 1, 'revision': 0, 'naming': 'lower'}])


def downgrade():
    op.drop_index(op.f('ix_term_words_word_id'), table_name='term_words')
    op.drop_table('term_words')
    op.drop_index('uq_term_name', table_name='terms')
    op.drop_index(op.f('ix_terms_domain_id'), table_name='terms')
    op.drop_table('terms')
    op.drop_table('domain_mappings')
    op.drop_table('credentials')
    op.drop_index('uq_active_word_name', table_name='words', postgresql_where=sa.text("status = 'ACTIVE'"), sqlite_where=sa.text("status = 'ACTIVE'"))
    op.drop_table('words')
    op.drop_table('users')
    op.drop_table('policy')
    op.drop_index('uq_domain_name', table_name='domains')
    op.drop_table('domains')
    op.drop_table('audit')
