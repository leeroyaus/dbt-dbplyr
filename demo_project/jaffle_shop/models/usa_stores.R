# dbt-dbplyr model: usa_stores.R

library(dbplyr)
library(dplyr)

model <- function(stores = ref("stg_stores")) {
  
  stores |>
    filter(country == "USA")
  
}