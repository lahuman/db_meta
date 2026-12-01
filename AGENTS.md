# 데이터 표준사전 개발 지침

데이터베이스 컬럼, DDL 및 ORM 매핑을 작성할 때 [에이전트 표준 사용 가이드](docs/agent.md)의 정책 조회, revision 고정, 결과 검증 절차를 따릅니다.

웹 API와 MCP의 검색·해석·검증은 `dictionary/tools.py`와 `dictionary/service.py`의 공통 로직을 사용합니다. 사전 모델을 변경하는 경우 Alembic 마이그레이션을 추가하고 PostgreSQL 통합 테스트를 실행합니다.
