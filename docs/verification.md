# 수용 검증 기록

## 데이터베이스와 API

2026-12-01에 PostgreSQL 17.12와 개발용 SQLite에서 각각 `python -m pytest -q` 수용 테스트 7개를 통과했습니다. 두 환경에서 Alembic 초기 마이그레이션, 데모 초기화, 웹 API와 루프백 Streamable HTTP를 실행했습니다. 자동 시나리오는 [tests/test_acceptance.py](../tests/test_acceptance.py)에 있습니다. 검색, 단어 순서, 모호한 분해, 미등록·사용 중지·매핑 저장 전용 판정, 잘못된 물리명·정밀도, revision 충돌, CSV 행 오류와 원자성, 권한, 토큰 만료·폐기 및 앱 재시작 후 저장 데이터 확인을 포함합니다.

## 브라우저

Chromium에서 관리자 로그인, 데모 용어 목록, 동의어 검색을 확인했습니다. 화면에서 표준단어 2개와 PostgreSQL 도메인을 등록하고 순서대로 단어를 추가해 용어를 저장했습니다. 변경 미리보기와 반영 후 물리명 검색에서 등록 용어와 `varchar(8)`을 확인했습니다. `npm --prefix web run build`에서 TypeScript 검사와 Vite 빌드가 통과했습니다.

## MCP SDK와 Codex CLI

공식 Python SDK 1.29.1 클라이언트가 Streamable HTTP에서 프로토콜 `2025-11-25`로 연결해 필수 도구 6개의 스키마를 조회하고 모든 도구를 호출했습니다. 동일한 revision에서 ORM의 실제 컬럼 정의가 `PASS`, 물리명 변경이 `FAIL`, 사전 변경 뒤 이전 revision 재검증이 `REVISION_MISMATCH`를 반환했습니다.

Codex CLI `0.171.0-alpha.13.2`에서 문서의 URL과 Bearer 토큰 환경변수 설정을 사용했습니다. 데모 사전 revision `3`에서 `get_standard_policy`, `resolve_terms`, `validate_schema` 호출이 완료됐습니다. 고객번호, 고객명, 주문금액은 모두 `EXACT_MATCH`였고, 작성한 DDL의 세 컬럼에 대한 검증 결과는 `PASS`와 위반 0건이었습니다.

```sql
CREATE TABLE demo_customer_order (
    cust_no varchar(20),
    cust_nm varchar(100),
    ord_amt numeric(15,2)
);
```

같은 컬럼 정의로 격리된 PostgreSQL 17.12에 임시 테이블을 만들고 카탈로그에서 타입을 확인한 뒤 롤백했습니다.

## 확인이 남은 배포 항목

이 환경에는 Docker CLI가 없어 Compose 이미지 빌드와 기동, 컨테이너 백업·복원 명령을 실행하지 못했습니다. PostgreSQL 통합 테스트에는 루프백의 독립 PostgreSQL 17.12 인스턴스를 사용했습니다. 배포 환경에서 [Compose 실행과 복원 절차](../README.md)를 재현할 수 있습니다.
