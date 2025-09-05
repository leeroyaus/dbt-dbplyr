# dbt-dbplyr model: repeat_customers.R
library(dbplyr)

model <- function(customers = ref("customers")) {
  
  final <- customers |>
    filter(number_of_orders > 1)
  
  return(final)
}
