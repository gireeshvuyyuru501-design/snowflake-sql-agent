"""Snowpark job: build a per-customer feature table from the serving views.

Runs inside Snowflake (the aggregation is pushed down, nothing is pulled locally).
Run as a role that can write to FEATURES (SYSADMIN in the demo), not as the agent role.
NOT YET RUN BY THE AUTHOR OF THIS SCAFFOLD: run it against your trial account and fix what you hit.

    python snowpark/customer_features.py
"""

import os

from snowflake.snowpark import Session
from snowflake.snowpark import functions as F


def get_session() -> Session:
    return Session.builder.configs(
        {
            "account": os.environ["SNOWFLAKE_ACCOUNT"],
            "user": os.environ["DBT_USER"],
            "password": os.environ["DBT_PASSWORD"],
            "role": "SYSADMIN",
            "warehouse": "TEXT2SQL_WH",
            "database": "TEXT2SQL_DEMO",
            "schema": "FEATURES",
        }
    ).create()


def build_features(session: Session):
    orders = session.table("SERVING.V_ORDERS").filter(F.col("STATUS") != "CANCELLED")
    return orders.group_by("CUSTOMER_ID").agg(
        F.count("ORDER_ID").alias("ORDER_COUNT"),
        F.sum("AMOUNT_USD").alias("TOTAL_SPEND_USD"),
        F.avg("AMOUNT_USD").alias("AVG_ORDER_USD"),
        F.max("ORDER_DATE").alias("LAST_ORDER_DATE"),
    )


if __name__ == "__main__":
    session = get_session()
    try:
        features = build_features(session)
        features.write.mode("overwrite").save_as_table("FEATURES.CUSTOMER_FEATURES")
        print("Wrote FEATURES.CUSTOMER_FEATURES with", features.count(), "rows")
    finally:
        session.close()
