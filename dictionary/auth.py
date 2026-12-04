import hashlib
import os
import secrets
import time
from typing import Literal
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import HTTPException, Request
from sqlalchemy import select

from dictionary.models import Credential, McpAccessRequest, Session, User


PASSWORDS = PasswordHasher()
DUMMY = PASSWORDS.hash(secrets.token_urlsafe(32))
PUBLIC_URL = os.getenv("PUBLIC_URL", "http://localhost:8000").rstrip("/")
COOKIE = "standards_session"
ReadScope = Literal["internal", "external"]


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def issue(db, owner, scope, label, lifetime: int | None):
    raw = secrets.token_urlsafe(32)
    row = Credential(id=str(uuid4()), digest=digest(raw), owner=owner, scope=scope,
                     label=label, expires_at=None if lifetime is None else int(time.time()) + lifetime)
    db.add(row)
    return raw, row


def authenticate(raw, scope):
    if not raw or len(raw) > 128:
        return None
    with Session() as db:
        cred = db.get(Credential, digest(raw))
        if cred is None or cred.scope != scope or cred.revoked:
            return None
        if cred.expires_at is None and scope != "standards:read":
            return None
        if cred.expires_at is not None and cred.expires_at <= time.time():
            return None
        return db.get(User, cred.owner)


def mcp_read_scope(raw) -> ReadScope | None:
    if not raw or len(raw) > 128:
        return None
    if authenticate(raw, "standards:read") is not None:
        return "internal"
    with Session() as db:
        record = db.scalar(select(McpAccessRequest).where(McpAccessRequest.token_digest == digest(raw)))
        if (record and record.decision == "APPROVED" and record.claimed_at is not None
                and record.revoked_at is None and (record.expires_at is None or record.expires_at > time.time())):
            return "external"
    return None


def dictionary_reader(request: Request) -> ReadScope:
    authorization = request.headers.get("authorization")
    if authorization is None:
        current_user(request)
        return "internal"
    scheme, _, raw = authorization.partition(" ")
    scope = mcp_read_scope(raw) if scheme.lower() == "bearer" else None
    if scope is None:
        raise HTTPException(401, "유효한 읽기 전용 토큰을 입력하세요.")
    return scope


def csrf(request: Request):
    if request.headers.get("origin") != PUBLIC_URL or request.headers.get("x-standards-request") != "1":
        raise HTTPException(403, "서비스 주소와 요청 헤더를 확인하세요.")


def current_user(request: Request):
    user = authenticate(request.cookies.get(COOKIE), "web:session")
    if user is None:
        raise HTTPException(401, "로그인이 필요합니다.")
    if request.method not in {"GET", "HEAD"}:
        csrf(request)
    return user


def admin(request: Request):
    user = current_user(request)
    if user.role != "ADMIN":
        raise HTTPException(403, "관리자 권한이 필요합니다.")
    return user


def credentials_user(db, username, password):
    user = db.get(User, username)
    try:
        PASSWORDS.verify(user.password_hash if user else DUMMY, password)
    except VerifyMismatchError:
        return None
    return user
