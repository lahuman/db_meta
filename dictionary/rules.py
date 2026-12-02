import re
import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator


Status = Literal["DRAFT", "ACTIVE", "DEPRECATED"]
Kind = Literal["words", "terms", "domains"]
DDL_DBMS = ("postgresql", "oracle", "mysql")


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class RecordInput(Input):
    name: str = Field(min_length=1, max_length=200)
    definition: str = Field(min_length=1, max_length=4000)
    status: Status = "DRAFT"
    source: str = "INTERNAL"


class WordInput(RecordInput):
    english_name: str = Field(min_length=1, max_length=200)
    abbreviation: str = Field(pattern=r"^[a-z][a-z0-9]*$", max_length=50)
    synonyms: list[str] = Field(default_factory=list, max_length=100)
    forbidden_aliases: dict[str, str] = Field(default_factory=dict)
    is_type_word: bool = False


def _validate_physical_precision(value: int | None, info: ValidationInfo) -> int | None:
    physical_type = info.data.get("physical_type")
    if value == 0 and physical_type is not None:
        if pg_type(physical_type, precision=value) not in {("timestamp", 0), ("timestamptz", 0)}:
            raise ValueError("정밀도 0은 timestamp 또는 timestamptz에만 사용할 수 있습니다.")
    return value


class MappingInput(Input):
    dbms: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    verified_version: str = Field(min_length=1)
    physical_type: str = Field(min_length=1, max_length=200)
    length: int | None = Field(default=None, gt=0)
    precision: int | None = Field(default=None, ge=0)
    scale: int | None = Field(default=None, ge=0)
    conditions: str = ""
    verification: Literal["VERIFIED", "CONDITIONAL", "UNVERIFIED"] = "UNVERIFIED"

    validate_precision = field_validator("precision")(_validate_physical_precision)


class DomainInput(RecordInput):
    logical_type: Literal["STRING", "INTEGER", "DECIMAL", "BOOLEAN", "DATE", "LOCAL_DATETIME", "INSTANT"]
    length: int | None = Field(default=None, gt=0)
    length_unit: Literal["CHAR", "BYTE"] | None = None
    precision: int | None = Field(default=None, gt=0, le=1000)
    scale: int | None = Field(default=None, ge=0)
    allowed_values: list[str] = Field(default_factory=list, max_length=100)
    format_description: str = ""
    mappings: list[MappingInput] = Field(default_factory=list, max_length=30)


class TermInput(RecordInput):
    physical_name: str = Field(min_length=1, max_length=200)
    domain_id: str = Field(min_length=1)
    word_ids: list[str] = Field(min_length=1, max_length=30)
    synonyms: list[str] = Field(default_factory=list, max_length=100)
    usage_notes: str = ""
    replacement_term_id: str | None = None


INPUTS = {"words": WordInput, "domains": DomainInput, "terms": TermInput}


class Column(Input):
    table: str = Field(default="", max_length=200)
    logical_name: str | None = Field(default=None, min_length=1, max_length=200)
    physical_name: str = Field(min_length=1, max_length=200)
    physical_type: str = Field(min_length=1, max_length=200)
    term_id: str | None = None
    quoted: bool = False
    length: int | None = Field(default=None, gt=0)
    precision: int | None = Field(default=None, ge=0)
    scale: int | None = Field(default=None, ge=0)

    validate_precision = field_validator("precision")(_validate_physical_precision)


class RuleError(ValueError):
    def __init__(self, code, message, details=None, status=422):
        super().__init__(message)
        self.code, self.details, self.status = code, details, status


def normalize(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def compose(words, naming):
    name = "_".join(word.abbreviation for word in words)
    return name.upper() if naming == "upper" else name.lower()


PG_RESERVED = frozenset("""all analyse analyze and any array as asc asymmetric authorization binary both case cast check collate
collation column concurrently constraint create cross current_catalog current_date current_role
current_schema current_time current_timestamp current_user default deferrable desc distinct do else end
except false fetch for foreign freeze from full grant group having ilike in initially inner intersect into is
isnull join lateral leading left like limit localtime localtimestamp natural not notnull null offset on only
or order outer overlaps placing primary references returning right select session_user similar some symmetric
system_user table tablesample then to trailing true union unique user using variadic verbose when where window with""".split())


def identifier_issue(name, naming, quoted):
    pattern = r"[A-Z][A-Z0-9]*(?:_[A-Z][A-Z0-9]*)*" if naming == "upper" else r"[a-z][a-z0-9]*(?:_[a-z][a-z0-9]*)*"
    if len(name.encode("utf-8")) > 63:
        return "IDENTIFIER_LENGTH"
    if not re.fullmatch(pattern, name):
        return "IDENTIFIER_STYLE"
    if not quoted and name.lower() in PG_RESERVED:
        return "RESERVED_IDENTIFIER"
    if naming == "upper" and not quoted:
        return "QUOTING_REQUIRED"
    return None


PG_TYPES = {
    "varchar": "varchar", "character varying": "varchar",
    "char": "char", "character": "char", "text": "text",
    "int": "integer", "int4": "integer", "integer": "integer",
    "smallint": "smallint", "int2": "smallint", "bigint": "bigint", "int8": "bigint",
    "numeric": "numeric", "decimal": "numeric", "bool": "boolean", "boolean": "boolean",
    "date": "date", "timestamp": "timestamp", "timestamp without time zone": "timestamp",
    "timestamptz": "timestamptz", "timestamp with time zone": "timestamptz",
}


def pg_type(value, length=None, precision=None, scale=None):
    match = re.fullmatch(
        r"([a-z][a-z0-9 ]*?)(?:\s*\(\s*(\d{1,9})(?:\s*,\s*(\d{1,9}))?\s*\))?( with(?:out)? time zone)?",
        " ".join(value.lower().split()),
    )
    if not match:
        return None
    name, first, second, suffix = match.groups()
    base = PG_TYPES.get(name + (suffix or ""))
    a, b = (int(first) if first else None), (int(second) if second else None)
    if base in {"varchar", "char"}:
        if b is not None or precision is not None or scale is not None or (a is not None and length not in {None, a}):
            return None
        size = a if a is not None else length
        if size is not None and not 1 <= size <= 10_485_760:
            return None
        return (base, size if size is not None else (1 if base == "char" else None))
    if base in {"numeric", "timestamp", "timestamptz"}:
        if length is not None or (a is not None and precision not in {None, a}) or (b is not None and scale not in {None, b}):
            return None
        size = a if a is not None else precision
        digits = b if b is not None else scale
        if base != "numeric":
            return (base, 6 if size is None else size) if digits is None and (size is None or size <= 6) else None
        if first is not None and second is None and scale not in {None, 0}:
            return None
        if size is None:
            return (base,) if digits is None else None
        return (base, size, digits or 0) if 1 <= size <= 1000 and (digits or 0) <= 1000 else None
    return (base,) if base and all(v is None for v in (a, b, length, precision, scale)) else None


def validate_domain(data):
    logical = data.logical_type
    if (data.length is not None) != (data.length_unit is not None) or (data.length is not None and logical != "STRING"):
        raise RuleError("DOMAIN_LENGTH", "문자열 도메인에 길이와 단위(CHAR 또는 BYTE)를 함께 입력하세요.")
    if data.precision is not None and logical != "DECIMAL":
        raise RuleError("DOMAIN_PRECISION", "정밀도는 DECIMAL 도메인에 입력하세요.")
    if data.scale is not None and (data.precision is None or data.scale > data.precision):
        raise RuleError("DOMAIN_SCALE", "소수 자릿수는 정밀도 이하로 입력하세요.")
    if len({m.dbms for m in data.mappings}) != len(data.mappings):
        raise RuleError("DUPLICATE_MAPPING", "DBMS별 매핑을 하나만 입력하세요.")
    if len(set(data.allowed_values)) != len(data.allowed_values):
        raise RuleError("DOMAIN_VALUES", "허용값 목록에 중복 값이 있습니다.")
    if data.length is not None:
        for value in data.allowed_values:
            size = len(value.encode("utf-8")) if data.length_unit == "BYTE" else len(value)
            if size > data.length:
                raise RuleError("DOMAIN_VALUES", "허용값이 지정한 길이를 초과합니다.")
    for mapping in data.mappings:
        if mapping.dbms != "postgresql" or mapping.verification != "VERIFIED":
            continue
        actual = pg_type(mapping.physical_type, mapping.length, mapping.precision, mapping.scale)
        compatible = {
            "STRING": {("varchar", data.length), ("char", data.length)} if data.length else {("text",), ("varchar", None)},
            "INTEGER": {("smallint",), ("integer",), ("bigint",)},
            "DECIMAL": {("numeric", data.precision, data.scale or 0)} if data.precision else {("numeric",)},
            "BOOLEAN": {("boolean",)}, "DATE": {("date",)},
            "LOCAL_DATETIME": {("timestamp", n) for n in range(7)},
            "INSTANT": {("timestamptz", n) for n in range(7)},
        }
        if actual not in compatible[logical] or data.length_unit == "BYTE":
            raise RuleError("MAPPING_SEMANTICS", "PostgreSQL 타입이 논리 제약을 보존하는지 확인하세요. 외부 조건이 필요하면 CONDITIONAL을 사용하세요.")
