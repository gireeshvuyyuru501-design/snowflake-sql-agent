-- Snowflake setup for the Text-to-SQL agent demo.
-- Run as a role that can create databases (for a trial account: ACCOUNTADMIN or SYSADMIN).
-- NOT YET RUN BY THE AUTHOR OF THIS SCAFFOLD: run it, fix any syntax you hit, and keep the fixed version.

USE ROLE SYSADMIN;

CREATE DATABASE IF NOT EXISTS TEXT2SQL_DEMO;
CREATE SCHEMA IF NOT EXISTS TEXT2SQL_DEMO.RAW;       -- sensitive source tables (never exposed to the agent)
CREATE SCHEMA IF NOT EXISTS TEXT2SQL_DEMO.SERVING;   -- curated, PII-free views built by dbt (the only thing the agent can read)
CREATE SCHEMA IF NOT EXISTS TEXT2SQL_DEMO.FEATURES;  -- Snowpark output

CREATE WAREHOUSE IF NOT EXISTS TEXT2SQL_WH
  WAREHOUSE_SIZE = 'XSMALL'
  AUTO_SUSPEND = 60
  AUTO_RESUME = TRUE
  INITIALLY_SUSPENDED = TRUE;

-- ---------------------------------------------------------------------------
-- Raw tables with PII (email, full_name)
-- ---------------------------------------------------------------------------
CREATE OR REPLACE TABLE TEXT2SQL_DEMO.RAW.CUSTOMERS (
  customer_id  NUMBER,
  email        STRING,
  full_name    STRING,
  signup_date  DATE,
  segment      STRING,
  region       STRING
);

CREATE OR REPLACE TABLE TEXT2SQL_DEMO.RAW.ORDERS (
  order_id     NUMBER,
  customer_id  NUMBER,
  order_date   DATE,
  status       STRING,
  amount_usd   NUMBER(12, 2),
  region       STRING
);

-- Synthetic data: 500 customers, 5,000 orders
INSERT INTO TEXT2SQL_DEMO.RAW.CUSTOMERS
SELECT
  SEQ4() + 1,
  'user' || (SEQ4() + 1) || '@example.com',
  'Customer ' || (SEQ4() + 1),
  DATEADD(day, -UNIFORM(30, 900, RANDOM()), CURRENT_DATE()),
  GET(ARRAY_CONSTRUCT('SMB', 'MID_MARKET', 'ENTERPRISE'), UNIFORM(0, 2, RANDOM()))::STRING,
  GET(ARRAY_CONSTRUCT('NA', 'EMEA', 'APAC'), UNIFORM(0, 2, RANDOM()))::STRING
FROM TABLE(GENERATOR(ROWCOUNT => 500));

INSERT INTO TEXT2SQL_DEMO.RAW.ORDERS
SELECT
  SEQ4() + 1,
  UNIFORM(1, 500, RANDOM()),
  DATEADD(day, -UNIFORM(0, 365, RANDOM()), CURRENT_DATE()),
  GET(ARRAY_CONSTRUCT('PLACED', 'SHIPPED', 'DELIVERED', 'CANCELLED'), UNIFORM(0, 3, RANDOM()))::STRING,
  ROUND(UNIFORM(10, 2000, RANDOM())::FLOAT, 2),
  GET(ARRAY_CONSTRUCT('NA', 'EMEA', 'APAC'), UNIFORM(0, 2, RANDOM()))::STRING
FROM TABLE(GENERATOR(ROWCOUNT => 5000));

-- ---------------------------------------------------------------------------
-- Read-only role for the agent. It can see SERVING and nothing else.
-- The views themselves are created by dbt (see dbt/models/serving).
-- ---------------------------------------------------------------------------
USE ROLE SECURITYADMIN;
CREATE ROLE IF NOT EXISTS TEXT2SQL_RO;
GRANT ROLE TEXT2SQL_RO TO ROLE SYSADMIN;   -- lets you test as the role; also grant it to your service user

USE ROLE SYSADMIN;
GRANT USAGE ON WAREHOUSE TEXT2SQL_WH TO ROLE TEXT2SQL_RO;
GRANT USAGE ON DATABASE TEXT2SQL_DEMO TO ROLE TEXT2SQL_RO;
GRANT USAGE ON SCHEMA TEXT2SQL_DEMO.SERVING TO ROLE TEXT2SQL_RO;
GRANT SELECT ON ALL VIEWS IN SCHEMA TEXT2SQL_DEMO.SERVING TO ROLE TEXT2SQL_RO;
GRANT SELECT ON FUTURE VIEWS IN SCHEMA TEXT2SQL_DEMO.SERVING TO ROLE TEXT2SQL_RO;
-- Deliberately NO grants on RAW or FEATURES, and no INSERT/UPDATE/DELETE/CREATE anywhere.

-- Create a service user (set the password in the UI or with a key pair, never in this file):
--   CREATE USER TEXT2SQL_SVC DEFAULT_ROLE = TEXT2SQL_RO DEFAULT_WAREHOUSE = TEXT2SQL_WH;
--   GRANT ROLE TEXT2SQL_RO TO USER TEXT2SQL_SVC;

-- Optional cost guard (needs ACCOUNTADMIN):
--   CREATE RESOURCE MONITOR text2sql_monitor WITH CREDIT_QUOTA = 5
--     TRIGGERS ON 100 PERCENT DO SUSPEND;
--   ALTER WAREHOUSE TEXT2SQL_WH SET RESOURCE_MONITOR = text2sql_monitor;

-- Verify after dbt has run, as the agent role:
--   USE ROLE TEXT2SQL_RO;
--   SELECT COUNT(*) FROM TEXT2SQL_DEMO.SERVING.V_ORDERS;      -- works
--   SELECT * FROM TEXT2SQL_DEMO.RAW.CUSTOMERS;                 -- must fail: does not exist or not authorized
