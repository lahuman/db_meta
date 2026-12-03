# 데이터 표준사전

표준단어, 표준용어, 표준도메인을 한 사전에서 관리합니다. 에이전트는 MCP로 활성 표준과 PostgreSQL 타입을 조회하고, 생성한 컬럼을 동일 revision에서 검증할 수 있습니다.

## Docker Compose로 실행

1. `.env.example`을 `.env`로 복사합니다.
2. `POSTGRES_PASSWORD`에 독립적인 URL 안전 난수 값을, `ADMIN_PASSWORD`에 12자 이상의 비밀번호를 지정합니다. 로그인에 사용할 `ADMIN_USERNAME`의 기본값은 `admin`입니다.
3. `.env.example`은 빈 사전에 행정안전부 공공데이터 공통표준을 초기 등록합니다. 초기 등록을 끄려면 `SEED_PUBLIC=0`을 지정합니다. 별도의 예시 5개 용어로 시작하려면 `SEED_PUBLIC=0`과 `SEED_DEMO=1`을 지정합니다. [공공데이터 출처와 변환 기준](docs/public-standards.md)

```console
docker compose up -d --build
docker compose ps
```

| 기능 | 주소 |
| --- | --- |
| 웹 관리 화면 | [http://localhost:8000](http://localhost:8000) |
| OpenAPI 화면 | [http://localhost:8000/api/v1/docs](http://localhost:8000/api/v1/docs) |
| OpenAPI JSON | [http://localhost:8000/api/v1/openapi.json](http://localhost:8000/api/v1/openapi.json) |
| 헬스체크 | [http://localhost:8000/health](http://localhost:8000/health) |
| MCP Streamable HTTP | [http://localhost:8000/mcp](http://localhost:8000/mcp) |

**표준도메인 → 수정 → DBMS별 매핑**에서 PostgreSQL, Oracle, MySQL과 다른 DBMS의 버전·물리 타입을 도메인마다 등록할 수 있습니다. **용어 찾기**에서 대상 DBMS의 물리 타입과 매핑 상태를 조회합니다. MCP `validate_schema`는 PostgreSQL·Oracle·MySQL `CREATE TABLE`의 컬럼을 사전 매핑과 비교합니다.

앱 시작 시 Alembic 마이그레이션과 최초 관리자 생성이 실행됩니다. 이후 컨테이너를 재시작해도 표준, 계정, 이력은 PostgreSQL 볼륨에 유지됩니다. 기존 관리자의 비밀번호는 `.env`의 초기 설정을 바꾸어도 재설정되지 않습니다.

## 로컬 개발과 테스트

Python 3.14와 Node.js 22.12 이상을 사용합니다. 가상 환경을 만들고 활성화한 후 아래 명령을 실행합니다. PowerShell에서는 각 명령을 별도로 실행할 수 있습니다.

```console
python -m pip install -r requirements.lock
npm --prefix web ci
npm --prefix web run build
python -m alembic upgrade head
python -m dictionary.bootstrap
python -m uvicorn dictionary.main:app
```

최초 실행 전에 현재 셸에 `ADMIN_PASSWORD`를 설정합니다. `DATABASE_URL`이 비어 있으면 개발용 `local.db`를 사용합니다. PostgreSQL 사용 시 `postgresql+psycopg://USER:PASSWORD@HOST:PORT/DBNAME` 형식의 URL을 지정합니다. Vite 개발 서버를 쓸 때는 브라우저 주소에 맞춰 백엔드의 `PUBLIC_URL=http://localhost:5173`을 지정하고 `npm --prefix web run dev`를 실행합니다.

```console
python -m pytest -q
```

테스트는 기본적으로 임시 SQLite 사전과 실제 루프백 HTTP 서버를 사용합니다. **새 테스트 전용 PostgreSQL 데이터베이스**의 URL을 `TEST_DATABASE_URL`로 지정하면 같은 수용 시나리오를 PostgreSQL에서 실행합니다. 데이터가 있는 DB에는 지정하지 마세요. 검증 결과는 [검증 기록](docs/verification.md)에 남겼습니다.

### DBMS별 예제 DDL과 PostgreSQL 제약 검증

[Oracle 예제](examples/api_registry_example_oracle.sql)와 [MySQL 예제](examples/api_registry_example_mysql.sql)는 각각 `target_dbms: "oracle"`, `target_dbms: "mysql"`과 함께 `validate_schema`의 `ddl`에 전달합니다. 사전에는 대상 DBMS 매핑이 등록되어 있어야 합니다.

재사용 가능한 테이블 정의는 [api_registry_example.sql](examples/api_registry_example.sql)에 있습니다.

로컬 테스트용 PostgreSQL을 준비하고 저장소 루트에서 아래 명령을 실행합니다. 사용자 이름, 포트, 데이터베이스 이름은 로컬 환경에 맞게 바꿉니다. [임시 테이블 검증 SQL](examples/api_registry_example_test.sql)

```console
psql -X -h 127.0.0.1 -p 5432 -U standards -d standards_test -v ON_ERROR_STOP=1 -f examples/api_registry_example_test.sql
```

스크립트는 한 세션에서 임시 테이블을 만들고 `Y`와 `N`을 저장합니다. `NULL`은 `NOT NULL` 위반(`23502`), `X`는 `CHECK` 위반(`23514`)으로 거부되는지 확인합니다. 저장값 조회에는 `N`과 `Y` 두 행이 표시되고, `ROLLBACK` 후 `temporary_table_removed`는 `t`입니다. 예상과 다른 SQL 오류가 나면 `psql`이 오류 상태로 종료되고 열린 트랜잭션은 연결 종료 시 롤백됩니다.

## 데이터 운영

- 외부 에이전트 사용자는 [MCP 사용 신청](http://localhost:8000/?connect=1)에서 신청한 뒤 승인된 토큰으로 MCP와 웹 통합검색에 연결합니다. 관리자는 **에이전트 연결 → 외부 MCP 신청 관리**에서 신청을 검토하고, **표준용어 관리**에서 사전을 편집합니다.

- 관리자는 등록·편집·사용 중지, 이름 정책, 계정, 변경 이력을 관리합니다. 조회 사용자는 검색, 조회, CSV 내보내기, 해석·검증과 자신의 읽기 토큰을 사용할 수 있습니다.
- 편집 전에 명시적으로 변경을 확인합니다. 참조 중인 약어·물리명·도메인이나 정책을 변경하려면 관련 항목을 같은 변경 묶음에 포함해야 합니다. 설정의 일괄 변경 입력에서 묶음을 미리 보고 반영할 수 있습니다.
- CSV 편집은 [가져오기 예제](docs/csv.md)를 참고하세요. 웹에서 종류별 템플릿과 현재 목록을 다운로드할 수 있습니다.
- 연결 설정과 조회 → 생성 → 검증 흐름은 [에이전트 가이드](docs/agent.md)를 참고하세요. 모델과 동시성은 [설계 기록](docs/design.md)에 설명합니다.

## HTTPS와 프록시

기본 Compose 포트는 루프백에 바인딩됩니다. 운영에서는 TLS를 종료하는 내부 리버스 프록시로 접근을 제공하고 `PUBLIC_URL`을 스킴과 포트가 포함된 브라우저 공개 출처로 지정합니다. 공개 URL의 경로는 루트로 유지합니다. HTTPS 공개 URL에서는 웹 세션 쿠키에 Secure가 붙습니다. 프록시는 `Origin`, `Authorization`, `MCP-Protocol-Version`, `Accept`를 전달하고, 인증 헤더와 로그인 요청 본문을 접근 로그에서 제외해야 합니다. 로그인 엔드포인트에 요청 빈도 제한을 적용하세요. 백엔드 포트와 PostgreSQL은 외부로 직접 노출할 필요가 없습니다.

## PostgreSQL 백업과 복원

아래 명령은 PostgreSQL 컨테이너의 사용자와 DB 이름이 Compose 기본값인 경우를 기준으로 합니다. 백업에는 계정 해시와 토큰 해시가 포함되므로 접근 권한을 제한합니다.

```console
docker compose exec -T db pg_dump -U standards -d standards -Fc -f /tmp/standards.dump
docker compose cp db:/tmp/standards.dump ./standards.dump
```

검증된 백업을 **빈 복원용 데이터베이스**에 적용합니다. 앱을 복원 DB로 연결하기 전에 데이터와 계정 상태를 확인합니다.

```console
docker compose cp ./standards.dump db:/tmp/standards-restore.dump
docker compose exec -T db createdb -U standards standards_restore
docker compose exec -T db pg_restore -U standards -d standards_restore --exit-on-error --no-owner /tmp/standards-restore.dump
docker compose exec -T db psql -U standards -d standards_restore -c "SELECT revision FROM policy"
```

운영 전환 시 복원 시점 이후 발급·폐기 상태를 점검하고 필요한 토큰을 재발급합니다. 장애 진단에는 `docker compose ps`, `docker compose logs app db`, `/health`를 사용합니다.
