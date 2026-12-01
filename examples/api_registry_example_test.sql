BEGIN;

CREATE TEMP TABLE api_registry_example (
    api_nm varchar(300),
    api_use_yn char(1) NOT NULL CHECK (api_use_yn IN ('Y', 'N')),
    api_expln varchar(4000)
) ON COMMIT DROP;

INSERT INTO pg_temp.api_registry_example (api_use_yn) VALUES ('Y'), ('N');

DO $test$
BEGIN
    BEGIN
        INSERT INTO pg_temp.api_registry_example (api_use_yn) VALUES (NULL);
        RAISE EXCEPTION 'Expected NOT NULL violation for NULL';
    EXCEPTION WHEN not_null_violation THEN
        RAISE NOTICE 'NULL rejected (SQLSTATE 23502)';
    END;

    BEGIN
        INSERT INTO pg_temp.api_registry_example (api_use_yn) VALUES ('X');
        RAISE EXCEPTION 'Expected CHECK violation for X';
    EXCEPTION WHEN check_violation THEN
        RAISE NOTICE 'X rejected (SQLSTATE 23514)';
    END;
END;
$test$;

SELECT api_use_yn FROM pg_temp.api_registry_example ORDER BY api_use_yn;
ROLLBACK;
SELECT to_regclass('pg_temp.api_registry_example') IS NULL AS temporary_table_removed;
