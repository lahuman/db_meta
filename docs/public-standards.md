# 공공데이터 공통표준 초기 등록

행정안전부 공공데이터 공통표준 8차 제정·개정의 2025년 11월 원본을 사용합니다. 원본의 번호가 부여된 현행 표준 **단어 3,280개, 용어 13,159개, 도메인 126개**를 등록합니다. 원본 하단의 폐기 행은 이 초기 사전의 범위에서 제외했습니다. [공공데이터포털 원본과 공고](https://www.data.go.kr/bbs/rcr/selectRecsroom.do?Std=PDTY04&atchFileId=FILE_000000003554427&originId=PDS_0000000001253)

- 출처 코드는 `MOIS_2025_11`입니다. 화면에는 행정안전부로 표시합니다.
- 공식 물리명의 약어와 단어 순서를 보존하고, 사전 명명 규칙에 따라 물리명의 대소문자를 적용합니다. 원본 물리명은 용어의 사용 지침에 남깁니다.
- PostgreSQL 17 매핑은 이 프로젝트가 추가했습니다. 원본 `CHAR`, `VARCHAR`, `NUMERIC`의 길이·정밀도·소수 자릿수를 반영하고, 초까지 표현하는 원본 `DATETIME`은 `timestamp(0) without time zone`으로 해석했습니다. 포맷과 값 범위에 관한 원본 설명은 도메인에서 확인할 수 있습니다. 사전 검증은 실제 데이터나 DB에 생성된 CHECK 제약을 검사하지 않습니다.
- 단어·도메인·용어와 변경 이력을 한 트랜잭션에서 등록해 사전 revision이 `0`에서 `1`로 바뀝니다. 기존 사전에는 자동 등록되지 않습니다.

새 설치의 `.env.example`은 `SEED_PUBLIC=1`을 사용합니다. 이미 앱을 실행한 상태에서 빈 사전에 한 번 적용하려면 다음 명령을 실행합니다.

```console
docker compose exec app python -m dictionary.public_seed
```

배포 이미지에는 변환된 데이터가 포함됩니다. 공식 원본을 다시 가공할 때는 `openpyxl`을 사용할 수 있는 Python 환경에서 아래 명령을 실행합니다.

```console
python scripts/prepare_public_seed.py <원본.xlsx> dictionary/data/public-standards-2025-11.json.gz
```

검증한 원본 XLSX의 SHA-256은 `185fe34299e1ed8ccf02837bbe80b23cc21e76f109002c9ef1ab9d83fb3d8b12`입니다.

## 2020년 12월 고시와의 관계

행정안전부고시 제2020-66호가 추가한 단어 144개, 도메인 49개, 용어 197개를 2025년 11월 원본과 대조했습니다. 이 중 현행 정식명에 포함된 항목은 단어 143개, 도메인 49개, 용어 195개입니다. [2020년 개정 공고](https://www.mois.go.kr/frt/bbs/type001/commonSelectBoardArticle.do?bbsId=BBSMSTR_000000000440&nttId=88228) · [2025년 11월 원본](https://www.data.go.kr/bbs/rcr/selectRecsroom.do?Std=PDTY04&atchFileId=FILE_000000003554427&originId=PDS_0000000001253)

2025년 원본은 단어 `법정리`와 용어 `법정리명`, `법정읍면동명`을 폐기로 분류합니다. 두 옛 용어명은 각각 현행 표준용어 `법정동리명`, `법정동읍면동명`의 동의어로 조회됩니다.

## 후속 개정판

공식 XLSX의 **현행 전체 목록**을 JSON으로 변환합니다. `--counts`에는 공고에 나온 현행 용어·단어·도메인의 총 건수를 순서대로 입력합니다. 변환기는 시트 번호와 건수를 비교하고 원본 SHA-256을 JSON에 기록합니다.

```console
python scripts/prepare_public_seed.py <개정판.xlsx> public-release.json --counts <용어수> <단어수> <도메인수>
```

1. 관리자로 로그인하고 **가져오기와 내보내기 → 공공 표준 개정판**을 엽니다.
2. 공식 원본의 기준월을 `MOIS_YYYY_MM` 형식으로 입력하고 JSON 파일을 선택한 뒤 미리봅니다.
3. 추가·변경·폐기 목록에서 이전 공공 표준, 현재 사전, 개정안을 비교합니다. 내부 편집이나 기존 이름·약어·물리명과 충돌하는 행은 승인 목록에서 제외됩니다.
4. 반영할 항목만 선택하고 승인 사유를 입력합니다. 새 용어가 참조하는 변경 단어·도메인은 함께 승인합니다. 폐기 대상에 활성 참조가 남으면 전체 승인 묶음이 거부됩니다.

항목은 사전 종류와 정식명으로 대조합니다. 공식 명칭이 바뀌면 이전 명칭의 폐기와 새 명칭의 추가로 표시합니다. 누락에 따른 폐기 판정은 기존 공공 표준 이력이 있는 항목에만 적용합니다. **부분 목록으로 변환하지 마세요.** 승인 결과는 묶음당 사전 리비전 하나와 변경 전후 이력에 기록합니다. 미리보기 이후 사전이 바뀌면 다시 미리봅니다. 같은 원본으로 후속 승인을 이어갈 수 있고, 이미 반영한 개정판에 다른 체크섬을 제출하면 거부합니다.

관리 API는 `POST /api/v1/public-releases/preview`와 `POST /api/v1/public-releases/apply`입니다. [OpenAPI 화면](http://localhost:8000/api/v1/docs)

## 공공 마이데이터

공식 대민포털에서 2026년 12월 2일 조회한 **제공요구 대상 본인정보 248종과 활용 서비스 208건**을 별도 출처 `PUBLIC_MYDATA`에 등록합니다. 본인정보에는 공개 정보명과 보유기관이 들어갑니다. 묶음정보에는 서비스명, 공개 묶음 코드, 이용기관, 분류와 상세 페이지에 공개된 구성 정보명·보유기관 1,850건이 들어갑니다. 포털 목록과 상세 페이지의 기관 표기가 다르면 `organization`과 `detail_organization`에 각각 보존합니다. [본인정보 목록](https://www.mydata.go.kr/pc/intro/pvsnTrgtSfif.do) · [공공 마이데이터 활용 서비스](https://www.mydata.go.kr/pc/intro/introBundleInfoView.do)

`alembic upgrade head`가 공식 목록 스냅샷을 별도 테이블에 등록합니다. 기존 사전에 적용하면 사전 리비전 하나와 목록 등록 이력이 추가됩니다. 본인정보 이름과 묶음 구성은 조회용 메타데이터이며, 공개 목록에 없는 API 세부 필드, 개인 데이터 값, DB 물리명과 타입을 생성하지 않습니다. 기존 공통표준의 용어·단어·도메인 및 DBMS 매핑은 계속 `resolve_terms`와 `validate_schema`에 사용합니다.

```json
{"source":"PUBLIC_MYDATA","kind":"mydata_items","q":"주민등록표 등·초본"}
```

```json
{"source":"PUBLIC_MYDATA","kind":"mydata_bundles","q":"1060797"}
```

두 예시는 MCP `search_dictionary`의 입력입니다. 원본 목록을 다시 수집할 때는 `lxml`이 있는 작업 환경에서 `python scripts/prepare_public_mydata.py <새-스냅샷.json> --as-of YYYY-MM-DD`를 실행합니다. 이미 적용된 마이그레이션의 스냅샷을 그대로 보관합니다.
