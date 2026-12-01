import csv
import io
import json
import os
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import anyio
import httpx
import pytest


PASSWORD = "local-test-password"
HEADERS = {"origin": "http://localhost:8000", "x-standards-request": "1"}


@pytest.fixture(scope="session")
def application(tmp_path_factory):
    db_url = os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{tmp_path_factory.mktemp('database').as_posix()}/standards.db"
    os.environ.update(DATABASE_URL=db_url, ADMIN_PASSWORD=PASSWORD, ADMIN_USERNAME="admin",
                      SEED_DEMO="1", PUBLIC_URL=HEADERS["origin"])
    from alembic import command
    from alembic.config import Config
    from dictionary.bootstrap import main
    from dictionary.main import app
    from dictionary.models import Session, Policy

    command.upgrade(Config("alembic.ini"), "head")
    with Session() as db:
        assert db.get(Policy, 1).revision == 0, "TEST_DATABASE_URL must point to a new disposable database"
    main()
    return app


@contextmanager
def serve(application):
    import uvicorn

    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(application, log_level="warning"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            for _ in range(250):
                if server.started or not thread.is_alive():
                    break
                time.sleep(.02)
            assert server.started
            yield f"http://127.0.0.1:{listener.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(5)


@pytest.fixture(scope="session")
def url(application):
    with serve(application) as address:
        yield address


@pytest.fixture
def admin(url):
    with httpx.Client(base_url=url, headers=HEADERS) as client:
        assert client.post("/api/v1/login", json={"username": "admin", "password": PASSWORD}).status_code == 200
        yield client


def edit(client, kind, data, row=None, preview=False):
    change = {"kind": kind, "data": data}
    if row:
        change.update(id=row["id"], record_version=row["record_version"])
    return client.post("/api/v1/changes" + ("/preview" if preview else ""), json={"changes": [change], "reason": "수용 테스트"})


def insert(client, kind, data):
    response = edit(client, kind, data)
    assert response.status_code == 200, response.text
    return response.json()["result"]["records"][0]


def word(name, abbreviation, **rest):
    return {"name": name, "definition": name, "english_name": abbreviation, "abbreviation": abbreviation, "status": "ACTIVE", **rest}


def test_web_api_crud_search_reference_and_concurrency(admin):
    a_data, b_data = word("계정", "acct"), word("코드", "cd", is_type_word=True)
    a = insert(admin, "words", a_data)
    b = insert(admin, "words", b_data)
    domain = insert(admin, "domains", {"name": "코드문자12", "definition": "코드값", "logical_type": "STRING",
        "length": 12, "length_unit": "CHAR", "status": "ACTIVE", "mappings": [
            {"dbms": "postgresql", "verified_version": "17", "physical_type": "varchar(12)", "verification": "VERIFIED"}]})
    before = admin.post("/api/v1/resolve", json={"logical_names": ["계정코드"]}).json()["result"][0]
    assert before["status"] == "CANDIDATE" and not before["ready_for_generation"]
    term_data = {"name": "계정코드", "physical_name": "acct_cd", "definition": "계정 값", "domain_id": domain["id"],
                 "word_ids": [a["id"], b["id"]], "status": "ACTIVE", "synonyms": ["계정식별코드"]}
    term = insert(admin, "terms", term_data)
    detail = admin.get("/api/v1/terms/" + term["id"]).json()["result"]
    assert [row["word_id"] for row in detail["words"]] == term_data["word_ids"]
    assert detail["length"] == 12
    for query in ("계정코드", "acct_cd", "계정식별코드"):
        result = admin.get("/api/v1/search", params={"kind": "terms", "q": query}).json()["result"]
        assert result["items"][0]["id"] == term["id"]
    assert edit(admin, "words", {**a_data, "status": "DEPRECATED"}, a, preview=True).json()["code"] == "ACTIVE_REFERENCE"
    assert edit(admin, "words", word("다른계정", "acct")).status_code == 409
    change = {"kind": "words", "id": a["id"], "record_version": 1, "data": {**a_data, "abbreviation": "acnt"}}
    counterpart = {"kind": "terms", "id": term["id"], "record_version": 1, "data": {**term_data, "physical_name": "acnt_cd"}}
    payload = {"reason": "새 약어 적용", "changes": [change, counterpart]}
    staged = admin.post("/api/v1/changes/preview", json=payload).json()
    assert staged["result"]["affected_terms"][0]["id"] == term["id"]
    assert admin.post("/api/v1/changes", json=payload).json()["code"] == "CONFIRMATION_REQUIRED"
    payload.update(confirmation=staged["result"]["confirmation"], expected_revision=staged["dictionary_revision"])
    assert admin.post("/api/v1/changes", json=payload).status_code == 200
    assert admin.get("/api/v1/terms/" + term["id"]).json()["result"]["physical_name"] == "acnt_cd"
    latest = admin.get("/api/v1/records/words/" + a["id"]).json()["result"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda definition: edit(admin, "words", {**a_data, "definition": definition, "abbreviation": "acnt"}, latest).status_code,
                                     ["첫 번째 편집", "두 번째 편집"]))
    assert sorted(outcomes) == [200, 409]


def test_resolution_statuses_and_postgres_comparison(admin):
    insert(admin, "words", word("고객번호", "cid"))
    insert(admin, "words", word("식별", "ident", forbidden_aliases={"식별자": "식별을 사용하세요."}))
    insert(admin, "words", word("개인", "person"))
    insert(admin, "words", word("개인식별", "pident"))
    result = admin.post("/api/v1/resolve", json={"logical_names": ["고객번호", "고객ID", "개인식별", "식별자", "고객미등록"]}).json()["result"]
    assert [row["status"] for row in result] == ["EXACT_MATCH", "ALIAS_MATCH", "AMBIGUOUS", "NOT_FOUND", "NOT_FOUND"]
    assert result[3]["forbidden_aliases"][0]["replacement"] == "식별"
    assert result[4]["unmatched"] == "미등록"
    missing = admin.post("/api/v1/resolve", json={"logical_names": ["고객번호"], "target_dbms": "oracle"}).json()["result"][0]
    assert missing["mapping_status"] == "UNSUPPORTED_MAPPING" and not missing["ready_for_generation"]
    col = {"logical_name": "주문금액", "physical_name": "ord_amt", "physical_type": "decimal(15, 2)"}
    assert admin.post("/api/v1/validate", json={"columns": [col]}).json()["result"]["status"] == "PASS"
    violations = admin.post("/api/v1/validate", json={"columns": [{**col, "physical_name": "amount", "physical_type": "numeric(16,2)"}]}).json()["result"]
    assert {issue["rule_code"] for issue in violations["violations"]} == {"PHYSICAL_NAME_MISMATCH", "TYPE_MISMATCH"}
    assert admin.post("/api/v1/validate", json={"columns": [col], "target_dbms": "oracle"}).json()["result"]["status"] == "INCOMPLETE"


def test_csv_row_errors_confirmation_and_atomicity(admin):
    valid = "name,definition,english_name,abbreviation,status\n상품,판매 상품,Product,prod,ACTIVE\n"
    duplicate = valid + "품목,부품 품목,Item,prod,ACTIVE\n"
    base = {"kind": "words", "reason": "CSV 등록"}
    preview = admin.post("/api/v1/imports/preview", json={**base, "content": duplicate}).json()
    assert preview["result"]["errors"][0]["line"] == 3
    assert admin.post("/api/v1/imports", json={**base, "content": duplicate}).status_code == 422
    assert admin.get("/api/v1/search", params={"q": "prod"}).json()["result"]["total"] == 0
    bad_term = io.StringIO()
    writer = csv.writer(bad_term)
    writer.writerow(["name", "definition", "physical_name", "domain_id", "word_ids"])
    writer.writerow(["상품코드", "상품코드", "prod_cd", "missing", '["missing"]'])
    error = admin.post("/api/v1/imports/preview", json={**base, "kind": "terms", "content": bad_term.getvalue()}).json()
    assert error["result"]["errors"][0]["line"] == 2
    staged = admin.post("/api/v1/imports/preview", json={**base, "content": valid}).json()
    assert not staged["result"]["errors"]
    done = admin.post("/api/v1/imports", json={**base, "content": valid, "confirmation": staged["result"]["confirmation"],
                                             "expected_revision": staged["dictionary_revision"]})
    assert done.status_code == 200, done.text
    assert "상품" in admin.get("/api/v1/csv/words").text


def test_viewer_csrf_token_expiry_and_revocation(admin, url):
    from dictionary.auth import digest
    from dictionary.models import Credential, Session

    assert admin.post("/api/v1/users", json={"username": "reader", "password": PASSWORD, "role": "VIEWER"}).status_code == 201
    assert admin.patch("/api/v1/users/admin", json={"role": "VIEWER"}).status_code == 409
    with httpx.Client(base_url=url, headers=HEADERS) as reader:
        assert reader.post("/api/v1/login", json={"username": "reader", "password": PASSWORD}).status_code == 200
        assert reader.get("/api/v1/search").status_code == 200
        assert edit(reader, "words", word("금지", "blocked")).status_code == 403
        assert reader.post("/api/v1/tokens", json={"label": "csrf"}, headers={"Origin": "http://untrusted.invalid"}).status_code == 403
        token = reader.post("/api/v1/tokens", json={"label": "expire"}).json()
        bearer = {"authorization": "Bearer " + token["token"]}
        assert httpx.post(url + "/api/v1/changes", headers=bearer, json={"reason": "test"}).status_code == 401
        with Session.begin() as db:
            db.get(Credential, digest(token["token"])).expires_at = 1
        assert httpx.post(url + "/mcp", headers=bearer).status_code == 401
        token = reader.post("/api/v1/tokens", json={"label": "revoke"}).json()
        assert reader.delete("/api/v1/tokens/" + token["id"]).status_code == 200
        assert httpx.post(url + "/mcp", headers={"authorization": "Bearer " + token["token"]}).status_code == 401
        assert admin.patch("/api/v1/users/reader", json={"role": "ADMIN"}).status_code == 200
        assert reader.get("/api/v1/audit").status_code == 200
        assert admin.patch("/api/v1/users/reader", json={"role": "VIEWER"}).status_code == 200
        assert reader.get("/api/v1/audit").status_code == 403


def test_real_mcp_sdk_and_revision(admin, url):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    token = admin.post("/api/v1/tokens", json={"label": "SDK"}).json()["token"]

    async def exercise():
        async with httpx.AsyncClient(headers={"authorization": "Bearer " + token}) as client:
            async with streamable_http_client(url + "/mcp", http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    initial = await session.initialize()
                    assert initial.protocolVersion == "2025-11-25"
                    listing = await session.list_tools()
                    assert {tool.name for tool in listing.tools} == {"get_standard_policy", "search_dictionary", "get_term", "get_domain", "resolve_terms", "validate_schema"}
                    assert all(tool.inputSchema and tool.outputSchema and tool.annotations.readOnlyHint for tool in listing.tools)

                    async def call(name, arguments=None):
                        value = await session.call_tool(name, arguments)
                        assert not value.isError, value.content
                        assert value.structuredContent and value.content[0].type == "text"
                        return value.structuredContent

                    policy = await call("get_standard_policy")
                    revision = policy["dictionary_revision"]
                    args = {"expected_revision": revision}
                    matches = await call("search_dictionary", {**args, "q": "cust_no"})
                    assert matches["result"]["items"][0]["name"] == "고객번호"
                    found = await call("resolve_terms", {**args, "logical_names": ["고객번호", "고객명", "주문금액"]})
                    terms = [item["term"] for item in found["result"]]
                    customer = await call("get_term", {**args, "term_id": terms[0]["term_id"]})
                    domain = await call("get_domain", {**args, "domain_id": customer["result"]["domain_id"]})
                    assert domain["result"]["length"] == 20
                    from examples.mcp_workflow import create_model, extract_columns

                    model = create_model(terms)
                    columns = extract_columns(model)
                    assert (await call("validate_schema", {**args, "columns": columns}))["result"]["status"] == "PASS"
                    changed = [{**columns[0], "physical_name": "customer_num"}, *columns[1:]]
                    assert (await call("validate_schema", {**args, "columns": changed}))["result"]["status"] == "FAIL"
                    insert(admin, "words", word("개정", "revision"))
                    mismatch = await session.call_tool("validate_schema", {**args, "columns": columns})
                    assert mismatch.isError and json.loads(mismatch.content[0].text)["code"] == "REVISION_MISMATCH"
    anyio.run(exercise)


def test_database_persists_across_app_lifespans(admin, application):
    from dictionary.models import engine

    row = insert(admin, "words", word("영속", "persist"))
    engine.dispose()
    with serve(application) as address, httpx.Client(base_url=address) as restarted:
        assert restarted.post("/api/v1/login", headers=HEADERS, json={"username": "admin", "password": PASSWORD}).status_code == 200
        assert restarted.get("/api/v1/records/words/" + row["id"]).json()["result"]["name"] == "영속"


def test_deprecated_and_stored_mapping_are_unresolved(admin):
    a = insert(admin, "words", word("보존", "retain"))
    b = insert(admin, "words", word("이전", "legacy"))
    domain = insert(admin, "domains", {"name": "보존형", "definition": "보존 여부", "logical_type": "BOOLEAN",
        "status": "ACTIVE", "mappings": [{"dbms": "mysql", "verified_version": "8.4", "physical_type": "tinyint(1)"}]})
    active = insert(admin, "terms", {"name": "보존", "physical_name": "retain", "definition": "현재", "domain_id": domain["id"],
        "word_ids": [a["id"]], "status": "ACTIVE"})
    previous = insert(admin, "terms", {"name": "이전", "physical_name": "legacy", "definition": "이전", "domain_id": domain["id"],
        "word_ids": [b["id"]], "status": "DEPRECATED", "replacement_term_id": active["id"]})
    results = admin.post("/api/v1/resolve", json={"logical_names": ["보존", "이전"], "target_dbms": "mysql"}).json()["result"]
    assert results[0]["status"] == "EXACT_MATCH" and results[0]["mapping_status"] == "STORED_ONLY"
    assert results[1]["status"] == "DEPRECATED" and results[1]["term"]["replacement"]["term_id"] == active["id"]
    assert not any(row["ready_for_generation"] for row in results)
    col = {"term_id": previous["id"], "physical_name": "legacy", "physical_type": "boolean"}
    assert admin.post("/api/v1/validate", json={"columns": [col]}).json()["result"]["violations"][0]["rule_code"] == "INACTIVE_TERM"
