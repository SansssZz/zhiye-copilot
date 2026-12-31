"""Synthetic inputs remain in temporary files. No participant records are bundled."""

import json

import pytest

from scripts.trial_summary import FIELDS, TASKS, main, summarize


@pytest.fixture
def csv_path(tmp_path):
    return tmp_path / "private.csv"


def write(path, rows):
    path.write_text(
        ",".join(FIELDS) + "\n" + "\n".join(rows) + "\n", encoding="utf-8-sig"
    )


def test_blank_template_contains_header_only(capsys):
    assert main(["--header"]) == 0
    assert capsys.readouterr().out == ",".join(FIELDS) + "\n"


def test_cli_reports_aggregates_without_individuals(csv_path, capsys):
    write(
        csv_path,
        [f"P{i},{task},{i % 2},{i * 10},{i}" for task in TASKS for i in range(1, 6)],
    )
    before = csv_path.read_bytes()
    assert main([str(csv_path)]) == 0
    out = capsys.readouterr()
    assert csv_path.read_bytes() == before
    assert "P1" not in out.out and str(csv_path) not in out.out and not out.err
    result = json.loads(out.out)
    assert result["participants_with_reports"] == 5
    assert result["unreported_task_slots"] == 0
    assert result["overall"] == {
        "reported": 20,
        "completed": 12,
        "completion_pct": 60,
        "median_attempt_seconds": 30,
        "median_completed_seconds": 30,
        "mean_rating": 3,
    }
    assert result["by_task"]["T3"]["completed"] == 3


def test_skips_do_not_count_as_failures_and_small_groups_are_hidden(csv_path):
    write(csv_path, ["P2,T1,1,50,4", "P3,T1,0,300,1", "P5,T2,1,10,3"])
    result = summarize(csv_path)
    assert result["by_task"] is None
    assert result["unreported_task_slots"] == 9
    assert result["overall"]["completion_pct"] == 66.67
    assert result["overall"]["median_attempt_seconds"] == 50
    assert result["overall"]["median_completed_seconds"] == 30
    assert result["overall"]["mean_rating"] == 2.67


def test_no_completed_task_does_not_mean_zero_seconds(csv_path):
    write(csv_path, [f"P{i},T1,0,300,1" for i in (1, 2, 3)])
    result = summarize(csv_path)["overall"]
    assert result["completed"] == 0
    assert result["median_completed_seconds"] is None


@pytest.mark.parametrize(
    "extra",
    [
        "P1,T1,0,2,3",
        "P6,T1,1,2,3",
        "P2,T5,1,2,3",
        "P2,T2,2,2,3",
        "P2,T2,1,301,3",
        "P2,T2,1,0,3",
        "P2,T2,1,3.1,3",
        "P2,T2,1,3,0",
        "P2,T2,1,3,6",
        "hidden-text,T2,1,3,1",
        "P2,T2,1,3,1,hidden-text",
        "P2,T2,1,3",
        "P2,T2,1,3,=hidden-text",
    ],
)
def test_bad_rows_stop_without_echoing_input(csv_path, capsys, extra):
    write(csv_path, ["P1,T1,1,20,5", "P2,T1,0,30,1", "P3,T1,0,300,1", extra])
    assert main([str(csv_path)]) == 2
    out = capsys.readouterr()
    assert not out.out and "第 5 行" in out.err
    assert "hidden-text" not in out.err and str(csv_path) not in out.err


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"\xff\xff",
        b"hidden-text,task,completed,seconds,rating\n",
        b'participant,task,completed,seconds,rating\n"P1,',
    ],
)
def test_reject_bad_csv_and_header(csv_path, capsys, content):
    csv_path.write_bytes(content)
    assert main([str(csv_path)]) == 2
    out = capsys.readouterr()
    assert not out.out and out.err and "hidden-text" not in out.err


def test_insufficient_people_and_missing_file(csv_path, capsys):
    assert main([str(csv_path)]) == 2
    assert str(csv_path) not in capsys.readouterr().err
    write(csv_path, ["P1,T1,1,20,5", "P2,T1,1,1,4"])
    assert main([str(csv_path)]) == 2
    out = capsys.readouterr()
    assert not out.out and "至少需要" in out.err
