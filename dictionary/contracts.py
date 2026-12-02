from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from dictionary.rules import DDL_DBMS, Column, Input, Kind, Status

Dbms = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=40)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]
CodeStyle = Literal["lowerCamel", "upperCamel", "snake"]


class Target(Input):
    target_dbms: Dbms = "postgresql"


class Revision(Input):
    expected_revision: int | None = Field(default=None, ge=0)


class Search(Revision):
    kind: Literal["words", "terms", "domains", "mydata_items", "mydata_bundles"] | None = None
    source: Name | None = Field(default=None, description="출처 코드. 공공 마이데이터는 PUBLIC_MYDATA")
    q: str = Field(default="", max_length=200)
    status: Status | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    sort: Literal["name", "physical_name", "abbreviation", "logical_type", "postgresql_type", "definition", "status", "source"] = "name"
    descending: bool = False


class TermQuery(Revision, Target):
    term_id: str
    code_style: CodeStyle = "lowerCamel"


class DomainQuery(Revision, Target):
    domain_id: str


class Resolve(Revision, Target):
    logical_names: list[Name] = Field(min_length=1, max_length=100)
    code_style: CodeStyle = "lowerCamel"


class ResolveCodeNames(Revision, Target):
    code_names: list[Name] = Field(min_length=1, max_length=100)
    code_style: CodeStyle = "lowerCamel"


class Table(Input):
    name: Name
    columns: list["Column"] = Field(min_length=1, max_length=500)


class Validate(Revision, Target):
    columns: list[Column] = Field(default_factory=list, max_length=500)
    tables: list[Table] = Field(default_factory=list, max_length=100)
    ddl: str | None = Field(default=None, min_length=1, max_length=100_000, description="PostgreSQL, Oracle 또는 MySQL CREATE TABLE SQL")

    @model_validator(mode="after")
    def check_columns(self):
        if sum((bool(self.columns), bool(self.tables), self.ddl is not None)) != 1 or sum(len(table.columns) for table in self.tables) > 500:
            raise ValueError("columns, tables, ddl 중 하나로 최대 500개 컬럼을 제출하세요.")
        if self.ddl is not None and self.target_dbms not in DDL_DBMS:
            raise ValueError("DDL 입력은 PostgreSQL, Oracle, MySQL을 지원합니다.")
        return self


class Change(Input):
    kind: Kind
    id: str | None = None
    record_version: int | None = Field(default=None, ge=1)
    data: dict

    @model_validator(mode="after")
    def check_version(self):
        if bool(self.id) != bool(self.record_version):
            raise ValueError("수정에 id와 record_version이 필요합니다.")
        return self


class Edit(Revision):
    changes: list[Change] = Field(default_factory=list, max_length=500)
    reason: Name
    confirmation: str | None = None
    naming: Literal["lower", "upper"] | None = None


class CsvImport(Revision):
    kind: Kind
    content: str = Field(max_length=1_000_000)
    reason: Name
    confirmation: str | None = None


class ReleaseSnapshot(Input):
    workbook_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    counts: dict[Kind, int]
    words: list[dict] = Field(min_length=1, max_length=10_000)
    domains: list[dict] = Field(min_length=1, max_length=2_000)
    terms: list[dict] = Field(min_length=1, max_length=30_000)

    @model_validator(mode="after")
    def check_counts(self):
        if self.counts != {kind: len(getattr(self, kind)) for kind in ("words", "domains", "terms")}:
            raise ValueError("공식 개정판의 전체 항목 수와 변환된 데이터의 항목 수가 일치해야 합니다.")
        return self


class PublicRelease(Input):
    release: str = Field(pattern=r"^MOIS_[0-9]{4}_(0[1-9]|1[0-2])$")
    snapshot: ReleaseSnapshot


class PublicReleaseApproval(PublicRelease):
    expected_revision: int = Field(ge=0)
    confirmation: str = Field(pattern=r"^[a-f0-9]{64}$")
    selected: list[tuple[Kind, Name]] = Field(min_length=1, max_length=30_000)
    reason: Name
