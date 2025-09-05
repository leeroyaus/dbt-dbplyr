SELECT *
FROM {{ ref('customers') }}
WHERE ("number_of_orders" > 1.0)