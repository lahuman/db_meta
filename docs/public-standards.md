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
