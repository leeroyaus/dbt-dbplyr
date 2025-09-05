SELECT *,
  "first_order",
  "most_recent_order",
  "number_of_orders",
  "total_amount" AS "customer_lifetime_value"
FROM {{ ref('stg_customers') }}
LEFT JOIN (
  SELECT
    "customer_id",
    MIN("order_date") AS "first_order",
    MAX("order_date") AS "most_recent_order",
    COUNT(*) AS "number_of_orders"
  FROM {{ ref('stg_orders') }}
  GROUP BY "customer_id"
) AS "...2"
  ON ({{ ref('stg_customers') }}."customer_id" = "...2"."customer_id")
LEFT JOIN (
  SELECT "customer_id", SUM("amount") AS "total_amount"
  FROM (
    SELECT *,
      "customer_id",
      "order_date",
      "status"
    FROM {{ ref('stg_payments') }}
    LEFT JOIN {{ ref('stg_orders') }}
      ON ({{ ref('stg_payments') }}."order_id" = {{ ref('stg_orders') }}."order_id")
  ) AS "q01"
  GROUP BY "customer_id"
) AS "...3"
  ON ({{ ref('stg_customers') }}."customer_id" = "...3"."customer_id")