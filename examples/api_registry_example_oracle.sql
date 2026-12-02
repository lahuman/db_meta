-- AL32UTF8에서 api_expln의 4,000자 전체를 보장하려면 MAX_STRING_SIZE=EXTENDED가 필요합니다.
CREATE TABLE api_registry_example (
    "api_nm" VARCHAR2(300 CHAR),
    "api_use_yn" CHAR(1 CHAR) NOT NULL CHECK ("api_use_yn" IN ('Y', 'N')),
    "api_expln" VARCHAR2(4000 CHAR)
);
