"""Batch boundary: no user text, document contents or database credentials in the dataset."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def transform(rows):
    env = dict(os.environ, SPARK_LOCAL_IP="127.0.0.1", PYSPARK_PYTHON=sys.executable)
    local = Path("data/jdk/Contents/Home").resolve()
    if local.exists():
        env["JAVA_HOME"] = str(local)
    env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
    for key in ("KB_REDIS", "ADMIN_TOKEN", "MEMBER_TOKEN", "KB_MYSQL_ROOT"):
        env.pop(key, None)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        (root / "ods.json").write_text("".join(json.dumps(r) + "\n" for r in rows))
        subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), str(root)],
            env=env,
            cwd=root,
            check=True,
            timeout=150,
        )
        return json.loads((root / "ads.json").read_text())


def etl(root):
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.master("local[2]")
        .appName("ZhiyeMetrics")
        .config("spark.ui.enabled", "false")
        .config("spark.driver.bindAddress", "127.0.0.1")
        .config("spark.sql.session.timeZone", "UTC")
        .config("spark.sql.shuffle.partitions", "2")
        .getOrCreate()
    )
    try:
        schema = "seq LONG, mode STRING, outcome STRING, cached INT, elapsed_ms LONG, calls INT, tokens LONG, created_at STRING"
        raw = spark.read.schema(schema).json(str(root / "ods.json"))
        raw.createOrReplaceTempView("ods")
        checked = spark.sql("""WITH validated AS (
        SELECT *,try_cast(created_at AS timestamp) AS ts,
          COALESCE(seq>0 AND cached IN (0,1) AND calls>=0 AND tokens>=0 AND elapsed_ms>=0
          AND mode IN ('auto','rag','dual','single','extract')
          AND outcome IN ('ok','insufficient','partial','preview','denied','clarify')
          AND try_cast(created_at AS timestamp) IS NOT NULL
          AND (cached=0 OR (tokens=0 AND calls=0)),FALSE) AS valid
        FROM ods)
        SELECT *,ROW_NUMBER() OVER(PARTITION BY seq ORDER BY valid DESC,ts DESC,mode,outcome,elapsed_ms,calls,tokens,cached) AS pos
        FROM validated""").cache()
        checked.createOrReplaceTempView("checked")
        quality = (
            spark.sql("""SELECT COUNT(*) AS input,
            COUNT_IF(NOT valid) AS invalid, COUNT_IF(valid AND pos>1) AS duplicates FROM checked""")
            .first()
            .asDict()
        )
        dwd = spark.sql(
            "SELECT seq,mode,outcome,cached,elapsed_ms,calls,tokens,to_date(ts) AS day FROM checked WHERE valid AND pos=1"
        )
        dwd.write.parquet(str(root / "dwd"))
    finally:
        spark.stop()
    import chdb

    # Files are local to a unique temporary working directory, never supplied by the client.
    sql = """SELECT day,mode,count() AS requests,sum(tokens) AS tokens,sum(calls) AS total_calls,
        countIf(outcome='insufficient') AS refusals,sum(cached) AS hits,
        quantileExactIf(0.95)(elapsed_ms,calls>0 AND cached=0) AS p95,
        countIf(calls>0 AND cached=0) AS model_requests
        FROM file('dwd/*.parquet',Parquet) GROUP BY day,mode ORDER BY day DESC,mode"""
    groups = json.loads(str(chdb.query(sql, "JSON")))["data"]
    for group in groups:
        group["calls"] = group.pop("total_calls")
        for key in group.keys() - {"day", "mode"}:
            group[key] = int(group[key] or 0)
        if not group["model_requests"]:
            group["p95"] = None
    (root / "dws.json").write_text(json.dumps(groups))

    def total(k):
        return sum(g[k] for g in groups)

    report = dict(
        kind="warehouse",
        **quality,
        count=total("requests"),
        tokens=total("tokens"),
        calls=total("calls"),
        refusals=total("refusals"),
        hits=total("hits"),
        daily=groups,
    )
    if report["count"] + quality["duplicates"] + quality["invalid"] != quality["input"]:
        raise ValueError("分层数量不一致")
    (root / "ads.json").write_text(json.dumps(report))


if __name__ == "__main__":
    etl(Path(sys.argv[1]))
