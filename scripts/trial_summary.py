"""Summarise a small, voluntary Zhiye study. Read local CSV, emit aggregates only."""

from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from pathlib import Path

FIELDS = ("participant", "task", "completed", "seconds", "rating")
TASKS = ("T1", "T2", "T3", "T4")
MIN_GROUP = 3


class TrialError(ValueError):
    """Sanitised message. Never include input data or paths in diagnostics."""


def read_rows(path: Path):
    observations = {}
    with path.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, strict=True)
        if next(reader, None) != list(FIELDS):
            raise TrialError("表头应为 " + ",".join(FIELDS))
        for row in reader:
            line = f"第 {reader.line_num} 行"
            if len(row) != len(FIELDS):
                raise TrialError(line + "应只有五列")
            person, task, completed, seconds, rating = row
            if not re.fullmatch(r"P[1-5]", person) or task not in TASKS:
                raise TrialError(line + "请只用匿名编号 P1–P5 与任务编号 T1–T4")
            if (person, task) in observations:
                raise TrialError(line + "重复记录同一人的同一任务")
            if completed not in {"0", "1"} or not re.fullmatch(r"[1-5]", rating):
                raise TrialError(line + "完成标记须为 0 或 1，评分须为 1–5 的整数")
            if not re.fullmatch(r"[1-9][0-9]{0,2}", seconds) or int(seconds) > 300:
                raise TrialError(line + "耗时须为 1–300 的整数秒")
            observations[person, task] = (int(completed), int(seconds), int(rating))
    return observations


def metrics(rows: list[tuple[int, int, int]]):
    successful_times = [seconds for done, seconds, _ in rows if done]
    return {
        "reported": len(rows),
        "completed": len(successful_times),
        "completion_pct": round(100 * len(successful_times) / len(rows), 2),
        "median_attempt_seconds": statistics.median(row[1] for row in rows),
        "median_completed_seconds": statistics.median(successful_times)
        if successful_times
        else None,
        "mean_rating": round(statistics.mean(row[2] for row in rows), 2),
    }


def summarize(path: Path):
    observations = read_rows(path)
    participants = len({person for person, _ in observations})
    if participants < MIN_GROUP:
        raise TrialError("至少需要 3 人提供有效自报记录，未输出统计")
    by_task = {
        task: [row for (_, key), row in observations.items() if key == task]
        for task in TASKS
    }
    # If any task has too few answers, suppress all task metrics. Subtraction
    # from the overall totals would otherwise reveal a small group's responses.
    show_tasks = all(len(rows) >= MIN_GROUP for rows in by_task.values())
    summary = {
        "source": "voluntary_self_report",
        "participants_with_reports": participants,
        "unreported_task_slots": len(TASKS) * participants - len(observations),
        "overall": metrics(list(observations.values())),
        "by_task": {k: metrics(v) for k, v in by_task.items()} if show_tasks else None,
    }
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", type=Path, nargs="?")
    parser.add_argument("--header", action="store_true", help="只打印空表表头")
    args = parser.parse_args(argv)
    if args.header and not args.csv_path:
        print(",".join(FIELDS))
        return 0
    if args.header or not args.csv_path:
        parser.error("指定一个本地 CSV 或单独使用 --header")
    try:
        result = summarize(args.csv_path)
    except TrialError as error:
        print(error, file=sys.stderr)
        return 2
    except (OSError, UnicodeError, csv.Error):
        print("无法读取文件，请检查路径、UTF-8 编码及 CSV 格式", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
