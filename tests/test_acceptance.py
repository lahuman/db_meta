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
    resolved = admin.post("/api/v1/resolve", json={"logical_names": ["ＡＣＮＴ＿ＣＤ", "계정식별코드", "acct_cd"]}).json()["result"]
    assert [result["status"] for result in resolved] == ["EXACT_MATCH", "ALIAS_MATCH", "NOT_FOUND"]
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
    structured = {**col, "physical_type": "numeric", "precision": 15, "scale": 2}
    assert admin.post("/api/v1/validate", json={"columns": [structured]}).json()["result"]["status"] == "PASS"
    physical_only = {key: value for key, value in structured.items() if key != "logical_name"}
    assert admin.post("/api/v1/validate", json={"columns": [physical_only]}).json()["result"]["status"] == "PASS"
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
        durations = [({}, 24), ({"hours": 2}, 2)]
        durations.extend(({"expires_in_days": days}, days * 24) for days in (1, 7, 30, 365))
        for payload, hours in durations:
            before = int(time.time())
            response = reader.post("/api/v1/tokens", json={"label": "기간 검증", **payload})
            assert response.status_code == 201
            assert before + hours * 3600 <= response.json()["expires_at"] <= int(time.time()) + hours * 3600
        for invalid in (2, True, "1"):
            assert reader.post("/api/v1/tokens", json={"label": "잘못된 기간", "expires_in_days": invalid}).status_code == 422
        assert reader.post("/api/v1/tokens", json={"label": "중복 기간", "hours": 2, "expires_in_days": None}).status_code == 422
        token = reader.post("/api/v1/tokens", json={"label": "expire"}).json()
        bearer = {"authorization": "Bearer " + token["token"]}
        assert httpx.post(url + "/api/v1/changes", headers=bearer, json={"reason": "test"}).status_code == 401
        with Session.begin() as db:
            db.get(Credential, digest(token["token"])).expires_at = 1
        assert httpx.post(url + "/mcp", headers=bearer).status_code == 401
        token = reader.post("/api/v1/tokens", json={"label": "revoke", "expires_in_days": None}).json()
        assert token["expires_at"] is None
        assert any(row["id"] == token["id"] and row["expires_at"] is None and not row["revoked"]
                   for row in reader.get("/api/v1/tokens").json())
        assert reader.delete("/api/v1/tokens/" + token["id"]).status_code == 200
        assert httpx.post(url + "/mcp", headers={"authorization": "Bearer " + token["token"]}).status_code == 401
        assert admin.patch("/api/v1/users/reader", json={"role": "ADMIN"}).status_code == 200
        assert reader.get("/api/v1/audit").status_code == 200
        assert admin.patch("/api/v1/users/reader", json={"role": "VIEWER"}).status_code == 200
        assert reader.get("/api/v1/audit").status_code == 403


def test_external_mcp_application_approval_and_revocation(admin, url):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from sqlalchemy import select

    from dictionary.models import Term
    from dictionary.service import dictionary

    with dictionary(write=True) as (db, _):
        term = db.scalar(select(Term).where(Term.physical_name == "cust_no"))
        term.public_approved = True
        term.domain.public_approved = True
        for link in term.words:
            link.word.public_approved = True
        public_id, domain_id = term.id, term.domain_id
    private_word = insert(admin, "words", word("외부범위점검단어", "privateaudit", source="INTERNAL", is_type_word=True))
    private_term = insert(admin, "terms", {
        "name": private_word["name"], "definition": "내부 활성 용어", "status": "ACTIVE", "source": "INTERNAL",
        "physical_name": "privateaudit", "domain_id": domain_id, "word_ids": [private_word["id"]],
    })
    draft = insert(admin, "terms", {
        "name": "외부범위점검초안", "definition": "출처만 공공 표준인 초안", "status": "DRAFT", "source": "MOIS_2025_11",
        "physical_name": "scope_audit_draft", "domain_id": domain_id, "word_ids": [private_word["id"]],
    })
    private_domain = insert(admin, "domains", {
        "name": "외부범위점검도메인", "definition": "내부 초안 도메인", "logical_type": "STRING", "source": "INTERNAL",
    })
    hidden = [("terms", private_term), ("terms", draft), ("words", private_word), ("domains", private_domain)]
    for kind, row in hidden:
        internal = admin.get(f"/api/v1/records/{kind}/{row['id']}")
        assert internal.status_code == 200
        assert internal.json()["result"]["created_by"] == "admin"

    path = "/api/v1/mcp-access"
    form = {"applicant": "외부 개발팀", "contact": "agent@example.test", "purpose": "AI Agent 명명규칙 확인"}
    with httpx.Client(base_url=url, headers=HEADERS) as applicant:
        assert applicant.get(path + "/requests").status_code == 401
        assert applicant.get("/api/v1/search").status_code == 401
        assert applicant.post(path + "/requests", json=form, headers={"Origin": "http://untrusted.invalid"}).status_code == 403
        submitted = applicant.post(path + "/requests", json=form)
        assert submitted.status_code == 201 and submitted.headers["cache-control"] == "no-store"
        code = submitted.json()["code"]
        request_id, _ = code.split(".")
        proof = {"code": code}
        assert applicant.post(path + "/status", json=proof).json()["status"] == "PENDING"
        assert applicant.post(path + "/claim", json=proof).status_code == 409
        assert applicant.post(path + "/status", json={"code": request_id + "." + "a" * 43}).status_code == 404
        rows = admin.get(path + "/requests").json()["items"]
        pending, = [row for row in rows if row["id"] == request_id]
        assert pending["applicant"] == form["applicant"] and pending["status"] == "PENDING"
        assert "claim_digest" not in pending and "token_digest" not in pending
        review = path + f"/requests/{request_id}/review"
        assert applicant.post(review, json={"action": "approve"}).status_code == 401
        assert admin.post(review, json={"action": "approve", "expires_in_days": 7}).json()["status"] == "APPROVED"
        assert admin.post(review, json={"action": "approve"}).status_code == 409
        started_at = int(time.time())
        claimed = applicant.post(path + "/claim", json=proof)
        assert claimed.status_code == 200 and claimed.headers["cache-control"] == "no-store"
        access = claimed.json()
        assert access["scope"] == "standards:read" and access["mcp_url"] == HEADERS["origin"] + "/mcp"
        assert started_at + 7 * 86400 <= access["expires_at"] <= int(time.time()) + 7 * 86400
        assert applicant.post(path + "/claim", json=proof).status_code == 409
        assert applicant.post(path + "/status", json=proof).json()["status"] == "ACTIVE"
        authorization = {"Authorization": "Bearer " + access["token"]}
        matches = applicant.get("/api/v1/search", params={"kind": "terms", "q": "cust_no"}, headers=authorization).json()
        item, = matches["result"]["items"]
        assert (item["name"], item["id"]) == ("고객번호", public_id)
        assert {"created_by", "updated_by", "created_at", "updated_at", "usage_notes"}.isdisjoint(item)
        public = applicant.get(f"/api/v1/records/terms/{public_id}", headers=authorization)
        assert public.status_code == 200 and "created_by" not in public.json()["result"]
        assert "created_by" in admin.get(f"/api/v1/records/terms/{public_id}").json()["result"]
        public_domain = applicant.get(f"/api/v1/records/domains/{domain_id}", headers=authorization).json()["result"]
        assert private_term["id"] not in {term["id"] for term in public_domain["referenced_terms"]}
        assert "conditions" not in public_domain["mappings"][0]
        for kind, row in hidden:
            filtered = applicant.get("/api/v1/search", params={"kind": kind, "q": row["name"]}, headers=authorization)
            assert filtered.json()["result"]["total"] == 0
            assert applicant.get(f"/api/v1/records/{kind}/{row['id']}", headers=authorization).status_code == 404
            if kind in {"terms", "domains"}:
                assert applicant.get(f"/api/v1/{kind}/{row['id']}", headers=authorization).status_code == 404
        assert applicant.get("/api/v1/tokens", headers=authorization).status_code == 401
        assert applicant.post("/api/v1/changes", json={"reason": "test"}, headers=authorization).status_code == 401

        async def resolve_approved_token():
            async with httpx.AsyncClient(headers=authorization) as client:
                async with streamable_http_client(url + "/mcp", http_client=client) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.call_tool("resolve_terms", {"logical_names": ["고객번호"],
                                                         "expected_revision": matches["dictionary_revision"]})
                        assert not result.isError
                        public_term = result.structuredContent["result"][0]["term"]
                        assert public_term["term_id"] == public_id
                        for record in [public_term, public_term["domain"], *public_term["words"]]:
                            assert {"created_by", "updated_by", "created_at", "updated_at", "usage_notes"}.isdisjoint(record)
                        found = await session.call_tool("search_dictionary", {"kind": "terms", "q": private_term["name"]})
                        assert found.structuredContent["result"]["total"] == 0
                        for kind, row in hidden:
                            if kind in {"terms", "domains"}:
                                key = "term" if kind == "terms" else "domain"
                                missing = await session.call_tool(f"get_{key}", {f"{key}_id": row["id"]})
                                assert missing.isError and json.loads(missing.content[0].text)["code"] == "NOT_FOUND"
                        internal_names = await session.call_tool("resolve_terms", {"logical_names": [private_term["name"]]})
                        assert internal_names.structuredContent["result"][0]["status"] == "NOT_FOUND"
                        code_names = await session.call_tool("resolve_code_names", {"code_names": [private_term["physical_name"]]})
                        assert code_names.structuredContent["result"][0]["status"] == "NOT_FOUND"
                        private_ddl = await session.call_tool("validate_schema", {"columns": [{
                            "term_id": private_term["id"], "physical_name": private_term["physical_name"], "physical_type": "varchar(20)",
                        }]})
                        failure = private_ddl.structuredContent["result"]
                        assert failure["applied"] == [] and failure["violations"][0]["rule_code"] == "UNKNOWN_TERM_ID"
                        approved_ddl = await session.call_tool("validate_schema", {
                            "ddl": "CREATE TABLE audit_scope (cust_no varchar(20))",
                            "expected_revision": matches["dictionary_revision"],
                        })
                        assert approved_ddl.structuredContent["result"]["status"] == "PASS"
        anyio.run(resolve_approved_token)

        assert admin.post(review, json={"action": "revoke"}).json()["status"] == "REVOKED"
        assert applicant.get("/api/v1/search", headers=authorization).status_code == 401
        assert applicant.post("/mcp", headers=authorization).status_code == 401
        assert applicant.post(path + "/status", json=proof).json()["status"] == "REVOKED"
        refused = applicant.post(path + "/requests", json=form).json()["code"]
        assert admin.post(path + f"/requests/{refused.split('.')[0]}/review", json={"action": "reject"}).json()["status"] == "REJECTED"
        assert applicant.post(path + "/claim", json={"code": refused}).status_code == 409


def test_real_mcp_sdk_and_revision(admin, url):
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    issued = admin.post("/api/v1/tokens", json={"label": "SDK", "expires_in_days": None}).json()
    assert issued["expires_at"] is None
    token = issued["token"]

    async def exercise():
        async with httpx.AsyncClient(headers={"authorization": "Bearer " + token}) as client:
            async with streamable_http_client(url + "/mcp", http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    initial = await session.initialize()
                    assert initial.protocolVersion == "2025-11-25"
                    listing = await session.list_tools()
                    assert {tool.name for tool in listing.tools} == {
                        "get_standard_policy", "search_dictionary", "get_term", "get_domain",
                        "resolve_terms", "resolve_code_names", "validate_schema",
                    }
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
                    demo = await call("search_dictionary", {**args, "source": "DEMO", "kind": "terms", "q": "cust_no"})
                    assert [item["source"] for item in demo["result"]["items"]] == ["DEMO"]
                    mydata = await call("search_dictionary", {**args, "source": "PUBLIC_MYDATA", "page_size": 1})
                    assert mydata["dictionary_revision"] == revision
                    assert (mydata["result"]["total"], mydata["result"]["next_page"]) == (456, 2)
                    personal = await call("search_dictionary", {**args, "kind": "mydata_items", "q": "주민등록표 등·초본"})
                    item, = personal["result"]["items"]
                    assert (item["source"], item["organization"], item["source_as_of"]) == ("PUBLIC_MYDATA", "행정안전부", "2026-12-02")
                    assert "physical_name" not in item
                    bundle = await call("search_dictionary", {**args, "source": "PUBLIC_MYDATA", "kind": "mydata_bundles", "q": "1060797"})
                    item, = bundle["result"]["items"]
                    assert item["bundle_code"] == "1060797" and item["source_url"].endswith("bundleSeqno=1060797")
                    assert {"name": "공무원 연금내역서", "organization": "공무원연금공단"} in item["members"]
                    unrelated = await call("search_dictionary", {**args, "source": "DEMO", "kind": "mydata_bundles"})
                    assert unrelated["result"]["total"] == 0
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


def test_public_timestamp_precision_round_trips_through_mcp(admin, url):
    import gzip

    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    from dictionary.public_seed import DATA_PATH, SOURCE

    with gzip.open(DATA_PATH, "rt", encoding="utf-8") as file:
        public = json.load(file)
    domain_data = next(row for row in public["domains"] if row["name"] == "연월일시분초D")
    domain = insert(admin, "domains", domain_data | {"source": SOURCE, "status": "ACTIVE"})
    entry = insert(admin, "words", word("정밀도검증시각", "ptstamp"))
    term = insert(admin, "terms", {
        "name": entry["name"], "definition": entry["definition"], "physical_name": entry["abbreviation"],
        "word_ids": [entry["id"]], "domain_id": domain["id"], "status": "ACTIVE",
    })
    token = admin.post("/api/v1/tokens", json={"label": "Public timestamp SDK"}).json()["token"]

    async def exercise():
        async with httpx.AsyncClient(headers={"authorization": "Bearer " + token}) as client:
            async with streamable_http_client(url + "/mcp", http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    lookup = await session.call_tool("get_domain", {"domain_id": domain["id"]})
                    assert not lookup.isError, lookup.content
                    info = lookup.structuredContent
                    assert info["result"]["physical_type"] == "timestamp(0) without time zone"
                    assert info["result"]["precision"] == 0
                    column = {"term_id": term["id"], "physical_name": term["physical_name"],
                              **{key: info["result"][key] for key in ("physical_type", "length", "precision", "scale")}}
                    payload = {"expected_revision": info["dictionary_revision"], "columns": [column]}
                    validated = await session.call_tool("validate_schema", payload)
                    assert not validated.isError, validated.content
                    assert validated.structuredContent["dictionary_revision"] == info["dictionary_revision"]
                    assert validated.structuredContent["result"]["status"] == "PASS"

                    zoned = {**column, "physical_type": "timestamptz"}
                    mismatch = await session.call_tool("validate_schema", {**payload, "columns": [zoned]})
                    assert not mismatch.isError, mismatch.content
                    assert mismatch.structuredContent["result"]["violations"][0]["rule_code"] == "TYPE_MISMATCH"

                    invalid = {**column, "physical_type": "decimal"}
                    rejected = await session.call_tool("validate_schema", {**payload, "columns": [invalid]})
                    assert rejected.isError
                    assert json.loads(rejected.content[0].text)["code"] == "INVALID_INPUT"
    anyio.run(exercise)


def test_mcp_validates_example_ddl_like_structured_columns(admin, url):
    import gzip
    from pathlib import Path

    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from sqlalchemy import select

    from dictionary.models import Session, Word
    from dictionary.public_seed import DATA_PATH, SOURCE

    with gzip.open(DATA_PATH, "rt", encoding="utf-8") as file:
        public = json.load(file)
    provenance = {"source": SOURCE, "status": "ACTIVE"}
    words = {row["abbreviation"]: row for row in public["words"]}
    domains = {row["name"]: row for row in public["domains"]}
    terms = {row["name"]: row for row in public["terms"]}
    word_ids = {}
    registered = {}
    for name in ("API명", "API사용여부", "API설명"):
        data = dict(terms[name])
        source_domain = domains[data.pop("domain")]
        pg_mapping, = source_domain["mappings"]
        family, width = pg_mapping["physical_type"].removesuffix(")").split("(")
        oracle_family = "varchar2" if family == "varchar" else family
        domain = insert(admin, "domains", source_domain | provenance | {"mappings": [pg_mapping,
            {"dbms": "oracle", "verified_version": "23ai", "physical_type": f"{oracle_family}({width} char)", "length": int(width),
             "conditions": "DB 환경과 제약 조건을 별도로 확인합니다."},
            {"dbms": "mysql", "verified_version": "8.4", "physical_type": f"{family}({width})", "length": int(width)},
        ]})
        parts = data["physical_name"].split("_")
        for abbr in parts:
            if abbr not in word_ids:
                with Session() as db:
                    existing = db.scalar(select(Word.id).where(
                        Word.abbreviation == abbr, Word.name == words[abbr]["name"], Word.status == "ACTIVE",
                    ))
                word_ids[abbr] = existing or insert(admin, "words", words[abbr] | provenance)["id"]
        registered[name] = insert(admin, "terms", data | provenance | {
            "domain_id": domain["id"], "word_ids": [word_ids[abbr] for abbr in parts],
        })

    alternate_word = insert(admin, "words", word("코드이름충돌", "apinm"))
    alternate_domain = insert(admin, "domains", {
        "name": "코드이름검사용", "definition": "코드 이름 검사용", "logical_type": "STRING",
        "length": 10, "length_unit": "CHAR", "status": "ACTIVE",
    })
    alternate = insert(admin, "terms", {
        "name": alternate_word["name"], "physical_name": "apinm", "definition": "코드 이름 검사용",
        "domain_id": alternate_domain["id"], "word_ids": [alternate_word["id"]], "status": "ACTIVE",
    })

    examples = Path(__file__).resolve().parents[1] / "examples"
    ddl = (examples / "api_registry_example.sql").read_text(encoding="utf-8")
    columns = [
        {"physical_name": "api_nm", "physical_type": "varchar(300)"},
        {"physical_name": "api_use_yn", "physical_type": "char(1)"},
        {"physical_name": "api_expln", "physical_type": "varchar(4000)"},
    ]
    token = admin.post("/api/v1/tokens", json={"label": "DDL SDK"}).json()["token"]

    async def exercise():
        async with httpx.AsyncClient(headers={"authorization": "Bearer " + token}) as client:
            async with streamable_http_client(url + "/mcp", http_client=client) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    policy = await session.call_tool("get_standard_policy")
                    revision = policy.structuredContent["dictionary_revision"]
                    assert policy.structuredContent["result"]["validated_dbms"] == ["postgresql", "oracle", "mysql"]
                    args = {"expected_revision": revision}

                    async def lookup(tool, inputs):
                        response = await session.call_tool(tool, {**args, **inputs})
                        assert not response.isError, response.content
                        assert response.structuredContent["dictionary_revision"] == revision
                        return response.structuredContent["result"]

                    logical_name = "API사용여부"
                    term_id = registered[logical_name]["id"]
                    matches = await lookup("search_dictionary", {"kind": "terms", "q": logical_name})
                    search_term = next(item for item in matches["items"] if item["id"] == term_id)
                    assert (search_term["physical_name"], search_term["code_name"]) == ("api_use_yn", "apiUseYn")
                    public_matches = await lookup("search_dictionary", {"source": SOURCE, "kind": "terms", "q": logical_name})
                    assert any(item["id"] == term_id and item["source"] == SOURCE for item in public_matches["items"])
                    forward, = await lookup("resolve_terms", {"logical_names": [logical_name]})
                    assert forward["status"] == "EXACT_MATCH" and forward["ready_for_code_naming"]
                    term = forward["term"]
                    assert (term["term_id"], term["physical_name"], term["code_name"]) == (term_id, "api_use_yn", "apiUseYn")
                    detail = await lookup("get_term", {"term_id": term_id, "code_style": "upperCamel"})
                    assert (detail["physical_name"], detail["code_name"], detail["code_style"]) == ("api_use_yn", "ApiUseYn", "upperCamel")
                    reverse = await lookup("resolve_code_names", {
                        "code_names": [term["code_name"], detail["code_name"], term["physical_name"], "noSuchName"],
                    })
                    for match in reverse[:3]:
                        assert match["status"] == "EXACT_MATCH" and match["ready_for_code_naming"]
                        assert (match["term"]["term_id"], match["term"]["logical_name"]) == (term_id, logical_name)
                    assert reverse[3]["status"] == "NOT_FOUND"
                    exact, ambiguous, no_mapping = await lookup("resolve_code_names", {"code_names": ["apiNm", "APINM", "apinm"]})
                    assert exact["term"]["term_id"] == registered["API명"]["id"]
                    assert ambiguous["status"] == "AMBIGUOUS" and not ambiguous["ready_for_code_naming"]
                    assert {item["term_id"] for item in ambiguous["terms"]} == {registered["API명"]["id"], alternate["id"]}
                    assert no_mapping["term"]["term_id"] == alternate["id"]
                    assert no_mapping["ready_for_code_naming"] and not no_mapping["ready_for_generation"]
                    mismatch = await session.call_tool("resolve_code_names", {"expected_revision": revision - 1, "code_names": [term["code_name"]]})
                    assert mismatch.isError and json.loads(mismatch.content[0].text)["code"] == "REVISION_MISMATCH"

                    table = {"name": "api_registry_example", "columns": columns}
                    for submitted, equivalent, status in (
                        (ddl, columns, "PASS"),
                        (ddl.replace("varchar(300)", "varchar(301)"),
                         [{**columns[0], "physical_type": "varchar(301)"}, *columns[1:]], "FAIL"),
                    ):
                        parsed = await session.call_tool("validate_schema", {**args, "ddl": submitted})
                        structured = await session.call_tool("validate_schema", {**args, "tables": [{**table, "columns": equivalent}]})
                        assert not parsed.isError and not structured.isError, (parsed.content, structured.content)
                        assert parsed.structuredContent == structured.structuredContent
                        assert parsed.structuredContent["dictionary_revision"] == revision
                        result = parsed.structuredContent["result"]
                        assert result["status"] == status
                        assert any(item["term_id"] == term_id and item["physical_name"] == term["physical_name"]
                                   and item["physical_type"] == "char(1)" for item in result["applied"])
                    for target, expected_type, incorrect_types in (
                        ("oracle", "CHAR(1 CHAR)", ["CHAR(2 CHAR)", "CHAR(1 BYTE)", "NUMBER(1)"]),
                        ("mysql", "CHAR(1)", ["CHAR(2)", "TINYINT(1)"]),
                    ):
                        options = {"target_dbms": target}
                        dialect_ddl = (examples / f"api_registry_example_{target}.sql").read_text(encoding="utf-8")
                        resolved, = await lookup("resolve_terms", {**options, "logical_names": [logical_name]})
                        assert resolved["term"]["term_id"] == term_id
                        assert resolved["mapping_status"] == "STORED_ONLY"
                        passed = await lookup("validate_schema", {**options, "ddl": dialect_ddl})
                        assert passed["status"] == "PASS" and not passed["violations"] and len(passed["applied"]) == 3
                        applied, = [entry for entry in passed["applied"] if entry["physical_name"] == "api_use_yn"]
                        assert (applied["term_id"], applied["domain_id"], applied["physical_type"]) == (
                            term_id, term["domain_id"], expected_type.lower(),
                        )
                        for wrong_type in incorrect_types:
                            failed = await lookup("validate_schema", {**options, "ddl": dialect_ddl.replace(expected_type, wrong_type)})
                            assert failed["status"] == "FAIL"
                            violation, = failed["violations"]
                            assert (violation["rule_code"], violation["column"], violation["expected"]) == (
                                "TYPE_MISMATCH", "api_use_yn", expected_type.lower(),
                            )
                        for invalid, code in ((dialect_ddl + "SELECT 1;", "UNSUPPORTED_DDL"),
                                              ("CREATE TABLE t AS SELECT 1;", "UNSUPPORTED_DDL")):
                            error = await session.call_tool("validate_schema", {**args, **options, "ddl": invalid})
                            assert error.isError and json.loads(error.content[0].text)["code"] == code
                    for invalid, code in (
                        ("CREATE TABLE incomplete (", "INVALID_DDL"),
                        (ddl + "\nSELECT 1;", "UNSUPPORTED_DDL"),
                        ("CREATE TABLE copied (LIKE api_registry_example);", "UNSUPPORTED_DDL"),
                        ("CREATE TABLE arrays (api_nm varchar(300)[]);", "UNSUPPORTED_DDL_TYPE"),
                    ):
                        error = await session.call_tool("validate_schema", {**args, "ddl": invalid})
                        assert error.isError
                        assert json.loads(error.content[0].text)["code"] == code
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
        "status": "ACTIVE", "mappings": [
            {"dbms": "mysql", "verified_version": "8.4", "physical_type": "tinyint(1)"},
            {"dbms": "oracle", "verified_version": "23ai", "physical_type": "boolean", "verification": "VERIFIED"},
            {"dbms": "postgresql", "verified_version": "17", "physical_type": "boolean", "verification": "VERIFIED"},
        ]})
    active = insert(admin, "terms", {"name": "보존", "physical_name": "retain", "definition": "현재", "domain_id": domain["id"],
        "word_ids": [a["id"]], "status": "ACTIVE"})
    previous = insert(admin, "terms", {"name": "이전", "physical_name": "legacy", "definition": "이전", "domain_id": domain["id"],
        "word_ids": [b["id"]], "status": "DEPRECATED", "replacement_term_id": active["id"]})
    results = admin.post("/api/v1/resolve", json={"logical_names": ["보존", "이전"], "target_dbms": "mysql"}).json()["result"]
    assert results[0]["status"] == "EXACT_MATCH" and results[0]["mapping_status"] == "STORED_ONLY"
    assert results[0]["term"]["physical_type"] == "tinyint(1)"
    assert results[1]["status"] == "DEPRECATED" and results[1]["term"]["replacement"]["term_id"] == active["id"]
    assert not any(row["ready_for_generation"] for row in results)
    policy = admin.get("/api/v1/policy").json()
    assert {"mysql", "oracle", "postgresql"} <= set(policy["result"]["stored_dbms"])
    assert policy["result"]["validated_dbms"] == ["postgresql", "oracle", "mysql"]
    mappings = admin.get(f"/api/v1/records/domains/{domain['id']}").json()["result"]["mappings"]
    assert {mapping["dbms"] for mapping in mappings} == {"mysql", "oracle", "postgresql"}
    for target, status, physical_type in [("oracle", "STORED_ONLY", "boolean"), ("postgresql", "SUPPORTED", "boolean")]:
        response = admin.post("/api/v1/resolve", json={"logical_names": ["보존"], "target_dbms": target,
                                                       "expected_revision": policy["dictionary_revision"]}).json()
        result, = response["result"]
        assert result["mapping_status"] == status and result["term"]["physical_type"] == physical_type
        assert result["ready_for_generation"] == (target == "postgresql")
    col = {"term_id": previous["id"], "physical_name": "legacy", "physical_type": "boolean"}
    assert admin.post("/api/v1/validate", json={"columns": [col]}).json()["result"]["violations"][0]["rule_code"] == "INACTIVE_TERM"


def test_public_release_preview_and_selected_approval(admin):
    from dictionary.models import Audit, Session
    from dictionary.public_seed import REASON, SOURCE

    public = {"source": SOURCE, "status": "ACTIVE"}
    initial = [word(name, abbr) for name, abbr in [
        ("공공변경", "rchange"), ("공공충돌", "rconflict"), ("공공폐기", "rretire"),
    ]]
    words = [insert(admin, "words", row | public) for row in initial]
    domain_data = {"name": "공공개정도메인", "definition": "개정판 테스트", "logical_type": "STRING"}
    domain = insert(admin, "domains", domain_data | public)
    term_data = {"name": "공공폐기", "definition": "폐기 대상 용어", "physical_name": "rretire"}
    retired_term = insert(admin, "terms", term_data | public | {
        "domain_id": domain["id"], "word_ids": [words[2]["id"]],
    })
    with Session.begin() as db:
        for kind, rows in (("words", words), ("domains", [domain]), ("terms", [retired_term])):
            db.add_all(Audit(revision=1, kind=kind, record_id=row["id"], actor="admin", reason=REASON, after=row)
                       for row in rows)

    assert edit(admin, "words", initial[1] | public | {"definition": "기관의 내부 편집"}, words[1]).status_code == 200
    release = "MOIS_2026_01"
    new_term = {"name": "공공신규", "definition": "새 공공 용어", "physical_name": "rnew", "domain": domain["name"]}
    request = {"release": release, "snapshot": {
        "workbook_sha256": "a" * 64, "counts": {"words": 3, "domains": 1, "terms": 1},
        "words": [initial[0] | {"definition": "개정된 정의"}, initial[1] | {"definition": "공공 개정안"}, word("공공신규", "rnew")],
        "domains": [domain_data], "terms": [new_term],
    }}

    def preview():
        response = admin.post("/api/v1/public-releases/preview", json=request)
        assert response.status_code == 200, response.text
        return response.json()

    def approve(staged, *selected):
        return admin.post("/api/v1/public-releases/apply", json=request | {
            "expected_revision": staged["dictionary_revision"], "confirmation": staged["result"]["confirmation"],
            "selected": selected, "reason": "개정판 승인 검증",
        })

    staged = preview()
    plans = {(row["kind"], row["name"]): row for row in staged["result"]["changes"]}
    assert {key: row["action"] for key, row in plans.items()} == {
        ("words", "공공변경"): "UPDATE", ("words", "공공충돌"): "UPDATE",
        ("words", "공공폐기"): "RETIRE", ("terms", "공공폐기"): "RETIRE",
        ("words", "공공신규"): "ADD", ("terms", "공공신규"): "ADD",
    }
    conflict = plans["words", "공공충돌"]
    assert conflict["conflict"] == "LOCAL_EDIT" and conflict["current"]["definition"] == "기관의 내부 편집"
    assert plans["terms", "공공신규"]["requires"] == [["words", "공공신규"]]
    assert plans["words", "공공폐기"]["affected_terms"] == ["공공폐기"]
    assert approve(staged, ("words", "공공충돌")).json()["code"] == "RELEASE_SELECTION"
    assert approve(staged, ("terms", "공공신규")).json()["code"] == "RELEASE_DEPENDENCY"
    assert approve(staged, ("words", "공공폐기"), ("words", "공공변경")).json()["code"] == "ACTIVE_REFERENCE"
    current = admin.get("/api/v1/records/words/" + words[0]["id"]).json()
    assert current["dictionary_revision"] == staged["dictionary_revision"]
    assert current["result"]["definition"] == initial[0]["definition"]

    insert(admin, "words", word("개정사전동시수정", "rvconcur"))
    assert approve(staged, ("words", "공공변경")).json()["code"] == "REVISION_MISMATCH"
    staged = preview()
    approved = approve(staged, ("words", "공공신규"), ("terms", "공공신규"), ("words", "공공폐기"), ("terms", "공공폐기"))
    assert approved.status_code == 200, approved.text
    outcome = approved.json()
    rev = outcome["dictionary_revision"]
    assert rev == staged["dictionary_revision"] + 1 and outcome["result"]["approved"] == 4
    assert admin.get("/api/v1/terms/" + retired_term["id"]).json()["result"]["status"] == "DEPRECATED"
    assert admin.post("/api/v1/resolve", json={"logical_names": ["공공신규"]}).json()["result"][0]["status"] == "EXACT_MATCH"

    remaining = preview()["result"]["changes"]
    assert {row["name"] for row in remaining} == {"공공변경", "공공충돌"}
    history = admin.get("/api/v1/audit", params={"limit": 20}).json()["result"]
    audits = [row for row in history if row["revision"] == rev and row["kind"] in {"words", "terms"}]
    assert len(audits) == 4
    assert {(row["before"]["status"] if row["before"] else None, row["after"]["status"]) for row in audits} == {
        (None, "ACTIVE"), ("ACTIVE", "DEPRECATED"),
    }
    assert all(row["after"]["source"] == release and row["actor"] == "admin" for row in audits)
    assert len([row for row in history if row["revision"] == rev and row["kind"] == "public_release"]) == 4
    updated = approve(preview(), ("words", "공공변경"))
    assert updated.status_code == 200, updated.text
    current = admin.get("/api/v1/records/words/" + words[0]["id"]).json()["result"]
    assert current["definition"] == "개정된 정의"
    changed_file = request | {"snapshot": request["snapshot"] | {"workbook_sha256": "b" * 64}}
    assert admin.post("/api/v1/public-releases/preview", json=changed_file).json()["code"] == "RELEASE_CHECKSUM_MISMATCH"

    from dictionary.models import Session, Word
    from dictionary.rules import WordInput

    with Session() as db:
        assert db.get(Word, current["id"]).public_approved
    edit_data = {key: current[key] for key in WordInput.model_fields}
    edited = edit(admin, "words", edit_data | {"definition": "실무 내부 변경"}, current)
    assert edited.status_code == 200
    with Session() as db:
        assert not db.get(Word, current["id"]).public_approved


def test_public_scope_backfills_only_approved_versions():
    from importlib import import_module

    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    import sqlalchemy as sa

    revision = import_module("migrations.versions.0006_public_read_scope")
    metadata = sa.MetaData()
    records = {kind: sa.Table(
        kind, metadata, sa.Column("id", sa.String, primary_key=True), sa.Column("status", sa.String),
        sa.Column("source", sa.String), sa.Column("record_version", sa.Integer),
    ) for kind in ("words", "domains", "terms")}
    audit = sa.Table("audit", metadata, sa.Column("record_id", sa.String), sa.Column("kind", sa.String),
                     sa.Column("revision", sa.Integer), sa.Column("reason", sa.String), sa.Column("after", sa.JSON))
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as db:
            metadata.create_all(db)
            seed_approval = {"revision": 1, "reason": revision.SEED_REASON, "after": {"record_version": 1}}
            newer_source = "MOIS_2026_11"
            db.execute(audit.insert(), [
                {**seed_approval, "kind": "words", "record_id": "seed"},
                {**seed_approval, "kind": "words", "record_id": "edited"},
                {**seed_approval, "kind": "domains", "record_id": "mapping"},
                {"kind": "domains", "record_id": "mapping", "revision": 2, "reason": revision.MAPPING_REASON,
                 "after": {"record_version": 2}},
                {"kind": "public_release", "record_id": "release", "revision": 3, "reason": "승인",
                 "after": {"key": ["terms", "새용어"], "record": {
                     "record_version": 1, "status": "ACTIVE", "source": newer_source}}},
            ])
            db.execute(records["words"].insert(), [
                {"id": key, "record_version": version, "status": "ACTIVE", "source": revision.SEED_SOURCE}
                for key, version in [("seed", 1), ("edited", 2), ("source-only", 1)]
            ])
            db.execute(records["domains"].insert(), {"id": "mapping", "record_version": 2, "status": "ACTIVE",
                                                     "source": revision.SEED_SOURCE})
            db.execute(records["terms"].insert(), {"id": "release", "record_version": 1, "status": "ACTIVE",
                                                   "source": newer_source})
            with Operations.context(MigrationContext.configure(db)):
                revision.upgrade()
            assert dict(db.execute(sa.text("SELECT id, public_approved FROM words")).all()) == {
                "seed": 1, "edited": 0, "source-only": 0,
            }
            assert db.scalar(sa.text("SELECT public_approved FROM domains")) == 1
            assert db.scalar(sa.text("SELECT public_approved FROM terms")) == 1
    finally:
        engine.dispose()
