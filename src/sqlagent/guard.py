"""SQL guard: the last line of defence between an LLM-written query and Snowflake.

The model's output is treated as untrusted input. A query only reaches the
database if it:
  1. parses as exactly ONE statement in the Snowflake dialect,
  2. is a read-only query (SELECT, optionally with CTEs or set operations),
  3. contains no write, DDL, grant, copy, session or command nodes anywhere,
  4. touches only allow-listed serving views (plus its own CTE names),
  5. calls no blocked functions (SYSTEM$..., RESULT_SCAN, GET_DDL, ...),
  6. has a row cap (LIMIT is added or clamped).

This is defence in depth. The Snowflake role used by the agent must ALSO be
read-only and limited to the serving schema (see sql/00_setup.sql).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

DIALECT = "snowflake"
DEFAULT_MAX_ROWS = 200

# Node types that must never appear anywhere in the parsed tree. Names that
# do not exist in the installed sqlglot version are skipped.
_FORBIDDEN_NODE_NAMES = (
    "Insert", "Update", "Delete", "Merge", "Drop", "Create", "Alter",
    "AlterTable", "TruncateTable", "Command", "Copy", "Grant", "Revoke",
    "Use", "Set", "Transaction", "Commit", "Rollback", "Into", "Pragma",
    "Describe", "Show", "Analyze", "Kill", "LoadData", "Export",
)
FORBIDDEN_NODES: tuple[type[exp.Expression], ...] = tuple(
    getattr(exp, name) for name in _FORBIDDEN_NODE_NAMES if hasattr(exp, name)
)

# Function names (upper case) or prefixes that can reach outside the data.
BLOCKED_FUNCTION_PREFIXES = (
    "SYSTEM$",
    "GET_PRESIGNED",
    "GET_STAGE",
    "BUILD_SCOPED",
    "BUILD_STAGE",
    "RESULT_SCAN",
    "GET_DDL",
    "EXTERNAL_FUNCTION",
    "PARSE_DOCUMENT",
    "SNOWFLAKE.CORTEX",
)

_SET_OPERATION = tuple(
    getattr(exp, n) for n in ("SetOperation", "Union", "Except", "Intersect") if hasattr(exp, n)
)


class GuardError(ValueError):
    """Raised when a query is rejected. The message is safe to show to the user."""


@dataclass(frozen=True)
class GuardResult:
    sql: str
    tables: tuple[str, ...] = field(default_factory=tuple)


def validate_sql(
    sql: str,
    allowed_tables: set[str] | frozenset[str],
    allowed_schema: str | None = None,
    max_rows: int = DEFAULT_MAX_ROWS,
) -> GuardResult:
    """Validate and normalise a model-written query, or raise GuardError."""
    if not sql or not sql.strip():
        raise GuardError("Empty query.")

    allowed = {t.upper() for t in allowed_tables}
    schema = allowed_schema.upper() if allowed_schema else None

    try:
        statements = [s for s in sqlglot.parse(sql, read=DIALECT) if s is not None]
    except ParseError as exc:
        raise GuardError(f"Query could not be parsed: {str(exc)[:200]}") from exc

    if len(statements) != 1:
        raise GuardError("Exactly one statement is allowed.")
    tree = statements[0]

    if not isinstance(tree, (exp.Select, *_SET_OPERATION)):
        raise GuardError("Only read-only SELECT queries are allowed.")

    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise GuardError(f"Statement type not allowed: {type(node).__name__}.")

    cte_names = {
        cte.alias_or_name.upper() for cte in tree.find_all(exp.CTE) if cte.alias_or_name
    }

    tables: list[str] = []
    for table in tree.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            # Table functions (FLATTEN, GENERATOR, TABLE(...)), stage refs (@stage), etc.
            raise GuardError("Table functions and stage references are not allowed.")
        name = table.name.upper()
        if name in cte_names and not table.db:
            continue
        if table.catalog:
            raise GuardError("Cross-database references are not allowed.")
        if schema and table.db and table.db.upper() != schema:
            raise GuardError(f"Schema {table.db} is not allowed.")
        if name not in allowed:
            raise GuardError(f"Table or view {table.name} is not allowed.")
        tables.append(name)

    if any(True for _ in tree.find_all(exp.Lateral)):
        raise GuardError("LATERAL and table functions are not allowed.")

    tree = _apply_row_cap(tree, max_rows)
    normalised = tree.sql(dialect=DIALECT, comments=False)

    # Text-level check on the normalised query. It fails closed (a string
    # literal that contains one of these names is rejected too) and also
    # catches dotted names such as SNOWFLAKE.CORTEX.COMPLETE(...).
    blocked = _blocked_name_in(normalised)
    if blocked:
        raise GuardError(f"Function {blocked} is not allowed.")

    return GuardResult(sql=normalised, tables=tuple(tables))


def _blocked_name_in(sql_text: str) -> str | None:
    upper = sql_text.upper()
    for name in BLOCKED_FUNCTION_PREFIXES:
        if name in upper:
            return name
    return None


def _apply_row_cap(tree: exp.Expression, max_rows: int) -> exp.Expression:
    """Add a LIMIT, or lower an existing one that is above the cap."""
    if isinstance(tree, exp.Select):
        limit = tree.args.get("limit")
        if limit is None:
            return tree.limit(max_rows)
        value = limit.expression
        if isinstance(value, exp.Literal) and value.is_int and int(value.this) <= max_rows:
            return tree
        return tree.limit(max_rows)
    # Set operations: wrap so the cap applies to the combined result.
    return sqlglot.select("*").from_(tree.subquery("q")).limit(max_rows)
