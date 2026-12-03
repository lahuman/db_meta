import secrets
import time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import Field
from sqlalchemy import func, select, update

from dictionary.auth import PUBLIC_URL, admin, csrf, digest
from dictionary.models import McpAccessRequest, Session, User
from dictionary.rules import Input


router = APIRouter(prefix="/api/v1/mcp-access", tags=["MCP 접근 신청"])
CLAIM_SECONDS = 7 * 86400
Reviewer = Annotated[User, Depends(admin)]


class Application(Input):
    applicant: str = Field(min_length=1, max_length=100)
    contact: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    purpose: str = Field(min_length=1, max_length=1000)


class Claim(Input):
    code: str = Field(pattern=r"^[a-f0-9-]{36}\.[A-Za-z0-9_-]{43}$")


class Review(Input):
    action: Literal["approve", "reject", "revoke"]
    expires_in_days: Literal[1, 7, 30, 365] | None = 30


def application_status(row, now):
    if row.revoked_at is not None:
        return "REVOKED"
    if row.decision != "APPROVED":
        return row.decision
    if row.claimed_at is None:
        return "CLAIM_EXPIRED" if row.reviewed_at + CLAIM_SECONDS <= now else "APPROVED"
    return "EXPIRED" if row.expires_at is not None and row.expires_at <= now else "ACTIVE"


def public_status(row, now):
    return {"status": application_status(row, now), "expires_in_days": row.expires_in_days,
            "claim_until": row.reviewed_at + CLAIM_SECONDS if row.decision == "APPROVED" else None,
            "expires_at": row.expires_at}


def by_code(db, code):
    key, secret = code.split(".", 1)
    row = db.get(McpAccessRequest, key)
    if row is None or not secrets.compare_digest(row.claim_digest, digest(secret)):
        raise HTTPException(404, "신청 확인 코드를 확인하세요.")
    return row


@router.post("/requests", status_code=201, dependencies=[Depends(csrf)])
def submit(data: Application, response: Response):
    key, secret = str(uuid4()), secrets.token_urlsafe(32)
    with Session.begin() as db:
        db.add(McpAccessRequest(id=key, claim_digest=digest(secret), **data.model_dump(),
                                created_at=int(time.time()), decision="PENDING"))
    response.headers["Cache-Control"] = "no-store"
    return {"code": f"{key}.{secret}", "status": "PENDING"}


@router.post("/status", dependencies=[Depends(csrf)])
def status(data: Claim, response: Response):
    response.headers["Cache-Control"] = "no-store"
    with Session() as db:
        return public_status(by_code(db, data.code), int(time.time()))


@router.post("/claim", dependencies=[Depends(csrf)])
def claim(data: Claim, response: Response):
    now = int(time.time())
    raw = secrets.token_urlsafe(32)
    with Session.begin() as db:
        row = by_code(db, data.code)
        if application_status(row, now) != "APPROVED":
            raise HTTPException(409, "토큰을 받을 수 있는 승인 상태가 아닙니다.")
        expires = None if row.expires_in_days is None else now + row.expires_in_days * 86400
        updated = db.execute(update(McpAccessRequest).where(
            McpAccessRequest.id == row.id, McpAccessRequest.decision == "APPROVED", McpAccessRequest.claimed_at.is_(None),
            McpAccessRequest.revoked_at.is_(None), McpAccessRequest.reviewed_at > now - CLAIM_SECONDS,
        ).values(claimed_at=now, token_digest=digest(raw), expires_at=expires))
        if updated.rowcount != 1:
            raise HTTPException(409, "토큰 수령 상태가 변경되었습니다. 상태를 다시 확인하세요.")
    response.headers["Cache-Control"] = "no-store"
    return {"token": raw, "scope": "standards:read", "mcp_url": PUBLIC_URL + "/mcp", "expires_at": expires}


@router.get("/requests")
def list_requests(_: Reviewer, response: Response, page: Annotated[int, Query(ge=1, le=10000)] = 1,
                  pending: bool = True):
    response.headers["Cache-Control"] = "no-store"
    with Session() as db:
        query = select(McpAccessRequest)
        if pending:
            query = query.where(McpAccessRequest.decision == "PENDING")
        rows = list(db.scalars(query.order_by(McpAccessRequest.created_at.desc(), McpAccessRequest.id).offset((page - 1) * 25).limit(26)))
        now = int(time.time())
        return {"next_page": page + 1 if len(rows) > 25 else None, "items": [
            {**public_status(row, now), "id": row.id, "applicant": row.applicant, "contact": row.contact,
             "purpose": row.purpose, "created_at": row.created_at, "reviewed_by": row.reviewed_by,
             "reviewed_at": row.reviewed_at, "revoked_by": row.revoked_by, "revoked_at": row.revoked_at}
            for row in rows[:25]]}


@router.post("/requests/{key}/review")
def review(key: str, data: Review, actor: Reviewer):
    now = int(time.time())
    statement = update(McpAccessRequest).where(McpAccessRequest.id == key)
    if data.action == "revoke":
        statement = statement.where(McpAccessRequest.decision == "APPROVED", McpAccessRequest.revoked_at.is_(None)).values(
            revoked_at=now, revoked_by=actor.username)
    else:
        approved = data.action == "approve"
        statement = statement.where(McpAccessRequest.decision == "PENDING").values(
            decision="APPROVED" if approved else "REJECTED", expires_in_days=data.expires_in_days if approved else None,
            reviewed_at=now, reviewed_by=actor.username)
    with Session.begin() as db:
        row = db.scalar(statement.returning(McpAccessRequest))
        if row is None:
            raise HTTPException(409, "처리할 수 없는 신청 상태입니다. 목록을 새로 고치세요.")
        return public_status(row, now)
