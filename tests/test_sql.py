import sqlite3

import pytest

from backend.database.database import connect
from backend.database.insights import record, report


@pytest.fixture
def db(tmp_path):
    import os

    connection = connect(tmp_path, os.getenv("TEST_MYSQL_ROOT"))
    try:
        yield connection
    finally:
        connection.close()


def make(db, trace, role="member", ids=(), cached=False):
    result = {
        "trace_id": trace,
        "usage": [] if cached else [{"input": 3, "output": 2}],
        "mode": "auto",
        "status": "ok",
        "elapsed_ms": 5 if cached else 500,
        "cached": cached,
        "docs": [{"id": key} for key in ids],
    }
    record(db, role, result, {})


def test_sql(db):
    with db:
        db.execute(
            "INSERT INTO docs VALUES(?,?,?,?,?)",
            ("主管's 文件.md", 1, "x", "public", 1),
        )
        for cid in ("a", "b"):
            db.execute(
                "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
                (cid, "主管's 文件.md", 1, "标题", "原文", 1, 0, 2),
            )
    make(db, "1", ids=["a", "b"])
    make(db, "2", cached=True)
    make(db, "3", role="admin")
    with db:
        db.execute("INSERT INTO feedback VALUES(?,?,?)", ("1", "member", 1))
    view = report(db, "member", 20)
    assert view["modes"] == [
        {
            "mode": "auto",
            "requests": 2,
            "hits": 1,
            "refused": 0,
            "avg_ms": 500,
            "tokens": 5,
            "votes": 1,
            "positive": 1,
        }
    ]
    assert view["sources"] == [
        {"name": "主管's 文件.md", "version": 1, "uses_count": 1}
    ]
    assert not report(db, "member", 1)["sources"]
    with db:
        db.execute("UPDATE docs SET active=0")
    assert not report(db, "member", 20)["sources"]


def test_rollback(db):
    import pymysql

    with pytest.raises((sqlite3.IntegrityError, pymysql.err.IntegrityError)):
        make(db, "missing", ids=["ghost"])
    assert not db.execute(
        "SELECT trace FROM runs WHERE trace=?", ("missing",)
    ).fetchone()


def test_compiler(db):
    from backend.tools.nlquery import Intent, query, understand

    make(db, "t4", role="analyst")
    intent, attempt = understand("平均耗时", lambda *_: '{"metric":"latency"}')
    assert attempt == 1 and query(db, "analyst", intent, 20)["rows"][0]["amount"] == 500
    for metric in ("refs", "tokens", "requests", "helpful", "cache", "refusals"):
        query(db, "analyst", Intent(metric=metric), 20)
    assert understand("按天统计请求量", lambda *_: "invalid")[0].group == "day"
    with pytest.raises(ValueError):
        understand("删除数据", lambda *_: "")
    with pytest.raises(ValueError):
        Intent(metric="requests", group="other")
