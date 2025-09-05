import pytest
import rpy2.robjects as robjects
from pathlib import Path

from dbt_dbplyr._compile import RExprInfo
import ibis.expr.datatypes as dt

from dbt_dbplyr._dialects import (
    DBTAdapterTypeToIbisDialect,
    IbisDialect,
    r_expr_to_sql,
    parse_db_dtype_to_ibis_dtype,
    ibis_dtype_to_r,
)

SUPPORTED_IBIS_DIALECTS = list(DBTAdapterTypeToIbisDialect.values())


@pytest.mark.parametrize(
    ("db_dtype", "ibis_dialect", "expected_r_type"),
    # Check that we have a type mapper for all Ibis dialects that should be supported
    [("varchar", ibis_dialect, "character") for ibis_dialect in SUPPORTED_IBIS_DIALECTS]
    +
    # Some special cases to check
    [
        ("bigint", "duckdb", "bigint"),
        ("BIGINT", "duckdb", "bigint"),
        ("numeric", "duckdb", "numeric"),
        ("numeric", "snowflake", "bigint"),
        ("numeric(30, 10)", "snowflake", "numeric"),
    ],
)
def test_parse_db_dtype_to_r_type(db_dtype: str, ibis_dialect: IbisDialect, expected_r_type: str):
    # First, parse to Ibis dtype
    ibis_dtype = parse_db_dtype_to_ibis_dtype(db_dtype, ibis_dialect=ibis_dialect)
    
    # Then convert to R type
    r_type = ibis_dtype_to_r(ibis_dtype)
    
    # Check that the R type matches expected
    assert r_type == expected_r_type


def test_r_expr_to_sql():
    schema = robjects.ListVector({ "price": "numeric" })
    r_schema_func = robjects.globalenv["schema_to_tbl_lazy"]
    r_expr = RExprInfo(
        r_path=Path("tests/mock_model_folder_2/model_3.R"),
        depends_on=(),
        func=r_schema_func
    )
    tbl_lazy = r_expr(schema, "test_table", "duckdb")

    sql = r_expr_to_sql(tbl_lazy)
    assert isinstance(sql, str)

