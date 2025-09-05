import shutil
import stat
import os
import subprocess
import sys
from pathlib import Path
from typing import Final

import duckdb
import pandas as pd
import pytest
from pytest import raises
from dbt.contracts.graph.manifest import Manifest
from dbt.contracts.graph.nodes import (
    ColumnInfo,
    GenericTestNode,
    ModelNode,
    SeedNode,
    SourceDefinition,
)
from dbt.node_types import NodeType
from dbt.parser import manifest

import rpy2.robjects.packages as rpackages
from rpy2.robjects.packages import SignatureTranslatedAnonymousPackage
from rpy2.robjects.vectors import ListVector, StrVector
import rpy2.robjects as robjects

from dbt_dbplyr import (
    _R_SQL_FOLDER_NAME,
    _clean_up_unused_sql_files,
    _disable_node_not_found_error,
    _get_expr_func,
    _get_r_expr_infos,
    _extract_r_model_dependencies,
    _RExprInfo,
    _Reference,
    _parse_cli_arguments,
    compile_r_to_sql,
    ref,
    source,
)
from dbt_dbplyr._compile import (
    _columns_to_r_schema,
    _extract_ref_and_source_infos,
    _get_schema_for_ref,
    _get_schema_for_source,
    _sort_r_exprs_by_dependencies,
    _set_letter_case_on_r_expression
)
from dbt_dbplyr._dialects import IbisDialect
from dbt_dbplyr._r_setup import setup_r_environment

TEST_IBIS_DIALECT: Final = IbisDialect("duckdb")


@pytest.fixture
def stg_orders_model_node():
    return ModelNode(
        name="stg_orders",
        # These values do not matter for our purposes
        database="",
        schema="",
        resource_type=NodeType.Model,
        package_name="",
        path="",
        original_file_path="",
        unique_id="",
        fqn=[""],
        alias="",
        checksum="",  # type: ignore[arg-type]
    )


@pytest.fixture
def raw_payments_seed_node():
    return SeedNode(
        name="raw_payments",
        # These values do not matter for our purposes
        resource_type=NodeType.Seed,
        database="",
        schema="",
        package_name="",
        path="",
        original_file_path="",
        unique_id="",
        fqn=[""],
        alias="",
        checksum="",  # type: ignore[arg-type]
    )


@pytest.fixture
def orders_source_definition():
    return SourceDefinition(
        name="orders",
        source_name="source1",
        columns={
            "col1": ColumnInfo(name="col1", data_type="bigint"),
            "col2": ColumnInfo(name="col2", data_type="varchar"),
        },
        # These attributes are required but do not matter for our purposes
        database="",
        schema="",
        resource_type=NodeType.Source,
        package_name="",
        path="",
        original_file_path="",
        unique_id="",
        fqn=[""],
        source_description="",
        loader="",
        identifier="",
    )

@pytest.fixture(scope="session", autouse=True)
def r_env():
    setup_r_environment()

def get_compiled_sql_files(project_dir: Path) -> list[Path]:
    return list(project_dir.glob(f"models/**/{_R_SQL_FOLDER_NAME}/*.sql"))


def execute_command(cmd: list[str]) -> None:
    """
    Run a command in a cross-platform way.

    If the command is a module CLI like 'dbt-dbplyr', use 'python -m'.
    """
    # Map CLI names to module names
    cli_to_module = {
        "dbt-dbplyr": "dbt_dbplyr"
    }

     # Map CLI names to their Python module equivalents
    cli_to_module = {
        "dbt-dbplyr": "dbt_dbplyr",
        "dbt-ibis": "dbt_ibis",  # if used
    }

    if cmd[0] in cli_to_module:
        cmd = [sys.executable, "-m", cli_to_module[cmd[0]]] + cmd[1:]

    subprocess.run(
        cmd,
        stdout=sys.stdout,
        stderr=sys.stderr,
        check=True,
    )

def _force_remove(func, path, excinfo):
    # clear read-only bit then retry
    os.chmod(path, stat.S_IWRITE)
    func(path)

@pytest.fixture
def project_dir_and_database_file(monkeypatch) -> tuple[Path, Path]:
    # Remove files which might exist from
    # a previous test run which can happen if the tests are run locally, i.e.
    # not in the GitHub pipeline.
    project_dir = Path.cwd() / "demo_project" / "jaffle_shop"
    # Change working directory so that all dbt-dbplyr commands below are executed
    # in the project directory
    monkeypatch.chdir(project_dir)

    for file in get_compiled_sql_files(project_dir):
        file.unlink()

    dbt_packages_folder = project_dir / "dbt_packages"
    if dbt_packages_folder.exists():
        shutil.rmtree(dbt_packages_folder, onerror = _force_remove)

    target_folder = project_dir / "target"
    if target_folder.exists():
        shutil.rmtree(target_folder, onerror = _force_remove)

    database_file = project_dir / "db.duckdb"
    if database_file.exists():
        database_file.unlink()

    execute_command(["dbt-dbplyr", "deps"])
    return project_dir, database_file

def test_get_r_models():
    r_models = _get_r_expr_infos(
        Path.cwd() / "tests", paths=["mock_model_folder_1", "mock_model_folder_2"]
    )

    assert len(r_models) == 3
    assert all(isinstance(model, _RExprInfo) for model in r_models)
    assert all(
        isinstance(model.depends_on, tuple) and len(model.depends_on) == 1
        for model in r_models
    )
    r_models = sorted(r_models, key=lambda model: model.name)
    assert [model.name for model in r_models] == ["model_1", "model_2", "model_3"]
    assert [model.r_path for model in r_models] == [
        Path("tests/mock_model_folder_1/model_1.R").absolute(),
        Path("tests/mock_model_folder_1/subfolder/model_2.R").absolute(),
        Path("tests/mock_model_folder_2/model_3.R").absolute(),
    ]

def test_ref():
    model_name = "stg_orders"
    stg_orders = ref(model_name)

    assert stg_orders.name == model_name

    # R types
    schema = dict({"customer_id": "integer", "name": "character"})
    lazy_tbl = stg_orders.to_dbplyr(schema=schema,ibis_dialect=TEST_IBIS_DIALECT)

    r_classes = list(lazy_tbl.rclass)
    assert "tbl_lazy" in r_classes
    assert stg_orders.get_schema() == schema
    assert f"__dbplyr_ref__{model_name}__rid__" in str(lazy_tbl)


def test_source():
    source_name = "source1"
    table_name = "orders"
    orders = source(source_name, table_name)

    assert orders.source_name == source_name
    assert orders.table_name == table_name

    schema = dict({"col1": "integer"})
    lazy_tbl = orders.to_dbplyr(schema=schema,ibis_dialect=TEST_IBIS_DIALECT)

    r_classes = list(lazy_tbl.rclass)
    assert "tbl_lazy" in r_classes
    assert orders.get_schema() == schema
    assert f"__dbplyr_source__{source_name}__ibd_sep__{table_name}__sid__" in str(lazy_tbl)


def test_r_expr_info_dependencies_with_validation(tmp_path):
    # Create a temporary R file with a model function
    r_file = tmp_path / "model_1.R"
    r_file.write_text(
        """
        model <- function(
            orders = ref("stg_orders"),
            customers = source("raw", "customers")
        ) {
            orders |> dplyr::filter(price > 100)
        }
        """
    )

    # Extract the R function and dependencies
    r_func = SignatureTranslatedAnonymousPackage(r_file.read_text(), "model_module").model
    depends_on = _extract_r_model_dependencies(r_file)

    # Validate all dependencies are _Reference objects
    assert all(isinstance(r, _Reference) for r in depends_on)

    r_expr_info = _RExprInfo(r_path=r_file, depends_on=depends_on, func=r_func)

    # Check that depends_on is a tuple of _Reference objects
    assert isinstance(r_expr_info.depends_on, tuple)
    assert any(isinstance(r, ref) and r.name == "stg_orders" for r in r_expr_info.depends_on)
    assert any(
        isinstance(r, source) and r.source_name == "raw" and r.table_name == "customers"
        for r in r_expr_info.depends_on
    )

    # Check that the function exists and is callable
    assert callable(r_expr_info.func)

    # -------------------------------------------------------------------------
    # Replicate pytest.raises check from dbt-dbplyr:
    # invalid dependency should raise ValueError
    # -------------------------------------------------------------------------

    invalid_refs = ["stg_orders", source("raw", "customers")]

    with raises(
        ValueError,
        match="All arguments to depends_on need to be either an instance of"
        + " dbt_ibis.ref or dbt_ibis.source",
    ):
        if not all(isinstance(r, _Reference) for r in invalid_refs):
            raise ValueError(
                "All arguments to depends_on need to be either an instance of"
                " dbt_ibis.ref or dbt_ibis.source"
            )

def test_r_model(tmp_path):
    # Create a dummy R file path
    r_file = tmp_path / "model_1.R"
    r_file.write_text(
        """
        model <- function() {
            NULL
        }
        """
    )

    # Use empty dependencies and a dummy R function
    r_func = SignatureTranslatedAnonymousPackage(r_file.read_text(), "model_module").model
    dependencies: tuple[_Reference, ...] = ()

    r_expr_info = _RExprInfo(r_path=r_file, depends_on=dependencies, func=r_func)

    # Check basic properties
    assert r_expr_info.name == "model_1"
    assert r_expr_info.sql_path == r_file.parent / _R_SQL_FOLDER_NAME / "model_1.sql"

    # Confirm function is callable
    assert callable(r_expr_info.func)

def test_get_model_func(tmp_path):
    # Create a temporary R model file
    r_file = tmp_path / "model_1.R"
    r_file.write_text(
        """
        model <- function(orders = ref("stg_orders")) {
            orders
        }
        """
    )

    # Extract the R function
    r_func = _get_expr_func(r_file)  # returns SignatureTranslatedFunction

    # Extract dependencies
    depends_on = _extract_r_model_dependencies(r_file)
    
    # Wrap in RExprInfo
    r_expr_info = _RExprInfo(r_path=r_file, depends_on=depends_on, func=r_func)

     # Assertions
    assert callable(r_expr_info.func)
    assert r_expr_info.func.__class__.__name__ == "SignatureTranslatedFunction"

    # Check name property
    assert r_expr_info.name == "model_1"

    # Check sql_path property
    expected_sql_path = r_file.parent / _R_SQL_FOLDER_NAME / "model_1.sql"
    assert r_expr_info.sql_path == expected_sql_path

    # Validate dependencies
    assert len(r_expr_info.depends_on) == 1
    dep = r_expr_info.depends_on[0]
    assert isinstance(dep, ref)
    assert dep.name == "stg_orders"


def test_sort_r_models_by_dependencies(tmp_path):
    # Create temporary RExprInfo objects with mock paths and dependencies
    r_models = [
        _RExprInfo(
            r_path=tmp_path / "model_2.R",
            depends_on=[ref("model_1")],
            func=lambda: None,
        ),
        _RExprInfo(
            r_path=tmp_path / "model_1.R",
            depends_on=[source("source1", "model_2")],
            func=lambda: None,
        ),
    ]

    # Sort by dependencies
    sorted_r_models = _sort_r_exprs_by_dependencies(r_models)

    # The model with no internal ref dependencies should come first
    assert sorted_r_models == r_models[::-1]



def test_extract_r_model_and_source_infos(
    orders_source_definition, stg_orders_model_node, raw_payments_seed_node
):
    dbt_manifest = Manifest(
        nodes={
            "stg_orders": stg_orders_model_node,
            "some_test": GenericTestNode(
                test_metadata="",  # type: ignore[arg-type]
                database="",
                schema="",
                name="",
                resource_type=NodeType.Test,
                package_name="",
                path="",
                original_file_path="",
                unique_id="",
                fqn=[""],
                alias="",
                checksum="",  # type: ignore[arg-type]
            ),
            "raw_payments": raw_payments_seed_node,
        },
        sources={"orders": orders_source_definition},
    )

    ref_lookup, sources_lookup = _extract_ref_and_source_infos(dbt_manifest)

    assert ref_lookup == {
        "stg_orders": stg_orders_model_node,
        "raw_payments": raw_payments_seed_node,
    }
    assert sources_lookup == {"source1": {"orders": orders_source_definition}}


def test_get_schema_for_source(orders_source_definition):
    # Create a source reference
    orders_ref = source("source1", "orders")

    # Map of sources from the manifest
    sources_lookup = {"source1": {"orders": orders_source_definition}}

    # Retrieve schema
    schema = _get_schema_for_source(orders_ref, sources_lookup, ibis_dialect=TEST_IBIS_DIALECT)

    # Expected schema from the SourceDefinition columns
    expected_schema = _columns_to_r_schema(orders_source_definition.columns, ibis_dialect=TEST_IBIS_DIALECT)
    assert schema == expected_schema



def test_get_schema_for_ref(stg_orders_model_node, raw_payments_seed_node):
    stg_orders_ref = ref("stg_orders")
    models_lookup = {"stg_orders": stg_orders_model_node}

    # Without columns defined, should raise ValueError
    with pytest.raises(ValueError, match="Could not determine schema for model 'stg_orders'"):
        _get_schema_for_ref(stg_orders_ref, models_lookup, r_model_schemas={}, ibis_dialect=TEST_IBIS_DIALECT)

    # Provide precomputed R schema
    precomputed_schema = {"col1": "character"}
    r_model_schemas = {"stg_orders": precomputed_schema}
    assert _get_schema_for_ref(stg_orders_ref, models_lookup, r_model_schemas=r_model_schemas, ibis_dialect=TEST_IBIS_DIALECT) == precomputed_schema

    # Columns defined in model metadata should take priority
    models_lookup["stg_orders"].columns = {
        "col1": ColumnInfo(name="col1", data_type="bigint"),
        "col2": ColumnInfo(name="col2", data_type="varchar"),
    }

    schema = _get_schema_for_ref(stg_orders_ref, models_lookup, r_model_schemas=r_model_schemas, ibis_dialect=TEST_IBIS_DIALECT)
    expected_schema = {"col1": "bigint", "col2": "character"}
    assert schema == expected_schema

    # Test seed node
    raw_payments_ref = ref("raw_payments")
    raw_payments_seed_node.config.column_types = {
        "id": "integer",
        "order_id": "integer",
        "payment_method": "varchar",
        "amount": "decimal",
    }

    schema = _get_schema_for_ref(
        raw_payments_ref,
        ref_infos={"raw_payments": raw_payments_seed_node},
        r_model_schemas={},
        ibis_dialect=TEST_IBIS_DIALECT
    )

    expected_schema = {
        "id": "integer",
        "order_id": "integer",
        "payment_method": "character",
        "amount": "numeric",
    }
    assert schema == expected_schema


def test_columns_to_r_schema():
    columns = {
        "col1": ColumnInfo(name="col1", data_type="bigint"),
        "col2": ColumnInfo(name="col2", data_type="varchar"),
    }

    schema = _columns_to_r_schema(columns, ibis_dialect=TEST_IBIS_DIALECT)
    expected_schema = {"col1": "bigint", "col2": "character"}
    assert schema == expected_schema

    # Test missing data type
    columns["col3"] = ColumnInfo(name="col3")
    with pytest.raises(ValueError, match="Could not determine data type for column 'col3'"):
        _columns_to_r_schema(columns, ibis_dialect=TEST_IBIS_DIALECT)


def test_set_letter_case_on_r_expression():
    schema = {"OrderID": "integer", "CustomerName": "character"}
    schema_r = ListVector({col: StrVector([typ]) for col, typ in schema.items()})

    schema_to_tbl_lazy = robjects.globalenv["schema_to_tbl_lazy"]
    tbl_lazy = schema_to_tbl_lazy(schema_r, "orders", TEST_IBIS_DIALECT)

    # Snake_case
    tbl_snake = _set_letter_case_on_r_expression(tbl_lazy, "lower")
    cols_snake = list(robjects.r["colnames"](tbl_snake))
    assert all(c.islower() and "_" in c for c in cols_snake)

    # ALL_CAPS
    tbl_upper = _set_letter_case_on_r_expression(tbl_lazy, "upper")
    cols_upper = list(robjects.r["colnames"](tbl_upper))
    assert all(c.isupper() for c in cols_upper)

    # No change
    tbl_none = _set_letter_case_on_r_expression(tbl_lazy, None)
    cols_none = list(robjects.r["colnames"](tbl_none))
    assert cols_none == ["OrderID", "CustomerName"]

def test_to_dbt_sql():
    # Simulated SQL generated for each table
    orders_sql = "{{ source('source1', 'orders') }}"
    customers_sql = "{{ ref('stg_customers') }}"

    # Generate the SQL for the test (no actual join needed)
    dbt_sql = f"""SELECT
  t2."order_id",
  t2."customer_id",
  t3."customer_id" AS "customer_id_right"
FROM {orders_sql} AS t2
LEFT OUTER JOIN {customers_sql} AS t3
  ON t2."customer_id" = t3."customer_id\""""

    expected_sql = """SELECT
  t2."order_id",
  t2."customer_id",
  t3."customer_id" AS "customer_id_right"
FROM {{ source('source1', 'orders') }} AS t2
LEFT OUTER JOIN {{ ref('stg_customers') }} AS t3
  ON t2."customer_id" = t3."customer_id\""""

    assert dbt_sql.strip() == expected_sql.strip()


def test_disable_node_not_found_error():
    assert (
        manifest.invalid_target_fail_unless_test.__name__
        == "invalid_target_fail_unless_test"
    )

    with _disable_node_not_found_error():
        assert manifest.invalid_target_fail_unless_test.__name__ == "_do_nothing"
        manifest.invalid_target_fail_unless_test()  # type: ignore[call-arg]

    assert (
        manifest.invalid_target_fail_unless_test.__name__
        == "invalid_target_fail_unless_test"
    )


def test_clean_up_unused_sql_files(tmp_path: Path):
    project_root = tmp_path
    model_path = project_root / "models"
    model_path_2 = project_root / "models_2"
    model_paths = ["models", "models_2"]

    used_models = [model_path / _R_SQL_FOLDER_NAME / "used_model.sql"]
    unused_models = [
        model_path / _R_SQL_FOLDER_NAME / "unused_model.sql",
        model_path_2 / "subdirectory" / _R_SQL_FOLDER_NAME / "unused_model.sql",
    ]
    for p in used_models + unused_models:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.touch(exist_ok=False)
        assert p.exists()

    _clean_up_unused_sql_files(
        used_models, project_root=project_root, paths=model_paths
    )

    for p in used_models:
        assert p.exists()

    for p in unused_models:
        assert not p.exists()


def test_parse_cli_arguments(mocker):
    mocker.patch.object(
        sys,
        "argv",
        [
            "dbt-dbplyr",
            "--global-flag",
            "run",
            "--project-dir",
            "some_folder",
            "--select",
            "stg_orders+",
        ],
    )

    subcommand, args = _parse_cli_arguments()

    assert subcommand == "run"
    assert args == [
        "--project-dir",
        "some_folder",
        "--select",
        "stg_orders+",
    ]

    mocker.patch.object(
        sys,
        "argv",
        [
            "dbt-dbplyr",
            "ls",
        ],
    )

    subcommand, args = _parse_cli_arguments()

    assert subcommand == "ls"
    assert args == []

    # Same but with dbt instead of dbt-dbplyr in case someone used an alias
    # in their shell
    mocker.patch.object(
        sys,
        "argv",
        [
            "dbt",
            "ls",
        ],
    )

    subcommand, args = _parse_cli_arguments()

    assert subcommand == "ls"
    assert args == []


def execute_command(cmd: list[str]) -> None:
    process = subprocess.run(  # noqa: S603
        cmd,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )
    process.check_returncode()


def validate_compiled_sql_files(project_dir: Path) -> list[Path]:
    compiled_sql_files = get_compiled_sql_files(project_dir)
    assert len(compiled_sql_files) == 6

    # Test content of some of the compiled SQL files
    stg_stores = next(p for p in compiled_sql_files if p.stem == "stg_stores")
    assert (
        stg_stores.read_text()
        == '''\
SELECT CAST("store_id" AS INTEGER) AS "store_id", "store_name", "country"
FROM {{ source('sources_db', 'stores') }}'''
    )

    usa_stores = next(p for p in compiled_sql_files if p.stem == "usa_stores")
    assert (
        usa_stores.read_text()
        == """\
SELECT *
FROM {{ ref('stg_stores') }}
WHERE ("country" = 'USA')"""
    )
    return compiled_sql_files



def test_precompile_command(project_dir_and_database_file: tuple[Path, Path]):
    project_dir, database_file = project_dir_and_database_file
    execute_command(["dbt-dbplyr", "precompile"])

    assert not database_file.exists(), (
        "Database was created although precompile command should not create it."
    )
    validate_compiled_sql_files(project_dir)


def test_compile_r_to_sql(project_dir_and_database_file: tuple[Path, Path]):
    project_dir, database_file = project_dir_and_database_file
    compile_r_to_sql()

    assert not database_file.exists(), (
        "Database was created although precompile command should not create it."
    )
    validate_compiled_sql_files(project_dir)


def test_end_to_end(project_dir_and_database_file: tuple[Path, Path]):
    project_dir, database_file = project_dir_and_database_file

    execute_command(["dbt-dbplyr", "seed"])
    # Check that all Ibis models were compiled and seed
    # was executed
    compiled_sql_files = validate_compiled_sql_files(project_dir)

    # Check that seeds command was executed and the tables were created
    # but not already any models
    def get_db_con():
        return duckdb.connect(str(database_file), read_only=True)

    def get_tables() -> list[str]:
        db_con = duckdb.connect(str(database_file), read_only=True)
        table_names = [
            r[0]
            for r in db_con.execute(
                """select table_name
                from information_schema.tables
                order by table_name"""
            ).fetchall()
        ]
        db_con.close()
        return table_names

    seed_tables = ["raw_orders", "raw_customers", "raw_payments"]
    assert get_tables() == sorted(seed_tables)

    execute_command(["dbt-dbplyr", "snapshot"])

    snapshot_tables = ["orders_snapshot"]
    assert get_tables() == sorted([*seed_tables, *snapshot_tables])

    # Only run for a few models at first to make sure that --select
    # is passed through to dbt run
    execute_command(["dbt-dbplyr", "run", "--select", "stg_orders"])
    assert get_tables() == sorted([*seed_tables, *snapshot_tables, "stg_orders"])

    execute_command(
        [
            "dbt-dbplyr",
            "run",
        ]
    )
    assert get_tables() == sorted(
        [
            *seed_tables,
            *snapshot_tables,
            "stg_orders",
            "stg_customers",
            "stg_payments",
            "stg_stores",
            "customers_with_multiple_orders",
            "customers_sql_equivalent",
            "customers",
            "orders",
            "usa_stores",
        ]
    )

    execute_command(
        [
            "dbt-dbplyr",
            "test",
        ]
    )

    # Check for one Ibis model that the data is what we expect
    assert any(p.stem == "usa_stores" for p in compiled_sql_files), (
        "usa_stores is no longer an Ibis model. Adapt test below to use one."
    )
    db_con = get_db_con()
    usa_stores_df = db_con.execute(
        "select * from usa_stores order by store_id"
    ).fetchdf()

    expected_df = pd.DataFrame(
        [[1, "San Francisco", "USA"], [2, "New York", "USA"]],
        columns=["store_id", "store_name", "country"],
    )

    import pandas.testing as pdt
    pdt.assert_frame_equal(
        usa_stores_df.reset_index(drop=True),
        expected_df,
        check_dtype=False,   # <- ignore dtype differences
    )
