"""Real InnoDB races, only on the local server created by check_mysql.py."""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.business import office
from backend.database.database import connect

pytestmark = pytest.mark.integration


@pytest.fixture
def demo(monkeypatch, tmp_path):
    root = os.getenv("TEST_MYSQL_ROOT")
    if not root:
        pytest.skip("Run check_mysql.py test_mysql_v31.py for disposable MySQL")
    directory = Path(root).resolve()
    if (
        directory.parent != (Path(__file__).resolve().parents[1] / "data").resolve()
        or not re.fullmatch(r"tmp[a-z0-9_]{8}", directory.name)
        or not (directory / "kb.sock").is_socket()
    ):
        pytest.skip(
            "Requires check_mysql.py's temporary server, never a configured application database"
        )
    db = connect(tmp_path, directory)
    try:
        assert db.dialect == "mysql"
        office.init(db)
        monkeypatch.setattr(
            office, "mcp", lambda name, data: {"day": data["day"], "weekday": "模拟"}
        )
        yield SimpleNamespace(db=db)
    finally:
        db.close()


def leave(demo, employee, offset):
    day = date.today() + timedelta(days=offset)
    return office.run(demo, employee, f"申请{day}年假，原因：就医", "leave", "test")[
        "draft"
    ]["id"]


def race(demo, tasks):
    gate = Barrier(len(tasks))

    def perform(args):
        gate.wait(timeout=10)
        try:
            return office.transition(demo.db, *args)["state"]
        except HTTPException as exc:
            return exc.status_code

    with ThreadPoolExecutor(max_workers=len(tasks)) as workers:
        return list(workers.map(perform, tasks))


def balance(demo, employee):
    return demo.db.execute(
        "SELECT balance FROM staff_demo WHERE owner=?", (employee,)
    ).fetchone()[0]


def test_mysql_duplicate_submission_and_approval(demo):
    before = balance(demo, "E001")
    ident = leave(demo, "E001", 1)
    assert race(demo, [("E001", ident, "submit")] * 4) == ["pending"] * 4
    assert race(demo, [("admin", ident, "approve")] * 4) == ["approved"] * 4
    assert balance(demo, "E001") == before - 1
    assert (
        demo.db.execute(
            "SELECT count(*) FROM application_days WHERE app_id=?", (ident,)
        ).fetchone()[0]
        == 1
    )


def test_mysql_competing_same_day_requests(demo):
    ids = [leave(demo, "E002", 2) for _ in range(2)]
    outcomes = race(demo, [("E002", ident, "submit") for ident in ids])
    assert set(outcomes) == {409, "pending"}
    winner = ids[outcomes.index("pending")]
    loser = ids[outcomes.index(409)]
    office.transition(demo.db, "admin", winner, "reject")
    assert office.transition(demo.db, "E002", loser, "submit")["state"] == "pending"


def test_mysql_submit_against_cancel(demo):
    ident = leave(demo, "E003", 3)
    results = race(demo, [("E003", ident, "submit"), ("E003", ident, "cancel")])
    assert results.count(409) == 1
    state = demo.db.execute(
        "SELECT state FROM applications WHERE id=?", (ident,)
    ).fetchone()[0]
    assert state in results
    assert demo.db.execute(
        "SELECT count(*) FROM application_days WHERE app_id=?", (ident,)
    ).fetchone()[0] == int(state == "pending")


def test_mysql_last_day_spend_vs_approval(demo):
    ids = [leave(demo, "E004", offset) for offset in (4, 5)]
    for ident in ids:
        office.transition(demo.db, "E004", ident, "submit")
    with demo.db:
        demo.db.execute("UPDATE staff_demo SET balance=1 WHERE owner=?", ("E004",))
    outcomes = race(demo, [("admin", ident, "approve") for ident in ids])
    assert set(outcomes) == {409, "approved"}
    assert balance(demo, "E004") == 0
    assert (
        demo.db.execute(
            "SELECT state FROM applications WHERE id=?", (ids[outcomes.index(409)],)
        ).fetchone()[0]
        == "pending"
    )
