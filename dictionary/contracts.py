from typing import Annotated, Literal

from pydantic import Field, StringConstraints, model_validator

from dictionary.rules import Column, Input, Kind, Status

Dbms = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=40)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=200, strip_whitespace=True)]


class Target(Input):
    target_dbms: Dbms = "postgresql"


class Revision(Input):
    expected_revision: int | None = Field(default=None, ge=0)


class Search(Revision):
    kind: Kind | None = None
    q: str = Field(default="", max_length=200)
    status: Status | None = None
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=25, ge=1, le=100)
    sort: Literal["name", "physical_name", "abbreviation", "logical_type", "postgresql_type", "definition", "status", "source"] = "name"
    descending: bool = False


class TermQuery(Revision, Target):
    term_id: str


class DomainQuery(Revision, Target):
    domain_id: str


class Resolve(Revision, Target):
    logical_names: list[Name] = Field(min_length=1, max_length=100)


class Table(Input):
    name: Name
    columns: list["Column"] = Field(min_length=1, max_length=500)


class Validate(Revision, Target):
    columns: list[Column] = Field(default_factory=list, max_length=500)
    tables: list[Table] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def check_columns(self):
        if bool(self.columns) == bool(self.tables) or sum(len(table.columns) for table in self.tables) > 500:
            raise ValueError("columns 또는 tables 중 하나로 최대 500개 컬럼을 제출하세요.")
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
