# dbt-dbplyr model: stg_orders.R

library(dbplyr)
library(dplyr)

model <- function(orders_snapshot = ref("orders_snapshot")) {

  orders_snapshot |>
    rename(
      order_id = id,
      customer_id = user_id
    ) |>
    select(order_id, customer_id, order_date, status)

}
