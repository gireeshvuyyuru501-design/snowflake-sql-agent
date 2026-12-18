-- Curated orders view: no PII, cancelled orders kept but labelled by status.
select
    order_id,
    customer_id,
    order_date,
    status,
    amount_usd,
    region
from {{ source('raw', 'orders') }}
