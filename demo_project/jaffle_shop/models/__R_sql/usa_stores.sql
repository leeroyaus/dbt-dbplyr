SELECT *
FROM {{ ref('stg_stores') }}
WHERE ("country" = 'USA')