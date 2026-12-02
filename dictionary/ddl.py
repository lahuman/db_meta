import re

from pglast import ast, parse_sql
from pglast.parser import ParseError
from pglast.stream import RawStream
from sqlglot import Dialect, exp
from sqlglot.errors import ParseError as DialectParseError, TokenError

from dictionary.rules import PG_TYPES, Column, RuleError, pg_type


_TYPES = {
    "oracle": {
        "char": "char", "character": "char", "varchar": "varchar2", "varchar2": "varchar2",
        "nchar": "nchar", "nvarchar2": "nvarchar2", "number": "number", "numeric": "number",
        "decimal": "number", "dec": "number", "int": "integer", "integer": "integer",
        "smallint": "smallint", "date": "date", "timestamp": "timestamp", "boolean": "boolean",
        "clob": "clob", "nclob": "nclob", "blob": "blob", "binary_float": "binary_float", "binary_double": "binary_double",
    },
    "mysql": {
        "char": "char", "character": "char", "varchar": "varchar", "decimal": "decimal",
        "dec": "decimal", "numeric": "decimal", "fixed": "decimal", "int": "integer", "integer": "integer",
        "tinyint": "tinyint", "smallint": "smallint", "mediumint": "mediumint", "bigint": "bigint",
        "bool": "boolean", "boolean": "boolean", "date": "date", "datetime": "datetime",
        "timestamp": "timestamp", "text": "text", "mediumtext": "mediumtext", "longtext": "longtext",
        "blob": "blob", "binary": "binary", "varbinary": "varbinary", "bit": "bit", "json": "json",
        "float": "float", "double": "double",
    },
}
_TYPE = re.compile(
    r"([a-z][a-z0-9_]*)(?:\s*\(\s*(\d{1,9})(?:\s*,\s*(-?\d{1,9})|\s+(char|byte))?\s*\))?(?: (unsigned))?"
)
_TABLE_CONSTRAINTS = (exp.Constraint, exp.PrimaryKey, exp.ForeignKey, exp.UniqueColumnConstraint,
                      exp.CheckColumnConstraint, exp.IndexColumnConstraint)


def type_signature(target, value, length=None, precision=None, scale=None):
    if target == "postgresql":
        return pg_type(value, length, precision, scale)
    match = _TYPE.fullmatch(" ".join(value.casefold().split()))
    if not match:
        return None
    name, size, digits, unit, unsigned = match.groups()
    base = _TYPES[target].get(name)
    if base is None or (unit and target != "oracle") or (unsigned and target != "mysql"):
        return None
    width = int(size) if size is not None else None
    fraction = int(digits) if digits is not None else None
    if base in {"char", "varchar", "varchar2", "nchar", "nvarchar2", "binary", "varbinary", "bit"}:
        if (fraction is not None or precision is not None or scale is not None or unsigned
                or (unit and base not in {"char", "varchar2"})):
            return None
        if width is not None and length not in (None, width):
            return None
        width = width if width is not None else length
        if width is None and base in {"char", "nchar", "binary", "bit"}:
            width = 1
        if target == "oracle":
            minimum, maximum = 1, 2000 if base in {"char", "nchar"} else 32767
        else:
            minimum, maximum = (1, 64) if base == "bit" else (0, 255 if base in {"char", "binary"} else 65535)
        return (base, width, unit) if width is not None and minimum <= width <= maximum else None
    if unit or length is not None:
        return None
    if base in {"number", "decimal", "timestamp", "datetime"}:
        if (width is not None and precision not in (None, width)) or (fraction is not None and scale not in (None, fraction)):
            return None
        if size is not None and digits is None and scale not in (None, 0):
            return None
        width = width if width is not None else precision
        fraction = fraction if fraction is not None else scale
        if base in {"timestamp", "datetime"}:
            default, maximum = (6, 9) if target == "oracle" else (0, 6)
            width = width if width is not None else default
            return (base, width) if fraction is None and not unsigned and 0 <= width <= maximum else None
        if base == "decimal" and width is None:
            width = 10
        if width is None:
            return (base,) if fraction is None and not unsigned else None
        fraction = fraction if fraction is not None else 0
        if target == "oracle":
            return (base, width, fraction) if 1 <= width <= 38 and -84 <= fraction <= 127 else None
        return (base, width, fraction, unsigned) if 1 <= width <= 65 and 0 <= fraction <= min(width, 30) else None
    if precision is not None or scale is not None:
        return None
    if width is None and not unsigned:
        return (base,)
    if target == "mysql" and base in {"tinyint", "smallint", "mediumint", "integer", "bigint", "float", "double"}:
        return (base, width, fraction, unsigned)
    return None


def _physical_type(node):
    if node is None or node.arrayBounds or node.setof or node.pct_type:
        raise RuleError("UNSUPPORTED_DDL_TYPE", "스칼라 PostgreSQL 기본 타입으로 컬럼을 정의하세요.")
    names = tuple(part.sval for part in node.names or ())
    modifiers = node.typmods or ()
    if len(names) not in {1, 2} or (len(names) == 2 and names[0] != "pg_catalog"):
        raise RuleError("UNSUPPORTED_DDL_TYPE", "사용자 정의 타입은 DDL 입력에서 지원하지 않습니다.")
    name = names[-1]
    # The parser represents SQL CHAR(n) as bpchar with a length.
    if name == "bpchar" and modifiers:
        name = "char"
    elif name == "char" or name not in PG_TYPES:
        raise RuleError("UNSUPPORTED_DDL_TYPE", "사전이 지원하는 PostgreSQL 기본 타입을 사용하세요.")
    if not modifiers:
        return name
    if any(not isinstance(item, ast.A_Const) or not isinstance(item.val, ast.Integer) for item in modifiers):
        raise RuleError("UNSUPPORTED_DDL_TYPE", "타입 길이와 정밀도에는 정수 리터럴을 사용하세요.")
    return f"{name}({','.join(str(item.val.ival) for item in modifiers)})"


def extract_columns(ddl, target="postgresql"):
    if "\x00" in ddl:
        raise RuleError("INVALID_DDL", "DDL에는 NUL 문자를 사용할 수 없습니다.")
    if target != "postgresql":
        return _extract_dialect_columns(ddl, target)
    try:
        statements = parse_sql(ddl)
    except ParseError as error:
        raise RuleError("INVALID_DDL", "PostgreSQL CREATE TABLE 문법을 확인하세요.") from error
    if not 1 <= len(statements) <= 100:
        raise RuleError("UNSUPPORTED_DDL", "CREATE TABLE 문을 1개 이상, 최대 100개 제출하세요.")

    columns = []
    for raw in statements:
        table = raw.stmt
        if not isinstance(table, ast.CreateStmt) or table.inhRelations or table.ofTypename or table.partbound:
            raise RuleError("UNSUPPORTED_DDL", "컬럼을 직접 선언한 CREATE TABLE 문만 제출하세요.")
        table_name = RawStream()(table.relation)
        start = len(columns)
        for element in table.tableElts or ():
            if isinstance(element, ast.Constraint):
                continue
            if not isinstance(element, ast.ColumnDef):
                raise RuleError("UNSUPPORTED_DDL", "LIKE 등 외부 구조 참조 대신 컬럼을 직접 선언하세요.")
            name = element.colname
            if name != name.strip():
                raise RuleError("UNSUPPORTED_DDL", "컬럼명 앞뒤의 공백을 제거하세요.")
            columns.append(Column(
                table=table_name, physical_name=name, physical_type=_physical_type(element.typeName),
                quoted=ddl.startswith(('"', 'U&"', 'u&"'), element.location),
            ))
        if len(columns) == start or len(columns) > 500:
            raise RuleError("UNSUPPORTED_DDL", "각 테이블에 컬럼을 선언하고 전체 컬럼은 최대 500개로 제한하세요.")
    return columns


def _extract_dialect_columns(ddl, target):
    if target == "mysql" and "/*!" in ddl:
        raise RuleError("UNSUPPORTED_DDL", "MySQL 실행 가능한 주석 없이 CREATE TABLE 문을 제출하세요.")
    dialect = Dialect.get_or_raise(target)
    try:
        tokens = dialect.tokenize(ddl)
        statements = [stmt for stmt in dialect.parser().parse(tokens, ddl) if stmt is not None]
    except (DialectParseError, TokenError, RecursionError) as error:
        raise RuleError("INVALID_DDL", "대상 DBMS의 CREATE TABLE 문법을 확인하세요.") from error
    if not 1 <= len(statements) <= 100:
        raise RuleError("UNSUPPORTED_DDL", "CREATE TABLE 문을 1개 이상, 최대 100개 제출하세요.")

    next_token = {token.end: following for token, following in zip(tokens, tokens[1:])}
    columns = []
    for statement in statements:
        schema = statement.this
        if (not isinstance(statement, exp.Create) or statement.kind != "TABLE" or statement.expression is not None
                or not isinstance(schema, exp.Schema) or not isinstance(schema.this, exp.Table)):
            raise RuleError("UNSUPPORTED_DDL", "컬럼을 직접 선언한 CREATE TABLE 문만 제출하세요.")
        table_name = schema.this.sql(dialect=target)
        start = len(columns)
        for element in schema.expressions:
            if isinstance(element, _TABLE_CONSTRAINTS):
                continue
            if not isinstance(element, exp.ColumnDef) or not isinstance(element.this, exp.Identifier):
                raise RuleError("UNSUPPORTED_DDL", "LIKE 등 외부 구조 참조 대신 컬럼을 직접 선언하세요.")
            name = element.name
            if not 1 <= len(name) <= 200 or name != name.strip():
                raise RuleError("UNSUPPORTED_DDL", "공백으로 시작하거나 끝나지 않는 1~200자 컬럼명을 사용하세요.")
            type_token = next_token.get(element.this.meta.get("end"))
            kind = element.kind
            try:
                physical_type = kind.sql(dialect=target) if isinstance(kind, exp.DataType) and not kind.args.get("nested") else ""
            except RecursionError as error:
                raise RuleError("UNSUPPORTED_DDL_TYPE", "스칼라 기본 타입으로 컬럼을 정의하세요.") from error
            if (not type_token or type_token.text.casefold() not in _TYPES[target]
                    or not type_signature(target, physical_type)
                    or kind.this in {exp.DType.TIMESTAMPTZ, exp.DType.TIMESTAMPLTZ}
                    or any(isinstance(constraint.kind, exp.ZeroFillColumnConstraint)
                           or isinstance(constraint.kind, exp.CharacterSetColumnConstraint)
                           and constraint.kind.name.casefold() == "binary" for constraint in element.constraints)):
                raise RuleError("UNSUPPORTED_DDL_TYPE", "대상 DBMS의 지원되는 스칼라 기본 타입으로 컬럼을 정의하세요.")
            columns.append(Column(table=table_name, physical_name=name, physical_type=physical_type,
                                  quoted=bool(element.this.args.get("quoted"))))
        if len(columns) == start or len(columns) > 500:
            raise RuleError("UNSUPPORTED_DDL", "각 테이블에 컬럼을 선언하고 전체 컬럼은 최대 500개로 제한하세요.")
    return columns
