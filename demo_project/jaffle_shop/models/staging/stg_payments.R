# dbt-dbplyr model: payments_clean.R

library(dbplyr)
library(dplyr)

model <- function(raw_payments = ref("raw_payments")) {

  stopifnot("tbl_lazy" %in% class(raw_payments))

  raw_payments |>
    rename(payment_id = id) |>
    mutate(
      amount = amount / 100
    ) |>
    select(payment_id, order_id, payment_method, amount)

}
