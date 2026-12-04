"""Exercise the Nginx policy against a disposable HTTPS deployment."""

import argparse
import asyncio
import os
import ssl

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


ADMIN_IP = "127.0.0.2"
PUBLIC_IP = "127.0.0.3"
LOGIN = "/api/v1/login"
REQUESTS = "/api/v1/mcp-access/requests"
STATUS = "/api/v1/mcp-access/status"
CLAIM = "/api/v1/mcp-access/claim"


async def verify(port, certificate):
    base = f"https://127.0.0.1:{port}"
    tls = ssl.create_default_context(cafile=certificate)
    browser_headers = {"Origin": base, "X-Standards-Request": "1"}
    login = {"username": "proxy-test-admin", "password": os.environ["PROXY_SMOKE_PASSWORD"]}
    form = {"applicant": "Proxy test", "contact": "proxy-smoke@example.test", "purpose": "Isolated HTTPS check"}

    def connected(ip, headers=None):
        return httpx.AsyncClient(
            base_url=base, headers=headers, trust_env=False, timeout=15,
            transport=httpx.AsyncHTTPTransport(local_address=ip, verify=tls, trust_env=False),
        )

    async def burst(client, path, payload, attempts, accepted, retry_after):
        replies = await asyncio.gather(*(client.post(path, json=payload) for _ in range(attempts)))
        statuses = {reply.status_code for reply in replies}
        assert statuses == {accepted, 429}, (path, statuses)
        for rejected in (reply for reply in replies if reply.status_code == 429):
            assert rejected.json() == {"detail": "Too many requests"}
            assert rejected.headers["Retry-After"] == str(retry_after)
        print(f"{path}: accepted {accepted}, over limit 429", flush=True)

    async with connected(ADMIN_IP, browser_headers) as admin, connected(PUBLIC_IP, browser_headers) as public:
        assert (await public.get("/?connect=1")).status_code == 200
        assert (await public.post(LOGIN, json=login, headers={"X-Forwarded-For": ADMIN_IP})).status_code == 403
        assert (await public.get("/api/v1/users")).status_code == 403
        assert (await public.get("/api/v1/openapi.json")).status_code == 403
        assert (await public.get(REQUESTS)).status_code == 403
        signed_in = await admin.post(LOGIN, json=login)
        assert signed_in.status_code == 200, signed_in.text
        assert "Secure" in signed_in.headers["Set-Cookie"]
        assert (await admin.get("/api/v1/me")).status_code == 200
        admin_cookie = {"Cookie": "standards_session=" + admin.cookies["standards_session"]}
        assert (await public.get("/api/v1/policy", headers=admin_cookie)).status_code == 401
        print("Internal admin login 200; external admin routes 403; admin cookie stripped on external reads", flush=True)

        submitted = await public.post(REQUESTS, json=form)
        assert submitted.status_code == 201, submitted.text
        receipt = {"code": submitted.json()["code"]}
        pending = await public.post(STATUS, json=receipt)
        assert pending.json()["status"] == "PENDING"
        request_id = receipt["code"].split(".")[0]
        review = f"{REQUESTS}/{request_id}/review"
        assert (await public.post(review, json={"action": "approve"})).status_code == 403
        approval = await admin.post(review, json={"action": "approve", "expires_in_days": 1})
        assert approval.status_code == 200, approval.text
        assert (await public.post(STATUS, json=receipt)).json()["status"] == "APPROVED"
        claimed = await public.post(CLAIM, json=receipt)
        assert claimed.status_code == 200, claimed.text
        token = claimed.json()
        assert token["mcp_url"] == base + "/mcp"
        print("Public submission, internal approval and public token claim succeeded", flush=True)

        async with connected(PUBLIC_IP, {"Authorization": "Bearer " + token["token"]}) as mcp:
            async with streamable_http_client(token["mcp_url"], http_client=mcp) as (read, write, _):
                async with ClientSession(read, write) as session:
                    initialized = await session.initialize()
                    policy = await session.call_tool("get_standard_policy", {})
                    assert not policy.isError and "dictionary_revision" in policy.structuredContent
                    print("External MCP initialize and get_standard_policy succeeded", flush=True)

        # Use valid requests from the same clients. Each path has its own bucket.
        await burst(admin, LOGIN, login | {"password": "deliberately-incorrect"}, 10, 401, 10)
        await burst(public, REQUESTS, form, 8, 201, 20)
        await burst(public, STATUS, receipt, 18, 200, 2)
        await burst(public, CLAIM, receipt, 10, 409, 10)
        mcp_headers = {"Authorization": "Bearer " + token["token"], "Origin": base,
                       "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": initialized.protocolVersion}
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "get_standard_policy", "arguments": {}}}
        async with connected(PUBLIC_IP, mcp_headers) as mcp:
            await burst(mcp, "/mcp", call, 64, 200, 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int)
    parser.add_argument("certificate")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Use a high port on the isolated loopback proxy.")
    asyncio.run(verify(args.port, args.certificate))
