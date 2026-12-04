import os
from datetime import datetime, timezone

from sqlalchemy import BigInteger, ForeignKey, Index, String, create_engine, false, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker
from sqlalchemy.types import JSON


def now():
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


class Policy(Base):
    __tablename__ = "policy"
    id: Mapped[int] = mapped_column(primary_key=True)
    revision: Mapped[int] = mapped_column(default=0)
    naming: Mapped[str] = mapped_column(default="lower")


class Record:
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str]
    definition: Mapped[str]
    status: Mapped[str]
    source: Mapped[str]
    public_approved: Mapped[bool] = mapped_column(default=False, server_default=false())
    record_version: Mapped[int] = mapped_column(default=1)
    created_by: Mapped[str]
    updated_by: Mapped[str]
    created_at: Mapped[str] = mapped_column(default=now)
    updated_at: Mapped[str] = mapped_column(default=now, onupdate=now)


class Word(Record, Base):
    __tablename__ = "words"
    english_name: Mapped[str]
    abbreviation: Mapped[str]
    synonyms: Mapped[list] = mapped_column(JSON)
    forbidden_aliases: Mapped[dict] = mapped_column(JSON)
    is_type_word: Mapped[bool]
    __table_args__ = (
        Index("uq_active_word_name", "name", unique=True, postgresql_where=text("status = 'ACTIVE'"), sqlite_where=text("status = 'ACTIVE'")),
        Index("uq_active_word_abbreviation", text("lower(abbreviation)"), unique=True, postgresql_where=text("status = 'ACTIVE'"), sqlite_where=text("status = 'ACTIVE'")),
    )


class Domain(Record, Base):
    __tablename__ = "domains"
    logical_type: Mapped[str]
    length: Mapped[int | None]
    length_unit: Mapped[str | None]
    precision: Mapped[int | None]
    scale: Mapped[int | None]
    allowed_values: Mapped[list] = mapped_column(JSON)
    format_description: Mapped[str]
    mappings: Mapped[list["Mapping"]] = relationship(cascade="all, delete-orphan", lazy="selectin")
    __table_args__ = (Index("uq_domain_name", "name", unique=True),)


class Mapping(Base):
    __tablename__ = "domain_mappings"
    domain_id: Mapped[str] = mapped_column(ForeignKey("domains.id"), primary_key=True)
    dbms: Mapped[str] = mapped_column(primary_key=True)
    verified_version: Mapped[str]
    physical_type: Mapped[str]
    length: Mapped[int | None]
    precision: Mapped[int | None]
    scale: Mapped[int | None]
    conditions: Mapped[str]
    verification: Mapped[str]


class Term(Record, Base):
    __tablename__ = "terms"
    physical_name: Mapped[str]
    domain_id: Mapped[str] = mapped_column(ForeignKey("domains.id"), index=True)
    synonyms: Mapped[list] = mapped_column(JSON)
    usage_notes: Mapped[str]
    replacement_term_id: Mapped[str | None] = mapped_column(ForeignKey("terms.id"))
    domain: Mapped[Domain] = relationship(lazy="selectin")
    words: Mapped[list["TermWord"]] = relationship(
        cascade="all, delete-orphan", order_by="TermWord.position", lazy="selectin"
    )
    __table_args__ = (
        Index("uq_term_name", "name", unique=True),
        Index("uq_term_physical", text("lower(physical_name)"), unique=True),
    )


class TermWord(Base):
    __tablename__ = "term_words"
    term_id: Mapped[str] = mapped_column(ForeignKey("terms.id"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[str] = mapped_column(ForeignKey("words.id"), index=True)
    word: Mapped[Word] = relationship(lazy="selectin")


class LookupKey(Base):
    __tablename__ = "lookup_keys"
    kind: Mapped[str] = mapped_column(String(24), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    record_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    value: Mapped[str | None]
    __table_args__ = (Index("ix_lookup_keys_record_id", "record_id"),)


class PublicMyDataEntry(Base):
    __tablename__ = "public_mydata_entries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str]
    name: Mapped[str]
    organization: Mapped[str]
    as_of: Mapped[str]
    code: Mapped[str | None]
    detail_organization: Mapped[str | None]
    categories: Mapped[list] = mapped_column(JSON)
    members: Mapped[list] = mapped_column(JSON)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    revision: Mapped[int]
    kind: Mapped[str]
    record_id: Mapped[str]
    actor: Mapped[str]
    reason: Mapped[str]
    occurred_at: Mapped[str] = mapped_column(default=now)
    before: Mapped[dict | None] = mapped_column(JSON)
    after: Mapped[dict] = mapped_column(JSON)


class User(Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(primary_key=True)
    password_hash: Mapped[str]
    role: Mapped[str]


class Credential(Base):
    __tablename__ = "credentials"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    id: Mapped[str] = mapped_column(unique=True)
    owner: Mapped[str] = mapped_column(ForeignKey("users.username"))
    scope: Mapped[str]
    label: Mapped[str]
    expires_at: Mapped[int | None]
    revoked: Mapped[bool] = mapped_column(default=False)


class McpAccessRequest(Base):
    __tablename__ = "mcp_access_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    claim_digest: Mapped[str] = mapped_column(String(64))
    applicant: Mapped[str]
    contact: Mapped[str]
    purpose: Mapped[str]
    created_at: Mapped[int] = mapped_column(BigInteger)
    decision: Mapped[str]
    reviewed_by: Mapped[str | None] = mapped_column(ForeignKey("users.username"))
    reviewed_at: Mapped[int | None] = mapped_column(BigInteger)
    expires_in_days: Mapped[int | None]
    claimed_at: Mapped[int | None] = mapped_column(BigInteger)
    token_digest: Mapped[str | None] = mapped_column(String(64), unique=True)
    expires_at: Mapped[int | None] = mapped_column(BigInteger)
    revoked_at: Mapped[int | None] = mapped_column(BigInteger)
    revoked_by: Mapped[str | None] = mapped_column(ForeignKey("users.username"))


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./local.db")
engine = create_engine(DATABASE_URL, pool_pre_ping=True)
Session = sessionmaker(engine, expire_on_commit=False)

if engine.dialect.name == "sqlite":
    from sqlalchemy import event

    @event.listens_for(engine, "connect")
    def sqlite_options(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
