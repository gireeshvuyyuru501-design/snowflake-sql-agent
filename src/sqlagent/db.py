"""Database access. The Snowflake client is imported lazily so tests run without it."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]


class Database(Protocol):
    def execute(self, sql: str, request_id: str) -> QueryResult: ...


class SnowflakeDB:
    """Runs guarded queries as a read-only role with a statement timeout."""

    def __init__(self, timeout_seconds: int = 30):
        self.timeout_seconds = timeout_seconds
        self._conn = None

    def _connect(self):
        import snowflake.connector  # local import: optional heavy dependency

        return snowflake.connector.connect(
            account=os.environ["SNOWFLAKE_ACCOUNT"],
            user=os.environ["SNOWFLAKE_USER"],
            password=os.environ["SNOWFLAKE_PASSWORD"],
            role=os.environ.get("SNOWFLAKE_ROLE", "TEXT2SQL_RO"),
            warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE", "TEXT2SQL_WH"),
            database=os.environ.get("SNOWFLAKE_DATABASE", "TEXT2SQL_DEMO"),
            schema=os.environ.get("SNOWFLAKE_SCHEMA", "SERVING"),
            session_parameters={
                "STATEMENT_TIMEOUT_IN_SECONDS": self.timeout_seconds,
                "QUERY_TAG": "text2sql-agent",
            },
        )

    def execute(self, sql: str, request_id: str) -> QueryResult:
        if self._conn is None:
            self._conn = self._connect()
        cur = self._conn.cursor()
        try:
            cur.execute(sql)
            columns = [c[0] for c in cur.description]
            return QueryResult(columns=columns, rows=[tuple(r) for r in cur.fetchall()])
        finally:
            cur.close()

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None
