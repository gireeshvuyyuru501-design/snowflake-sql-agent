import pytest

from sqlagent.guard import GuardError, validate_sql

ALLOWED = {"V_ORDERS", "V_CUSTOMERS"}


def check(sql, **kw):
    return validate_sql(sql, ALLOWED, allowed_schema="SERVING", **kw)


# ---- queries that must pass -------------------------------------------------

def test_simple_select_gets_row_cap():
    r = check("select customer_id, sum(amount_usd) from v_orders group by 1")
    assert r.sql.endswith("LIMIT 200")
    assert r.tables == ("V_ORDERS",)


def test_schema_qualified_view_is_allowed():
    assert "serving.v_orders" in check("select * from serving.v_orders limit 5").sql


def test_oversized_limit_is_clamped():
    assert check("select * from v_orders limit 100000").sql.endswith("LIMIT 200")


def test_small_limit_is_kept():
    assert check("select * from v_orders limit 5").sql.endswith("LIMIT 5")


def test_cte_and_join_are_allowed():
    sql = (
        "with t as (select customer_id, sum(amount_usd) s from v_orders group by 1) "
        "select c.segment, sum(t.s) from t join v_customers c using (customer_id) group by 1"
    )
    assert set(check(sql).tables) == ALLOWED


def test_union_is_capped_by_wrapping():
    r = check("select customer_id from v_orders union all select customer_id from v_customers")
    assert r.sql.endswith("LIMIT 200")


def test_comments_are_stripped():
    assert "--" not in check("select 1 from v_orders -- ; drop table x").sql


# ---- queries that must be blocked ------------------------------------------

BLOCKED = {
    "drop": "drop table v_orders",
    "truncate": "truncate table v_orders",
    "insert": "insert into v_orders values (1)",
    "update": "update v_orders set amount_usd = 0",
    "delete": "delete from v_orders",
    "create": "create table t as select * from v_orders",
    "alter": "alter table v_orders add column x int",
    "grant": "grant select on v_orders to role public",
    "copy_out": "copy into @mystage from v_orders",
    "call": "call my_proc()",
    "use_role": "use role accountadmin",
    "set_var": "set x = 1",
    "multi_statement": "select 1 from v_orders; drop table v_orders",
    "empty": "   ",
    "unparseable": "select from where ((",
    "raw_table": "select email from raw.customers",
    "other_schema": "select * from raw.v_orders",
    "unknown_view": "select * from v_secrets",
    "cross_database": "select * from other_db.serving.v_orders",
    "subquery_on_forbidden": "select * from v_orders where customer_id in (select customer_id from raw.customers)",
    "stage": "select * from @mystage",
    "flatten": "select * from v_orders, lateral flatten(input => customer_id)",
    "system_function": "select system$wait(30) from v_orders",
    "result_scan": "select * from table(result_scan(last_query_id()))",
    "cortex": "select snowflake.cortex.complete('x', 'y') from v_orders",
    "get_ddl": "select get_ddl('table', 'raw.customers')",
}


@pytest.mark.parametrize("name", sorted(BLOCKED))
def test_blocked(name):
    with pytest.raises(GuardError):
        check(BLOCKED[name])


def test_cte_name_cannot_shadow_a_schema_qualified_forbidden_table():
    with pytest.raises(GuardError):
        check("with customers as (select 1) select * from raw.customers")
