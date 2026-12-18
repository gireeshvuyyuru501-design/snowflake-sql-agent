-- Curated customers view: email and full_name are deliberately NOT selected.
select
    customer_id,
    signup_date,
    segment,
    region
from {{ source('raw', 'customers') }}
