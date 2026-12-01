"""Resolve demo terms, compile an ORM table, and validate its actual columns."""
import json
import os

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import CHAR, VARCHAR, BigInteger, Boolean, Column, Date, Integer, MetaData, Numeric, SmallInteger, Table, Text
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import CreateTable

from dictionary.rules import pg_type


def create_model(terms, quoted=False):
    columns = []
    types = {"varchar": VARCHAR, "char": CHAR, "text": Text, "numeric": Numeric, "integer": Integer,
             "smallint": SmallInteger, "bigint": BigInteger, "boolean": Boolean, "date": Date}
    for term in terms:
        kind, *arguments = pg_type(term["physical_type"], term.get("length"), term.get("precision"), term.get("scale"))
        physical = postgresql.TIMESTAMP(timezone=kind == "timestamptz", precision=arguments[0]) if kind in {"timestamp", "timestamptz"} else types[kind](*arguments)
        columns.append(Column(term["physical_name"], physical, quote=quoted, info={
            "term_id": term["term_id"], "logical_name": term["logical_name"], "domain_id": term["domain_id"],
        }))
    return Table("customer_order_example", MetaData(), *columns)


def extract_columns(model):
    return [{"table": model.name, "term_id": col.info["term_id"], "logical_name": col.info["logical_name"],
             "physical_name": str(col.name), "quoted": bool(col.name.quote),
             "physical_type": col.type.compile(dialect=postgresql.dialect())} for col in model.columns]


async def main():
    url = os.getenv("STANDARDS_MCP_URL", "http://localhost:8000/mcp")
    token = os.environ["STANDARDS_MCP_TOKEN"]
    async with httpx.AsyncClient(headers={"Authorization": "Bearer " + token}) as http:
        async with streamable_http_client(url, http_client=http) as (read, write, _):
            async with ClientSession(read, write) as session:
                initialized = await session.initialize()
                tools = await session.list_tools()
                print("protocol", initialized.protocolVersion, "tools", ", ".join(tool.name for tool in tools.tools))

                async def call(name, args=None):
                    result = await session.call_tool(name, args)
                    if result.isError:
                        raise RuntimeError(result.content[0].text)
                    return result.structuredContent

                policy = await call("get_standard_policy")
                revision = policy["dictionary_revision"]
                resolved = await call("resolve_terms", {"logical_names": ["고객번호", "고객명", "주문금액"],
                                                       "expected_revision": revision})
                unresolved = [row["input"] for row in resolved["result"] if not row["ready_for_generation"]]
                terms = [row["term"] for row in resolved["result"] if row["ready_for_generation"]]
                if not terms:
                    print(json.dumps({"dictionary_revision": revision, "status": "INCOMPLETE", "unresolved": unresolved}, ensure_ascii=False))
                    return
                model = create_model(terms, policy["result"]["quote_uppercase"])
                print(CreateTable(model).compile(dialect=postgresql.dialect()))
                validation = await call("validate_schema", {"columns": extract_columns(model), "expected_revision": revision})
                print(json.dumps({"validation": validation, "unresolved": unresolved,
                                  "workflow_status": "INCOMPLETE" if unresolved else validation["result"]["status"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    anyio.run(main)
