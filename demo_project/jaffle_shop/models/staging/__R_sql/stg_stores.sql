SELECT CAST("store_id" AS INTEGER) AS "store_id", "store_name", "country"
FROM {{ source('sources_db', 'stores') }}