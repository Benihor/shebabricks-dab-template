"""Serverless medallion tasks for the bundled visits sample."""

from __future__ import annotations

import argparse
import re
from datetime import datetime, timezone

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType
from pyspark.sql.window import Window

SOURCE_COLUMNS = [
    "visit_id",
    "patient_id",
    "department",
    "visit_date",
    "status",
    "domain",
    "cost_center",
]
DUPLICATE_SIGNATURE = [column for column in SOURCE_COLUMNS if column != "visit_id"]
SIMULATED_DBU_PER_HOUR = 0.5
SAFE_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def identifier(value: str) -> str:
    if not SAFE_IDENTIFIER.fullmatch(value):
        raise ValueError(f"Unsafe SQL identifier: {value!r}")
    return f"`{value}`"


def sql_string(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def table_name(catalog: str, schema: str, table: str) -> str:
    return ".".join(identifier(part) for part in (catalog, schema, table))


def apply_tags(
    spark: SparkSession,
    object_type: str,
    object_name: str,
    *,
    env: str,
    domain: str,
    cost_center: str,
    classification: str,
) -> None:
    tags = {
        "env": env,
        "domain": domain,
        "cost_center": cost_center,
        "data_classification": classification,
    }
    assignments = ", ".join(
        f"{sql_string(key)} = {sql_string(value)}" for key, value in tags.items()
    )
    spark.sql(f"ALTER {object_type} {object_name} SET TAGS ({assignments})")


def tag_governance_objects(spark: SparkSession, args: argparse.Namespace) -> None:
    """Tag catalog and medallion schemas (requires APPLY TAG on the catalog)."""
    catalog = identifier(args.catalog)
    apply_tags(
        spark,
        "CATALOG",
        catalog,
        env=args.env,
        domain=args.domain,
        cost_center=args.cost_center,
        classification="internal",
    )
    for schema, classification in (
        ("bronze", "restricted"),
        ("silver", "restricted"),
        ("gold", "internal"),
    ):
        apply_tags(
            spark,
            "SCHEMA",
            f"{catalog}.{identifier(schema)}",
            env=args.env,
            domain=args.domain,
            cost_center=args.cost_center,
            classification=classification,
        )


def grant_table_access(
    spark: SparkSession,
    full_name: str,
    *,
    engineer_group: str,
    analyst_group: str,
    analyst_read: bool,
) -> None:
    engineer = identifier(engineer_group)
    analyst = identifier(analyst_group)
    spark.sql(f"GRANT SELECT, MODIFY ON TABLE {full_name} TO {engineer}")
    if analyst_read:
        spark.sql(f"GRANT SELECT ON TABLE {full_name} TO {analyst}")


def revoke_account_users(spark: SparkSession, object_kind: str, full_name: str) -> None:
    """Revoke direct ``account users`` privileges on schema/table only.

    Catalog-level REVOKE is owner-only (see harden_catalog_access.sql). The job
    must not attempt catalog REVOKE — db_deployer lacks MANAGE on the sandbox.
    """
    spark.sql(f"REVOKE ALL PRIVILEGES ON {object_kind} {full_name} FROM `account users`")


def harden_non_gold_access(spark: SparkSession, catalog: str, schema: str, table: str) -> None:
    """Best-effort direct child cleanup after owner catalog harden."""
    cat = identifier(catalog)
    sch = identifier(schema)
    tbl = table_name(catalog, schema, table)
    revoke_account_users(spark, "SCHEMA", f"{cat}.{sch}")
    revoke_account_users(spark, "TABLE", tbl)


def write_table(dataframe: DataFrame, full_name: str) -> None:
    (
        dataframe.write.format("delta")
        .mode("overwrite")
        .option("overwriteSchema", "true")
        .saveAsTable(full_name)
    )


def bronze(spark: SparkSession, args: argparse.Namespace) -> None:
    if not args.source:
        raise ValueError("--source is required for the bronze phase")
    source_path = args.source if args.source.startswith("file:") else f"file:{args.source}"
    schema = StructType([StructField(column, StringType(), True) for column in SOURCE_COLUMNS])
    raw = (
        spark.read.option("header", "true")
        .option("mode", "FAILFAST")
        .schema(schema)
        .csv(source_path)
    )
    if raw.count() != 60:
        raise ValueError("Source CSV must contain exactly 60 data rows")

    output = (
        raw.withColumn("_ingested_at", F.current_timestamp())
        .withColumn("_env", F.lit(args.env))
        .withColumn("_domain", F.lit(args.domain))
    )
    full_name = table_name(args.catalog, "bronze", "sample_visits")
    write_table(output, full_name)
    tag_governance_objects(spark, args)
    apply_tags(
        spark,
        "TABLE",
        full_name,
        env=args.env,
        domain=args.domain,
        cost_center=args.cost_center,
        classification="restricted",
    )
    grant_table_access(
        spark,
        full_name,
        engineer_group=args.engineer_group,
        analyst_group=args.analyst_group,
        analyst_read=False,
    )
    harden_non_gold_access(spark, args.catalog, "bronze", "sample_visits")


def silver(spark: SparkSession, args: argparse.Namespace) -> None:
    source = spark.table(table_name(args.catalog, "bronze", "sample_visits"))
    valid = (
        source.withColumn(
            "_parsed_visit_date",
            F.try_to_timestamp("visit_date", F.lit("yyyy-MM-dd")).cast("date"),
        )
        .filter(F.col("patient_id").isNotNull() & F.col("_parsed_visit_date").isNotNull())
        .withColumn(
            "_duplicate_rank",
            F.row_number().over(
                Window.partitionBy(*DUPLICATE_SIGNATURE).orderBy(F.col("visit_id").asc())
            ),
        )
        .filter(F.col("_duplicate_rank") == 1)
        .drop("_duplicate_rank", "visit_date")
        .withColumnRenamed("_parsed_visit_date", "visit_date")
        .select(
            "visit_id",
            "patient_id",
            "department",
            "visit_date",
            "status",
            "domain",
            "cost_center",
            "_ingested_at",
            "_env",
            "_domain",
        )
    )
    if valid.count() != 55:
        raise ValueError(
            "Silver must contain 55 rows; the bundled source is deduplicated on all "
            "source fields except visit_id"
        )

    full_name = table_name(args.catalog, "silver", "sample_visits_clean")
    write_table(valid, full_name)
    apply_tags(
        spark,
        "TABLE",
        full_name,
        env=args.env,
        domain=args.domain,
        cost_center=args.cost_center,
        classification="restricted",
    )
    grant_table_access(
        spark,
        full_name,
        engineer_group=args.engineer_group,
        analyst_group=args.analyst_group,
        analyst_read=False,
    )
    harden_non_gold_access(spark, args.catalog, "silver", "sample_visits_clean")

def _tag_map(spark: SparkSession, sql: str) -> dict[str, str]:
    return {row["tag_name"]: row["tag_value"] for row in spark.sql(sql).collect()}


def verify_governance_tags(spark: SparkSession, args: argparse.Namespace) -> None:
    """Require env/domain/cost_center/data_classification on catalog, schemas, tables."""
    catalog = args.catalog
    required = ("env", "domain", "cost_center", "data_classification")
    expected_common = {
        "env": args.env,
        "domain": args.domain,
        "cost_center": args.cost_center,
    }
    failures: list[str] = []

    catalog_tags = _tag_map(
        spark,
        # Identifiers are escaped via sql_string; values come from bundle args only.
        f"""
        SELECT tag_name, tag_value
        FROM system.information_schema.catalog_tags
        WHERE catalog_name = {sql_string(catalog)}
        """,  # noqa: S608
    )
    expected_catalog = {**expected_common, "data_classification": "internal"}
    for key in required:
        if catalog_tags.get(key) != expected_catalog[key]:
            failures.append(
                f"catalog tag {key}={catalog_tags.get(key)!r}, expected {expected_catalog[key]!r}"
            )

    for schema, classification in (
        ("bronze", "restricted"),
        ("silver", "restricted"),
        ("gold", "internal"),
    ):
        schema_tags = _tag_map(
            spark,
            f"""
            SELECT tag_name, tag_value
            FROM system.information_schema.schema_tags
            WHERE catalog_name = {sql_string(catalog)}
              AND schema_name = {sql_string(schema)}
            """,  # noqa: S608
        )
        expected = {**expected_common, "data_classification": classification}
        for key in required:
            if schema_tags.get(key) != expected[key]:
                failures.append(
                    f"schema {schema} tag {key}={schema_tags.get(key)!r}, "
                    f"expected {expected[key]!r}"
                )

    for schema, table, classification in (
        ("bronze", "sample_visits", "restricted"),
        ("silver", "sample_visits_clean", "restricted"),
        ("gold", "daily_visit_counts", "internal"),
    ):
        table_tags = _tag_map(
            spark,
            f"""
            SELECT tag_name, tag_value
            FROM system.information_schema.table_tags
            WHERE catalog_name = {sql_string(catalog)}
              AND schema_name = {sql_string(schema)}
              AND table_name = {sql_string(table)}
            """,  # noqa: S608
        )
        expected = {**expected_common, "data_classification": classification}
        for key in required:
            if table_tags.get(key) != expected[key]:
                failures.append(
                    f"table {schema}.{table} tag {key}={table_tags.get(key)!r}, "
                    f"expected {expected[key]!r}"
                )

    if failures:
        raise ValueError("Tag verification failed: " + "; ".join(failures))
    print(
        "Tag verification passed: catalog, bronze/silver/gold schemas, "
        "and medallion tables have env/domain/cost_center/data_classification"
    )


def validate_outputs(spark: SparkSession, args: argparse.Namespace) -> None:
    catalog = args.catalog
    bronze_count = spark.table(table_name(catalog, "bronze", "sample_visits")).count()
    silver_count = spark.table(table_name(catalog, "silver", "sample_visits_clean")).count()
    gold = spark.table(table_name(catalog, "gold", "daily_visit_counts"))
    totals = gold.agg(
        F.coalesce(F.sum("visit_count"), F.lit(0)).alias("visits"),
        F.sum(
            F.when(F.col("domain").isNull() | F.col("cost_center").isNull(), 1).otherwise(0)
        ).alias("null_tags"),
    ).first()
    failures = []
    if bronze_count != 60:
        failures.append(f"bronze rows={bronze_count}, expected 60")
    if silver_count != 55:
        failures.append(f"silver rows={silver_count}, expected 55")
    if totals["visits"] != 55:
        failures.append(f"gold visit sum={totals['visits']}, expected 55")
    if totals["null_tags"] != 0:
        failures.append(f"gold rows with null domain/cost_center={totals['null_tags']}")
    if failures:
        raise ValueError("Acceptance validation failed: " + "; ".join(failures))
    print("Acceptance validation passed: bronze=60, silver=55, gold_sum=55, gold_null_tags=0")
    verify_governance_tags(spark, args)


def gold(spark: SparkSession, args: argparse.Namespace) -> None:
    source = spark.table(table_name(args.catalog, "silver", "sample_visits_clean"))
    daily = (
        source.withColumn("domain", F.coalesce(F.col("domain"), F.lit(args.domain)))
        .withColumn("cost_center", F.coalesce(F.col("cost_center"), F.lit(args.cost_center)))
        .groupBy("department", "visit_date", "domain", "cost_center")
        .agg(F.count(F.lit(1)).cast("long").alias("visit_count"))
    )
    full_name = table_name(args.catalog, "gold", "daily_visit_counts")
    write_table(daily, full_name)
    apply_tags(
        spark,
        "TABLE",
        full_name,
        env=args.env,
        domain=args.domain,
        cost_center=args.cost_center,
        classification="internal",
    )
    grant_table_access(
        spark,
        full_name,
        engineer_group=args.engineer_group,
        analyst_group=args.analyst_group,
        analyst_read=True,
    )
    validate_outputs(spark, args)


def parse_start_time(value: str) -> datetime:
    normalized = value.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        raise ValueError(f"Invalid Databricks job start time: {value!r}") from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def telemetry(spark: SparkSession, args: argparse.Namespace) -> None:
    if not args.run_id or not args.start_time:
        raise ValueError("--run-id and --start-time are required for telemetry")
    rows_processed = spark.table(
        table_name(args.catalog, "silver", "sample_visits_clean")
    ).count()
    duration_seconds = max(
        0, int((datetime.now(timezone.utc) - parse_start_time(args.start_time)).total_seconds())
    )
    simulated_dbu_cost = round(duration_seconds / 3600 * SIMULATED_DBU_PER_HOUR, 6)
    full_name = table_name(args.catalog, "gold", "finops_telemetry")
    spark.sql(
        f"""
        CREATE TABLE IF NOT EXISTS {full_name} (
          run_id STRING NOT NULL,
          target_env STRING NOT NULL,
          domain STRING NOT NULL,
          cost_center STRING NOT NULL,
          duration_seconds BIGINT NOT NULL,
          rows_processed BIGINT NOT NULL,
          simulated_dbu_cost DOUBLE NOT NULL
        ) USING DELTA
        """
    )
    row = spark.createDataFrame(
        [
            (
                str(args.run_id),
                args.env,
                args.domain,
                args.cost_center,
                duration_seconds,
                rows_processed,
                simulated_dbu_cost,
            )
        ],
        (
            "run_id string, target_env string, domain string, cost_center string, "
            "duration_seconds long, rows_processed long, simulated_dbu_cost double"
        ),
    )
    row.createOrReplaceTempView("incoming_finops_telemetry")
    spark.sql(
        f"""
        MERGE INTO {full_name} AS target
        USING incoming_finops_telemetry AS source
        ON target.run_id = source.run_id
        WHEN MATCHED THEN UPDATE SET *
        WHEN NOT MATCHED THEN INSERT *
        """
    )
    apply_tags(
        spark,
        "TABLE",
        full_name,
        env=args.env,
        domain=args.domain,
        cost_center=args.cost_center,
        classification="internal",
    )
    grant_table_access(
        spark,
        full_name,
        engineer_group=args.engineer_group,
        analyst_group=args.analyst_group,
        analyst_read=True,
    )
    print(
        f"Telemetry upserted for run_id={args.run_id}; rows_processed={rows_processed}; "
        f"simulated_dbu_cost={simulated_dbu_cost} DBU-equivalent"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=("bronze", "silver", "gold", "telemetry"), required=True)
    parser.add_argument("--source")
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--env", required=True)
    parser.add_argument("--domain", required=True)
    parser.add_argument("--cost-center", required=True)
    parser.add_argument("--engineer-group", required=True)
    parser.add_argument("--analyst-group", required=True)
    parser.add_argument("--run-id")
    parser.add_argument("--start-time")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    # Validate all values before using them in SQL identifiers.
    for value in (args.catalog, args.engineer_group, args.analyst_group):
        identifier(value)
    spark = SparkSession.getActiveSession() or SparkSession.builder.getOrCreate()
    phases = {"bronze": bronze, "silver": silver, "gold": gold, "telemetry": telemetry}
    phases[args.phase](spark, args)


if __name__ == "__main__":
    main()
