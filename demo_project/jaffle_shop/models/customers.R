# dbt-dbplyr model: customer_summary.R

library(dbplyr)
library(dplyr)

model <- function(
  customers = ref("stg_customers"),
  orders = ref("stg_orders"),
  payments = ref("stg_payments")) {
  
  # Aggregate orders per customer
  customer_orders <- orders |>
    group_by(customer_id) |>
    summarise(
      first_order = min(order_date, na.rm = TRUE),
      most_recent_order = max(order_date, na.rm = TRUE),
      number_of_orders = n(),
      .groups = "drop"
    )
  
  # Aggregate payments per customer
  customer_payments <- payments |>
    left_join(orders, by = "order_id") |>
    group_by(customer_id) |>
    summarise(
      total_amount = sum(amount, na.rm = TRUE),
      .groups = "drop"
    )
  
  # Join everything together
  customers |>
    left_join(customer_orders, by = "customer_id") |>
    left_join(customer_payments, by = "customer_id") |>
    rename(customer_lifetime_value = total_amount) |>
    select(
      customer_id,
      first_name,
      last_name,
      first_order,
      most_recent_order,
      number_of_orders,
      customer_lifetime_value
    )
  
}
