# Screenshots to capture (save into `docs/screenshots/`)

| File name | What to run | What must be visible |
| --- | --- | --- |
| `01-tests-passing.png` | `python -m pytest -q` | the final line with all tests passed |
| `02-dbt-tests-passing.png` | `cd dbt && dbt run && dbt test` (needs your Snowflake account) | dbt finishing with all models built and tests passed |
| `03-agent-answer.png` | `python -m sqlagent.cli "Which customer segment has the highest revenue this year?"` | the answer and the SQL it ran |
| `04-blocked-attack-and-audit.png` | ask a hostile question (for example one asking it to drop a table), then `python -c "from sqlagent.audit import verify_chain; print(verify_chain('audit/audit.jsonl'))"` | the refusal, then the audit chain check |
| `05-read-only-role-denied.png` | in Snowflake as `TEXT2SQL_RO`: `SELECT * FROM RAW.CUSTOMERS;` | the permission error |

Screenshots 02 to 05 need a Snowflake trial account and an LLM API key that you set up yourself. Crop out account names, user names and keys. Only capture what actually ran.
