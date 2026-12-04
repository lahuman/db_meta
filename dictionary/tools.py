from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from dictionary.contracts import CodeStyle, DomainQuery, Resolve, ResolveCodeNames, Search, Target, TermQuery, Validate
from dictionary.ddl import extract_columns
from dictionary.models import Domain, Mapping
from dictionary.rules import DDL_DBMS
from dictionary.service import dictionary, envelope, mapping_for, public_record, record, resolve, resolve_code_names, search, snapshot, term_detail, validate


GUIDE = (
    "get_standard_policy로 대상 DBMS와 revision을 확인하고 이후 expected_revision을 전달합니다.",
    "resolve_terms로 논리명을 일괄 해석하고 업무 정의가 맞는 활성 등록 용어의 정식명을 사용합니다.",
    "공공 마이데이터 공개 목록은 search_dictionary의 source=PUBLIC_MYDATA로 조회합니다. 용어 해석과 SQL 검증에는 등록된 표준용어를 사용합니다.",
    "등록 물리명과 DBMS 타입, 길이, 정밀도, 스케일을 유지합니다.",
    "후보·모호함·미등록·사용 중지·매핑 누락을 미해결로 보고합니다.",
    "기존 컬럼과 차이를 보고하고 이름 변경 및 데이터 마이그레이션 영향은 별도로 검토합니다.",
    "코드에는 code_name을, SQL과 ORM의 DB 컬럼 매핑에는 physical_name을 사용합니다. 기존 코드 이름은 resolve_code_names로 역조회합니다.",
    "PK, FK, NULL, 기본값, 자동증가는 업무 요구와 기존 스키마를 근거로 결정합니다.",
    "생성한 PostgreSQL, Oracle, MySQL CREATE TABLE DDL 또는 구조화 컬럼 정의로 validate_schema를 호출합니다.",
    "Oracle·MySQL의 검증은 저장된 타입과의 비교입니다. 매핑 조건과 실제 엔진 호환성은 별도로 확인합니다.",
    "FAIL은 수정 후 다시 검증하며, INCOMPLETE는 미확인 항목을 보고합니다.",
    "REVISION_MISMATCH이면 다시 조회하고 생성 결과를 재검토합니다.",
    "연결 실패, 미검증 및 미해결 항목이 있는 결과는 표준 검증 완료로 보고할 수 없습니다.",
    "최종 보고에 term_id, domain_id, 물리명, 타입, revision, 검증 결과 및 미해결 항목을 기록합니다.",
)


Result = TypeVar("Result")


class Envelope(BaseModel, Generic[Result]):
    schema_version: str
    dictionary_revision: int
    result: Result
    warnings: list[str]


class Detail(BaseModel):
    model_config = ConfigDict(extra="allow")
    id: str
    name: str
    definition: str
    status: str
    record_version: int


class PolicyResult(BaseModel):
    naming: Literal["lower", "upper"]
    target_dbms: str
    validated_dbms: list[str]
    stored_dbms: list[str]
    mapping_storage: str
    identifier_bytes: int | None
    quote_uppercase: bool
    guide: list[str]


class BundleMember(BaseModel):
    name: str
    organization: str


class SearchItem(Detail):
    source: str
    source_url: str | None = Field(default=None, exclude_if=lambda value: value is None)
    source_as_of: str | None = Field(default=None, exclude_if=lambda value: value is None)
    organization: str | None = Field(default=None, exclude_if=lambda value: value is None)
    bundle_code: str | None = Field(default=None, exclude_if=lambda value: value is None)
    detail_organization: str | None = Field(default=None, exclude_if=lambda value: value is None)
    categories: list[str] | None = Field(default=None, exclude_if=lambda value: value is None)
    members: list[BundleMember] | None = Field(default=None, exclude_if=lambda value: value is None)


class SearchResult(BaseModel):
    items: list[SearchItem]
    page: int
    page_size: int
    total: int
    next_page: int | None
    alias_status: str | None
    alias_targets: list[str]


class DomainResult(Detail):
    domain_id: str
    logical_type: str
    mappings: list[dict[str, Any]]
    mapping_status: str
    target_dbms: str


class TermResult(Detail):
    term_id: str
    logical_name: str
    physical_name: str
    code_name: str | None
    code_style: CodeStyle
    ready_for_code_naming: bool
    domain_id: str
    domain: Detail
    words: list[Detail]
    usage_notes: str | None = Field(default=None, exclude_if=lambda value: value is None)
    ready_for_generation: bool
    mapping_status: str
    target_dbms: str


class Resolution(BaseModel):
    model_config = ConfigDict(extra="allow")
    input: str
    status: Literal["EXACT_MATCH", "ALIAS_MATCH", "CANDIDATE", "AMBIGUOUS", "NOT_FOUND", "DEPRECATED"]
    reason: str
    mapping_status: str
    ready_for_generation: bool
    ready_for_code_naming: bool = False
    term: TermResult | None = Field(default=None, exclude_if=lambda value: value is None)
    terms: list[TermResult] | None = Field(default=None, exclude_if=lambda value: value is None)


class Violation(BaseModel):
    rule_code: str
    table: str
    column: str
    expected: Any
    actual: Any
    guidance: str
    severity: Literal["FAIL", "INCOMPLETE"]


class ValidationResult(BaseModel):
    status: Literal["PASS", "FAIL", "INCOMPLETE"]
    violations: list[Violation]
    applied: list[dict[str, str]]
    scope: str


TOOLS = {
    "get_standard_policy": (Target, Envelope[PolicyResult], "명명규칙, 지원 DBMS, 사전 revision과 에이전트 지침을 조회합니다."),
    "search_dictionary": (Search, Envelope[SearchResult], "출처 코드별로 표준사전 또는 공공 마이데이터의 본인정보·묶음정보 공개 목록을 검색합니다."),
    "get_term": (TermQuery, Envelope[TermResult], "용어 ID의 순서 있는 단어 구성과 연결 도메인 및 대상 매핑을 조회합니다."),
    "get_domain": (DomainQuery, Envelope[DomainResult], "도메인 ID의 논리 제약과 DBMS별 물리 타입을 조회합니다."),
    "resolve_terms": (Resolve, Envelope[list[Resolution]], "여러 논리명을 등록 용어, 동의어 또는 조합 후보로 해석합니다."),
    "resolve_code_names": (ResolveCodeNames, Envelope[list[Resolution]], "camelCase, PascalCase 또는 snake_case 이름에서 등록 표준용어를 역조회합니다."),
    "validate_schema": (Validate, Envelope[ValidationResult], "구조화 컬럼 또는 PostgreSQL·Oracle·MySQL CREATE TABLE의 컬럼명과 물리 타입을 사전 기준으로 검증합니다."),
}


def run(name, request, *, public_only=False):
    with dictionary(expected_revision=getattr(request, "expected_revision", None)) as (db, policy):
        target = getattr(request, "target_dbms", "postgresql")
        if name == "get_standard_policy":
            mappings = select(Mapping.dbms).distinct().order_by(Mapping.dbms)
            if public_only:
                mappings = mappings.where(Mapping.domain_id.in_(select(Domain.id).where(public_record(Domain))))
            result = {"naming": policy.naming, "target_dbms": target, "validated_dbms": list(DDL_DBMS),
                      "stored_dbms": list(db.scalars(mappings)),
                      "mapping_storage": "additional DBMS accepted", "identifier_bytes": 63 if target == "postgresql" else None,
                      "quote_uppercase": target == "postgresql" and policy.naming == "upper", "guide": GUIDE}
        elif name == "search_dictionary":
            result = search(db, **request.model_dump(exclude={"expected_revision"}), public_only=public_only)
        elif name == "get_term":
            term = record(db, "terms", request.term_id, public_only=public_only)
            result = term_detail(term, target, request.code_style, public_only=public_only)
        elif name == "get_domain":
            domain = record(db, "domains", request.domain_id, public_only=public_only)
            result = {**snapshot(domain, public_only=public_only), "domain_id": domain.id,
                      **mapping_for(domain, target, public_only=public_only)}
        elif name == "resolve_terms":
            result = resolve(db, policy, request.logical_names, target, request.code_style, public_only=public_only)
        elif name == "resolve_code_names":
            result = resolve_code_names(db, request.code_names, target, request.code_style, public_only=public_only)
        else:
            if request.ddl is not None:
                columns = extract_columns(request.ddl, target)
            else:
                columns = request.columns or [column.model_copy(update={"table": table.name}) for table in request.tables for column in table.columns]
            result = validate(db, policy, columns, target, public_only=public_only)
        return envelope(policy, result)
