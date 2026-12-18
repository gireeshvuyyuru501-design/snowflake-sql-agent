"""LangGraph workflow: generate SQL -> guard -> execute -> answer, with bounded retries."""

from __future__ import annotations

import re
import uuid
from typing import Any, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from . import prompts
from .audit import AuditLog
from .db import Database
from .guard import DEFAULT_MAX_ROWS, GuardError, validate_sql

MAX_ATTEMPTS = 3
ROWS_SHOWN_TO_LLM = 50

_FENCE = re.compile(r"```(?:sql)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


class State(TypedDict, total=False):
    request_id: str
    question: str
    sql: str
    error: str
    attempts: int
    columns: list[str]
    rows: list[tuple[Any, ...]]
    answer: str
    blocked: bool


def extract_sql(text: str) -> str:
    match = _FENCE.search(text)
    return (match.group(1) if match else text).strip()


def build_graph(
    llm,
    db: Database,
    audit: AuditLog,
    schema_text: str,
    allowed_tables: set[str],
    allowed_schema: str | None = None,
    max_rows: int = DEFAULT_MAX_ROWS,
):
    """`llm` is anything with `.invoke(messages)` returning an object with `.content`."""

    def generate_sql(state: State) -> State:
        attempts = state.get("attempts", 0) + 1
        messages = [
            SystemMessage(content=prompts.SQL_SYSTEM.format(schema=schema_text)),
            HumanMessage(content=prompts.SQL_USER.format(question=state["question"])),
        ]
        if state.get("error"):
            messages.append(
                HumanMessage(content=prompts.SQL_RETRY.format(sql=state.get("sql", ""), error=state["error"]))
            )
        sql = extract_sql(llm.invoke(messages).content)
        audit.write("sql_generated", state["request_id"], question=state["question"], sql=sql, attempt=attempts)
        return {"sql": sql, "attempts": attempts, "error": ""}

    def guard(state: State) -> State:
        try:
            result = validate_sql(state["sql"], allowed_tables, allowed_schema, max_rows)
        except GuardError as exc:
            audit.write("sql_blocked", state["request_id"], sql=state["sql"], reason=str(exc))
            return {"error": str(exc)}
        audit.write("sql_allowed", state["request_id"], sql=result.sql, tables=list(result.tables))
        return {"sql": result.sql, "error": ""}

    def execute(state: State) -> State:
        try:
            result = db.execute(state["sql"], state["request_id"])
        except Exception as exc:  # database errors go back to the model once or twice
            audit.write("sql_failed", state["request_id"], sql=state["sql"], error=str(exc)[:300])
            return {"error": f"Database error: {str(exc)[:300]}"}
        audit.write("sql_executed", state["request_id"], sql=state["sql"], row_count=len(result.rows))
        return {"columns": result.columns, "rows": result.rows, "error": ""}

    def answer(state: State) -> State:
        if state.get("error"):
            text = prompts.REFUSAL.format(reason=state["error"])
            audit.write("answer_refused", state["request_id"], reason=state["error"])
            return {"answer": text, "blocked": True}
        rows = state.get("rows", [])
        shown = rows[:ROWS_SHOWN_TO_LLM]
        messages = [
            SystemMessage(content=prompts.ANSWER_SYSTEM),
            HumanMessage(
                content=prompts.ANSWER_USER.format(
                    question=state["question"],
                    columns=", ".join(state.get("columns", [])),
                    row_count=len(rows),
                    capped=str(len(rows) >= max_rows).lower(),
                    rows="\n".join(str(r) for r in shown),
                )
            ),
        ]
        text = llm.invoke(messages).content
        audit.write("answer_returned", state["request_id"], row_count=len(rows))
        return {"answer": text, "blocked": False}

    def after_guard(state: State) -> str:
        if not state.get("error"):
            return "execute"
        return "retry" if state.get("attempts", 0) < MAX_ATTEMPTS else "answer"

    def after_execute(state: State) -> str:
        if state.get("error") and state.get("attempts", 0) < MAX_ATTEMPTS:
            return "retry"
        return "answer"

    graph = StateGraph(State)
    graph.add_node("generate_sql", generate_sql)
    graph.add_node("guard", guard)
    graph.add_node("execute", execute)
    graph.add_node("answer", answer)

    graph.add_edge(START, "generate_sql")
    graph.add_edge("generate_sql", "guard")
    graph.add_conditional_edges(
        "guard", after_guard, {"execute": "execute", "retry": "generate_sql", "answer": "answer"}
    )
    graph.add_conditional_edges("execute", after_execute, {"retry": "generate_sql", "answer": "answer"})
    graph.add_edge("answer", END)
    return graph.compile()


def ask(app, question: str) -> State:
    return app.invoke({"request_id": uuid.uuid4().hex[:12], "question": question, "attempts": 0})
