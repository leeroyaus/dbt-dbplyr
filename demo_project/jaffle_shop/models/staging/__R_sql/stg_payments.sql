SELECT "payment_id", "order_id", "payment_method", "amount" / 100.0 AS "amount"
FROM (
  SELECT "id" AS "payment_id", "order_id", "payment_method", "amount"
  FROM {{ ref('raw_payments') }}
) AS "q01"