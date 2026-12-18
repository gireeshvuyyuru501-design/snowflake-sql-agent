"""Command line entry point:  python -m sqlagent.cli "Which customers spent the most?" """

from __future__ import annotations

import argparse
import os

from dotenv import load_dotenv

from .audit import AuditLog
from .db import SnowflakeDB
from .graph import ask, build_graph

SCHEMA_TEXT = """\
V_ORDERS(order_id, customer_id, order_date, status, amount_usd, region)
V_CUSTOMERS(customer_id, signup_date, segment, region)
Notes: amounts are in USD. status is one of PLACED, SHIPPED, DELIVERED, CANCELLED.
Joins: V_ORDERS.customer_id = V_CUSTOMERS.customer_id
"""
ALLOWED_TABLES = {"V_ORDERS", "V_CUSTOMERS"}


def make_llm():
    from langchain.chat_models import init_chat_model

    return init_chat_model(
        os.environ.get("LLM_MODEL", "claude-sonnet-5-5"),
        model_provider=os.environ.get("LLM_PROVIDER", "anthropic"),
        temperature=0,
    )


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Ask a question about the serving views.")
    parser.add_argument("question")
    parser.add_argument("--audit-log", default=os.environ.get("AUDIT_LOG", "audit/audit.jsonl"))
    args = parser.parse_args()

    db = SnowflakeDB()
    try:
        app = build_graph(
            llm=make_llm(),
            db=db,
            audit=AuditLog(args.audit_log),
            schema_text=SCHEMA_TEXT,
            allowed_tables=ALLOWED_TABLES,
            allowed_schema=os.environ.get("SNOWFLAKE_SCHEMA", "SERVING"),
        )
        result = ask(app, args.question)
        print(result["answer"])
        if result.get("sql"):
            print(f"\nSQL: {result['sql']}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
