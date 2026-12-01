CREATE TABLE api_registry_example (
    api_nm varchar(300),
    api_use_yn char(1) NOT NULL CHECK (api_use_yn IN ('Y', 'N')),
    api_expln varchar(4000)
);
