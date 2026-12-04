# 에이전트 표준 사용 가이드

## 연결

### 외부 사용자

1. 서비스의 **외부 MCP 사용 신청** 화면(`/?connect=1`)에서 이름, 연락 이메일, 사용 목적을 입력하고 신청 확인 코드를 보관합니다.
2. **신청 확인**에서 코드를 입력해 검토 결과를 확인합니다. 승인일로부터 7일 안에 **연결 토큰 받기**를 선택해 토큰을 복사합니다. 승인 시 기본 유효기간은 30일이며 토큰을 받은 시각부터 계산합니다.
3. 화면에 표시된 MCP 서버 주소와 토큰을 에이전트에 등록합니다. **MCP 연결 확인**을 누르면 사전 리비전과 명명규칙을 확인할 수 있습니다. 웹의 **통합검색**에서도 발급받은 토큰으로 표준 사전을 조회할 수 있습니다.

관리자는 **에이전트 연결 → 외부 MCP 신청 관리**에서 승인 기간을 선택하고 신청을 승인하거나 거절합니다. **접근 폐기**를 하면 발급된 토큰은 즉시 효력을 잃습니다. 신청자는 확인 코드로 처리 결과를 직접 확인합니다. 토큰의 범위는 `standards:read`이며, 표준용어 등록과 수정은 관리자 웹 계정으로 수행합니다.

신청으로 발급된 토큰은 공개 마이데이터와 공개 승인된 활성 표준만 조회합니다. 표준은 공식 초기 등록과 공공 표준 개정판 승인에서 공개됩니다. 일반 편집으로 수정한 항목은 공개 승인에서 제외됩니다. 용어의 단어 또는 도메인이 공개 범위에서 벗어나면 해당 용어도 외부에서 조회할 수 없습니다. 같은 기준이 웹 검색·상세, MCP의 이름 해석·ID 조회·DDL 검증에 적용됩니다.

### 내부 계정 사용자

웹의 **에이전트 연결**에서 이름과 유효기간을 지정해 읽기 전용 토큰을 발급받습니다. 기본값은 1일이며 7일·30일·365일·유효기간 없음도 선택할 수 있습니다. 기간은 발급 시각부터 계산합니다. 토큰 원문을 환경변수 `STANDARDS_MCP_TOKEN`에 설정하고 사용이 끝나면 폐기합니다. 공유 설정에는 환경변수 이름만 기록합니다. URL은 웹에 표시된 주소를 사용합니다.

```toml
[mcp_servers.data_standards]
url = "http://localhost:8000/mcp"
bearer_token_env_var = "STANDARDS_MCP_TOKEN"
```

```console
codex mcp add data_standards --url http://localhost:8000/mcp --bearer-token-env-var STANDARDS_MCP_TOKEN
```

공식 MCP Python SDK 서버와 클라이언트 1.29.1을 잠금 파일로 고정했습니다. 루프백 Streamable HTTP 테스트에서 프로토콜 `2025-11-25`를 협상했습니다. 연결 인증은 사전에 발급한 Bearer 토큰과 `standards:read` 범위를 사용합니다. OAuth 발견 및 자동 연결은 지원 범위 밖입니다. [공식 Python SDK 1.29.1](https://pypi.org/project/mcp/1.29.1/) · [MCP Tools 2025-11-25](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) · [Codex MCP 설정](https://developers.openai.com/codex/mcp)

## 도구 계약

| 도구 | 핵심 입력 | 결과 |
| --- | --- | --- |
| `get_standard_policy` | 선택 `target_dbms` | 규칙, 저장된 매핑의 DBMS(`stored_dbms`), 자동 검증 대상(`validated_dbms`), 에이전트 가이드 |
| `search_dictionary` | `kind`, `source`, `q`, `status`, `page`, `page_size` | 출처별 표준과 동의어, 또는 공공 마이데이터 공개 목록, 다음 페이지 |
| `get_term` | `term_id`, 선택 `target_dbms`, `code_style` | 정식명, DB 물리명, 코드 이름, 순서가 있는 단어, 도메인과 매핑 |
| `get_domain` | `domain_id`, 선택 `target_dbms` | 논리 제약과 저장된 매핑, 선택된 물리 타입 |
| `resolve_terms` | `logical_names`, 선택 `target_dbms`, `code_style` | 등록·조합 후보·모호함·미등록·사용 중지 구분, 등록 용어의 DB 물리명과 코드 이름, 별도 매핑 상태 |
| `resolve_code_names` | `code_names`, 선택 `target_dbms`, `code_style` | 코드 이름에 대응하는 표준용어와 DB 물리명, 모호한 경우 후보 목록 |
| `validate_schema` | `columns`, `tables`, `ddl` 중 하나, 선택 `target_dbms` (`postgresql`, `oracle`, `mysql`) | `PASS` / `FAIL` / `INCOMPLETE`, 위반과 적용 표준 |

정책을 제외한 요청에는 `expected_revision`을 지정할 수 있습니다. 정상 결과는 `schema_version`, `dictionary_revision`, `result`, `warnings`를 담으며 구조화 결과와 JSON 텍스트를 함께 반환합니다. 도구 목록에서 입력·출력 JSON Schema를 조회할 수 있습니다. `REVISION_MISMATCH`는 도구 오류 JSON 텍스트의 `details.dictionary_revision`에 현재 값을 보냅니다. 표준 위반은 정상 검증 결과의 `FAIL`입니다.

## 코드 작성 절차

1. 컬럼 또는 ORM을 작성하기 전에 `get_standard_policy`로 대상 DBMS, 명명규칙과 revision을 확인합니다.
2. 필요한 한글 논리명을 `resolve_terms`로 일괄 해석합니다. 이후 모든 사전 요청에 `expected_revision`을 사용합니다.
3. 의미가 맞는 활성 등록 용어의 정식명과 물리명을 사용합니다. 길이·정밀도·소수 자릿수를 포함한 매핑을 그대로 적용합니다.
4. 후보, 모호함, 미등록, 사용 중지, 미지원 매핑과 적용 조건은 미해결로 기록합니다. 확인된 항목부터 작성할 수 있으며 미해결이 있으면 전체 검증 완료로 보고할 수 없습니다.
5. 기존 컬럼과 다르면 차이를 보고합니다. 이름 변경과 데이터 마이그레이션 영향은 별도로 다룹니다.
6. 변수·속성에는 `code_name`을 참고하고, SQL과 ORM의 DB 컬럼 매핑에는 `physical_name`을 적용합니다. PK, FK, NULL, 기본값, 자동증가는 업무 요구와 기존 스키마를 근거로 결정합니다.
7. PostgreSQL·Oracle·MySQL `CREATE TABLE`은 SQL 본문을 `ddl`로, 대상 엔진을 `target_dbms`로 전달합니다. ORM 결과는 구조화 컬럼을 `columns` 또는 `tables`로 전달합니다. `FAIL`은 수정해 재검증하고, `INCOMPLETE`는 확인하지 못한 항목을 보고합니다.
8. `REVISION_MISMATCH`이면 사전을 다시 조회하고 결과를 재검토합니다. 연결 실패와 검증 미수행은 `PASS`로 보고할 수 없습니다.
9. 최종 보고에는 사용한 `term_id`와 `domain_id`, 물리명·타입, revision, 검증 결과와 미해결 항목을 남깁니다.

## 실행 예제

공공 마이데이터의 제공 대상 본인정보와 활용 서비스는 `search_dictionary`에서 `source: "PUBLIC_MYDATA"`로 조회합니다. `kind: "mydata_items"`와 `kind: "mydata_bundles"`로 목록을 선택할 수 있습니다. `q`에는 정보명, 기관명, 묶음 코드 또는 묶음의 구성 정보명을 넣을 수 있습니다. 기존 공통표준만 조회하려면 `source: "MOIS_2025_11"`을 사용합니다. `kind`와 `source`를 생략하면 표준사전을 검색합니다. [공공 마이데이터 자료와 범위](public-standards.md#공공-마이데이터)

`resolve_terms`에 `API사용여부`를 보내면 `physical_name`은 `api_use_yn`, 기본 `code_name`은 `apiUseYn`입니다. `code_style`로 `upperCamel`(`ApiUseYn`)이나 `snake`(`api_use_yn`)를 선택할 수 있습니다. `resolve_code_names`에 세 표기 중 하나를 보내면 등록된 논리명과 `term_id`를 찾습니다. 이 도구의 `code_style`은 응답 표기를 선택합니다. 이름이 모호하면 `AMBIGUOUS`와 후보를 반환하므로 업무 정의를 확인합니다. `ready_for_code_naming`은 활성 용어의 코드 이름 제공 여부이며 SQL 생성에는 `ready_for_generation`을 확인합니다.

공공 표준과 대상 DBMS 매핑이 로드된 사전에서 `get_standard_policy`로 revision을 조회한 뒤, [PostgreSQL](../examples/api_registry_example.sql), [Oracle](../examples/api_registry_example_oracle.sql), [MySQL](../examples/api_registry_example_mysql.sql) 예제 중 하나를 `validate_schema`에 보냅니다. SQL 본문을 `ddl`로, 대상 엔진을 `target_dbms`로, 조회한 revision을 `expected_revision`으로 지정합니다.

DDL 모드는 등록 물리명으로 용어를 찾고 컬럼을 직접 선언한 `CREATE TABLE`의 스칼라 타입을 비교합니다. Oracle의 `CHAR`·`BYTE` 길이 단위도 비교합니다. Oracle·MySQL은 `STORED_ONLY` 매핑도 타입 일치 여부를 판정합니다. `PASS`는 사전 매핑과의 일치를 뜻하며, 엔진 실행, 환경별 적용 조건, `NOT NULL`·`CHECK` 등의 제약 동작은 범위 밖입니다. `LIKE`, `AS SELECT`, 상속, 사용자 정의 타입, 다른 SQL 문은 입력 오류를 반환합니다.

데모 데이터를 초기화한 뒤 발급한 토큰을 설정합니다. SDK 예제는 조회한 표준으로 SQLAlchemy 테이블을 생성하고, PostgreSQL 방언으로 컴파일한 실제 컬럼 정의를 검증합니다.

```console
python -m examples.mcp_workflow
```

Codex에서 재현할 때는 연결 설정을 적용한 뒤 다음 요청을 사용합니다.

> 데이터 표준사전 MCP에서 정책과 revision을 확인하고 고객번호, 고객명, 주문금액을 해석해 PostgreSQL CREATE TABLE 예시를 작성해줘. 작성한 DDL의 실제 컬럼 세 개를 같은 revision의 validate_schema에 제출해. 사용한 용어와 도메인의 ID, 물리명·타입, revision, 검증 결과와 미해결 항목을 보고해.
