from pglast import ast, parse_sql
from pglast.parser import ParseError
from pglast.stream import RawStream

from dictionary.rules import PG_TYPES, Column, RuleError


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


def extract_columns(ddl):
    if "\x00" in ddl:
        raise RuleError("INVALID_DDL", "DDL에는 NUL 문자를 사용할 수 없습니다.")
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
