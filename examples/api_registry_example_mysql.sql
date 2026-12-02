CREATE TABLE api_registry_example (
    `api_nm` VARCHAR(300),
    `api_use_yn` CHAR(1) NOT NULL CHECK (`api_use_yn` IN ('Y', 'N')),
    `api_expln` VARCHAR(4000)
);
