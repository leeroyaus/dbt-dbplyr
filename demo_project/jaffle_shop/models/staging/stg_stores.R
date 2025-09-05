# dbt-dbplyr model: stores_cast.R

library(dbplyr)
library(dplyr)

model <- function(stores = source("sources_db", "stores")) {

  stores |>
    mutate(store_id = as.integer(store_id))

}
