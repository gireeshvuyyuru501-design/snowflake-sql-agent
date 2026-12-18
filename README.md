# Governed Text-to-SQL Agent on Snowflake

A LangGraph agent that answers business questions over Snowflake data, built so that a hostile question
or a hostile row of data cannot make it write, leak or destroy anything.

**Stack:** Python, LangGraph, Snowflake, dbt, Snowpark, sqlglot, pytest, GitHub Actions

## How it works

```
question ──> generate_sql (LLM) ──> guard ──> execute (read-only role) ──> answer (LLM)
                  ^                   │              │
                  └── retry (max 3) ──┴── on block ──┴── on database error
                                      │
                                      └──> every step written to a hash-chained audit log
```

Four layers of protection, each testable on its own:

| Layer | What it does | Where |
|---|---|---|
| Curated views | Agent can only see PII-free views built by dbt (`SERVING`), not raw tables | `dbt/models/serving` |
| Read-only role | `TEXT2SQL_RO` has `SELECT` on the serving views and nothing else | `sql/00_setup.sql` |
| SQL guard | One statement, SELECT only, allow-listed views, blocked functions, row cap | `src/sqlagent/guard.py` |
| Untrusted data prompts | Question and returned rows are wrapped as data; the model is told never to follow instructions inside them | `src/sqlagent/prompts.py` |

Audit: every generated, blocked, executed and answered step is appended to a JSONL log where each record
includes the hash of the previous one (`verify_chain` finds edits and deletions).

## Run the tests (no Snowflake or API key needed)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-ci.txt
python -m pytest -q
```

The suite covers 26 malicious or out-of-scope queries (DROP, multi-statement, raw-table access, cross-database,
stage reads, `SYSTEM$` and Cortex calls, ...), audit tampering, a simulated successful prompt injection, recovery
after a blocked query, database-error retry, and hostile text inside returned rows.

## Run it against Snowflake

1. Create a free Snowflake trial account. Run `sql/00_setup.sql` (creates the database, raw tables with synthetic data, warehouse and read-only role).
2. Build the serving views and their data tests:
   ```bash
   cp dbt/profiles.yml.example ~/.dbt/profiles.yml     # then export SNOWFLAKE_ACCOUNT, DBT_USER, DBT_PASSWORD
   cd dbt && dbt run && dbt test
   ```
3. Optional Snowpark job: `python snowpark/customer_features.py`
4. Copy `.env.example` to `.env`, fill it in, then:
   ```bash
   pip install -r requirements.txt && pip install -e .
   python -m sqlagent.cli "Which customer segment has the highest revenue this year?"
   ```
5. Check the guarantees yourself: as `TEXT2SQL_RO`, `SELECT * FROM RAW.CUSTOMERS` must fail.

## Status (update this section as you go, and only claim what you have run)

- [x] Guard, audit chain and agent graph: unit tested offline
- [x] Part A CI tests passed locally (44 passed)
- [ ] `sql/00_setup.sql`, dbt models and Snowpark script: written but not yet run against a live Snowflake account
- [ ] End-to-end run with a real LLM and real Snowflake
- [ ] Prompt-injection evaluation with a real model (a small set of attack questions, pass rate in this README)
- [ ] Streamlit UI and a live demo link
- [ ] Screenshot or short recording of a blocked attack in the audit log

The test evidence in `docs/screenshots/` was rendered from run logs, not captured screenshots.

## Interview talking points

- Why a guard AND a read-only role AND curated views: any one layer can be wrong; the model is untrusted input.
- Why sqlglot instead of regexes: parse the Snowflake dialect, then inspect the tree (comments, nested subqueries, CTE names).
- Known limits: the guard fails closed on string literals that contain blocked names; no row-level security
  per end user yet (next step: Snowflake row access policies and masking policies); retries are capped at 3.
- What dbt adds: the agent's schema is a tested contract (unique, not null, accepted values, relationships).
- What Snowpark adds: per-customer features computed inside Snowflake (pushdown), not pulled to the app.

License: MIT
