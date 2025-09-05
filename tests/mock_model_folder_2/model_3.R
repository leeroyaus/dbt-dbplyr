model <- function(orders = ref("stg_orders")) {
  orders |> dplyr::filter(price > 100)
}