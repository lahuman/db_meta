import csv
import json
import logging
from contextlib import asynccontextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from pydantic import Field, StringConstraints, ValidationError, field_validator, model_validator
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.routing import Route

from dictionary.access import router as access_router
from dictionary.auth import COOKIE, PASSWORDS, PUBLIC_URL, ReadScope, admin, credentials_user, csrf, current_user, dictionary_reader, digest, issue, mcp_read_scope
from dictionary.contracts import CsvImport, DomainQuery, Edit, PublicRelease, PublicReleaseApproval, Resolve, Search, Target, TermQuery, Validate
from dictionary.models import Audit, Credential, Session, Term, TermWord, User
from dictionary.public_release import approve_release, plan_release
from dictionary.rules import Input, Kind, RuleError
from dictionary.service import apply_record, check_terms, csv_changes, dictionary, envelope, export_csv, mutate, public_record, record, snapshot
from dictionary.tools import TOOLS, run


mcp = Server("data-standards-dictionary", version="1.0.0")
mcp_scope: ContextVar[ReadScope] = ContextVar("mcp_scope", default="external")


@mcp.list_tools()
async def list_tools():
    return [
        types.Tool(name=name, description=description, inputSchema=model.model_json_schema(),
                   outputSchema=output.model_json_schema(),
                   annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
        for name, (model, output, description) in TOOLS.items()
    ]


@mcp.call_tool()
async def call_tool(name, arguments):
    try:
        if name not in TOOLS:
            raise RuleError("UNKNOWN_TOOL", "등록된 도구 이름을 확인하세요.")
        request = TOOLS[name][0].model_validate(arguments)
        result = await run_in_threadpool(run, name, request, public_only=mcp_scope.get() == "external")
        return TOOLS[name][1].model_validate(result).model_dump(mode="json")
    except RuleError as error:
        payload = {"code": error.code, "message": str(error), "details": error.details}
    except ValidationError as error:
        payload = {"code": "INVALID_INPUT", "details": error.errors(include_input=False, include_context=False)}
    except SQLAlchemyError:
        logging.getLogger(__name__).error("MCP database operation failed")
        payload = {"code": "DATABASE_UNAVAILABLE", "message": "사전 데이터베이스에 연결할 수 없습니다."}
    return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))])


class McpRoute:
    async def __call__(self, scope, receive, send):
        request = Request(scope)
        origins = request.headers.getlist("origin")
        if origins and origins != [PUBLIC_URL]:
            await JSONResponse({"error": "invalid_origin"}, 403)(scope, receive, send)
            return
        scheme, _, raw = request.headers.get("authorization", "").partition(" ")
        try:
            read_scope = await run_in_threadpool(mcp_read_scope, raw) if scheme.lower() == "bearer" else None
        except SQLAlchemyError:
            await JSONResponse({"error": "database_unavailable"}, 503)(scope, receive, send)
            return
        if read_scope is None:
            await JSONResponse({"error": "invalid_token"}, 401, headers={"WWW-Authenticate": 'Bearer scope="standards:read"'})(scope, receive, send)
            return
        context = mcp_scope.set(read_scope)
        try:
            await scope["app"].state.mcp_manager.handle_request(scope, receive, send)
        finally:
            mcp_scope.reset(context)


@asynccontextmanager
async def lifespan(application):
    manager = StreamableHTTPSessionManager(mcp, json_response=True, stateless=True, max_request_body_size=1_100_000)
    application.state.mcp_manager = manager
    async with manager.run():
        yield


app = FastAPI(title="데이터 표준사전", version="1.0.0", lifespan=lifespan,
              docs_url="/api/v1/docs", openapi_url="/api/v1/openapi.json")
app.router.routes.append(Route("/mcp", McpRoute(), methods=["GET", "POST", "DELETE"]))
app.include_router(access_router)
API = "/api/v1"
Viewer = Annotated[User, Depends(current_user)]
Admin = Annotated[User, Depends(admin)]
Reader = Annotated[ReadScope, Depends(dictionary_reader)]


@app.exception_handler(RuleError)
async def rule_error(_, error):
    return JSONResponse({"code": error.code, "message": str(error), "details": error.details}, error.status)


@app.exception_handler(ValidationError)
async def input_error(_, error):
    return JSONResponse({"code": "INVALID_FIELDS", "details": error.errors(include_input=False, include_context=False)}, 422)


@app.exception_handler(RequestValidationError)
async def request_error(_, error):
    details = [{key: item[key] for key in ("loc", "msg", "type")} for item in error.errors()]
    return JSONResponse({"code": "INVALID_FIELDS", "details": details}, 422)


@app.exception_handler(SQLAlchemyError)
async def database_error(_, error):
    logging.getLogger(__name__).error("Database operation failed (%s)", type(error).__name__)
    return JSONResponse({"code": "DATABASE_UNAVAILABLE", "message": "데이터베이스 상태를 확인한 뒤 다시 시도하세요."}, 503)


@app.get("/health")
def health():
    with Session() as db:
        db.execute(text("SELECT 1 FROM policy WHERE id = 1")).scalar_one()
    return {"status": "ok"}


class Login(Input):
    username: str = Field(min_length=1, max_length=64)
    password: Annotated[str, StringConstraints(min_length=1, max_length=256, strip_whitespace=False)]


class UserInput(Login):
    role: Literal["ADMIN", "VIEWER"]


class RoleInput(Input):
    role: Literal["ADMIN", "VIEWER"]


class TokenInput(Input):
    label: str = Field(min_length=1, max_length=100)
    hours: int = Field(default=24, ge=1, le=720)
    expires_in_days: Literal[1, 7, 30, 365] | None = Field(default=1, description="발급일 기준 일 수. null은 유효기간 없음")

    @field_validator("expires_in_days", mode="before")
    @classmethod
    def check_day_type(cls, value):
        if value is not None and type(value) is not int:
            raise ValueError("유효기간은 정수 일 수 또는 null로 지정하세요.")
        return value

    @model_validator(mode="after")
    def check_expiry(self):
        if {"hours", "expires_in_days"} <= self.model_fields_set:
            raise ValueError("hours와 expires_in_days 중 하나만 지정하세요.")
        return self


@app.post(API + "/login")
def login(data: Login, request: Request, response: Response):
    csrf(request)
    with Session.begin() as db:
        user = credentials_user(db, data.username, data.password)
        if user is None:
            raise HTTPException(401, "아이디와 비밀번호를 확인하세요.")
        raw, _ = issue(db, user.username, "web:session", "web", 8 * 3600)
    response.set_cookie(COOKIE, raw, max_age=8 * 3600, httponly=True, samesite="strict", secure=urlsplit(PUBLIC_URL).scheme == "https")
    response.headers["Cache-Control"] = "no-store"
    return {"username": user.username, "role": user.role}


@app.post(API + "/logout")
def logout(request: Request, response: Response, _: Viewer):
    with Session.begin() as db:
        db.get(Credential, digest(request.cookies[COOKIE])).revoked = True
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get(API + "/me")
def me(user: Viewer):
    return {"username": user.username, "role": user.role, "mcp_url": PUBLIC_URL + "/mcp"}


@app.get(API + "/users")
def users(_: Admin):
    with Session() as db:
        return [{"username": user.username, "role": user.role} for user in db.scalars(select(User).order_by(User.username))]


@app.post(API + "/users", status_code=201)
def create_user(data: UserInput, _: Admin):
    if len(data.password) < 12:
        raise HTTPException(422, "12자 이상의 비밀번호를 입력하세요.")
    with dictionary(write=True) as (db, _):
        if db.get(User, data.username):
            raise HTTPException(409, "이미 등록된 아이디입니다.")
        db.add(User(username=data.username, role=data.role, password_hash=PASSWORDS.hash(data.password)))
    return {"username": data.username, "role": data.role}


@app.patch(API + "/users/{username}")
def update_role(username: str, data: RoleInput, actor: Admin):
    with dictionary(write=True) as (db, _):
        user = db.get(User, username)
        if user is None:
            raise HTTPException(404, "사용자를 찾을 수 없습니다.")
        if db.get(User, actor.username).role != "ADMIN":
            raise HTTPException(403, "관리자 권한이 필요합니다.")
        if user.role == "ADMIN" and data.role == "VIEWER" and db.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN")) == 1:
            raise HTTPException(409, "관리자 계정을 한 개 이상 유지하세요.")
        user.role = data.role
    return {"username": username, "role": data.role}


@app.post(API + "/tokens", status_code=201)
def create_token(data: TokenInput, user: Viewer, response: Response):
    lifetime = None
    if "hours" in data.model_fields_set:
        lifetime = data.hours * 3600
    elif data.expires_in_days is not None:
        lifetime = data.expires_in_days * 86400
    with Session.begin() as db:
        raw, row = issue(db, user.username, "standards:read", data.label, lifetime)
    response.headers["Cache-Control"] = "no-store"
    return {"token": raw, "id": row.id, "scope": row.scope, "expires_at": row.expires_at}


@app.get(API + "/tokens")
def tokens(user: Viewer):
    with Session() as db:
        return [{key: getattr(row, key) for key in ("id", "label", "expires_at", "revoked")}
                for row in db.scalars(select(Credential).where(Credential.owner == user.username, Credential.scope == "standards:read"))]


@app.delete(API + "/tokens/{key}")
def revoke_token(key: str, user: Viewer):
    with Session.begin() as db:
        row = db.scalar(select(Credential).where(Credential.id == key, Credential.owner == user.username, Credential.scope == "standards:read"))
        if row is None:
            raise HTTPException(404, "토큰을 찾을 수 없습니다.")
        row.revoked = True
    return {"revoked": True}


@app.get(API + "/policy", response_model=TOOLS["get_standard_policy"][1])
def get_policy(scope: Reader, data: Annotated[Target, Query()]):
    return run("get_standard_policy", data, public_only=scope == "external")


@app.get(API + "/search", response_model=TOOLS["search_dictionary"][1])
def get_search(scope: Reader, data: Annotated[Search, Query()]):
    return run("search_dictionary", data, public_only=scope == "external")


@app.post(API + "/resolve", response_model=TOOLS["resolve_terms"][1])
def post_resolve(data: Resolve, _: Viewer):
    return run("resolve_terms", data)


@app.post(API + "/validate", response_model=TOOLS["validate_schema"][1])
def post_validate(data: Validate, _: Viewer):
    return run("validate_schema", data)


@app.get(API + "/terms/{term_id}", response_model=TOOLS["get_term"][1])
def get_term(scope: Reader, data: Annotated[TermQuery, Depends()]):
    return run("get_term", data, public_only=scope == "external")


@app.get(API + "/domains/{domain_id}", response_model=TOOLS["get_domain"][1])
def get_domain(scope: Reader, data: Annotated[DomainQuery, Depends()]):
    return run("get_domain", data, public_only=scope == "external")


@app.get(API + "/records/{kind}/{key}")
def get_record(kind: Kind, key: str, scope: Reader):
    public_only = scope == "external"
    with dictionary() as (db, policy):
        item = snapshot(record(db, kind, key, public_only=public_only), public_only=public_only)
        if kind in {"words", "domains"}:
            query = select(Term)
            query = (query.where(Term.id.in_(select(TermWord.term_id).where(TermWord.word_id == key)))
                     if kind == "words" else query.where(Term.domain_id == key))
            if public_only:
                query = query.where(public_record(Term))
            item["referenced_terms"] = [{"id": row.id, "name": row.name, "status": row.status} for row in db.scalars(query)]
        return envelope(policy, item)


@app.post(API + "/changes/preview")
@app.post(API + "/changes")
def edit(data: Edit, user: Admin, request: Request):
    preview = request.url.path.endswith("/preview")
    with dictionary(write=True, expected_revision=data.expected_revision) as (db, policy):
        result = mutate(db, policy, [change.model_dump() for change in data.changes], user.username, data.reason,
                        preview, data.confirmation, data.naming)
        response = envelope(policy, result)
        if preview:
            db.rollback()
        return response


@app.get(API + "/csv/{kind}")
def download(kind: Kind, _: Viewer, template: bool = False):
    with dictionary() as (db, _):
        content = export_csv(db, kind, template)
    return Response("\ufeff" + content, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{kind}.csv"'})


@app.post(API + "/imports/preview")
@app.post(API + "/imports")
def import_csv(data: CsvImport, user: Admin, request: Request):
    preview = request.url.path.endswith("/preview")
    try:
        changes, errors = csv_changes(data.kind, data.content)
    except csv.Error as error:
        raise RuleError("CSV_FORMAT", "CSV 인용부호와 열 구분을 확인하세요.") from error
    with dictionary(write=True, expected_revision=data.expected_revision) as (db, policy):
        positions = {}
        with db.begin_nested() as staged:
            for change in changes:
                try:
                    with db.begin_nested():
                        row, _ = apply_record(db, data.kind, change["id"], change["record_version"], change["data"], user.username)
                        positions[row.id] = change["line"]
                except RuleError as error:
                    errors.append({"line": change["line"], "message": str(error)})
                except IntegrityError:
                    errors.append({"line": change["line"], "message": "기존 이름·약어·물리명과 중복되거나 참조가 유효하지 않습니다."})
            if not errors:
                try:
                    check_terms(db, policy.naming)
                except RuleError as error:
                    errors.append({"line": positions.get((error.details or {}).get("term_id")), "message": str(error), "details": error.details})
            staged.rollback()
        if not changes and not errors:
            raise RuleError("CSV_EMPTY", "CSV에 반영할 데이터 행을 추가하세요.")
        if errors:
            if not preview:
                raise RuleError("CSV_ROWS", "CSV 오류를 수정하세요.", errors)
            return envelope(policy, {"errors": errors, "row_count": len(changes) + len(errors)})
        result = mutate(db, policy, changes, user.username, data.reason, preview, data.confirmation, require_confirmation=True)
        response = envelope(policy, {**result, "errors": [], "row_count": len(changes)})
        if preview:
            db.rollback()
        return response


@app.post(API + "/public-releases/preview")
def preview_public_release(data: PublicRelease, _: Admin):
    with dictionary() as (db, policy):
        confirmation, changes, *_ = plan_release(db, policy, data)
        return envelope(policy, {"confirmation": confirmation, "changes": list(changes.values())})


@app.post(API + "/public-releases/apply")
def apply_public_release(data: PublicReleaseApproval, user: Admin):
    with dictionary(write=True, expected_revision=data.expected_revision) as (db, policy):
        return envelope(policy, approve_release(db, policy, data, user.username))


@app.get(API + "/audit")
def history(_: Admin, limit: int = Query(50, ge=1, le=100), before_id: int | None = None):
    with dictionary() as (db, policy):
        query = select(Audit).order_by(Audit.id.desc()).limit(limit)
        if before_id is not None:
            query = query.where(Audit.id < before_id)
        return envelope(policy, [snapshot(row) for row in db.scalars(query)])


dist = Path("web/dist")
if dist.is_dir():
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")


@app.get("/", include_in_schema=False)
def index():
    if (dist / "index.html").is_file():
        return FileResponse(dist / "index.html")
    return Response("웹 화면은 web에서 npm run build 후 제공됩니다.", media_type="text/plain")
