"""Fictional questions and temporary CSV files only."""

import csv
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from annotations.adjudicate import apply, differences, read_review, write_review


class AdjudicationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file = Path(temp.name) / "review.csv"
        self.raw = {
            "intent": [{"id": "I1", "query": "模拟一", "expected": "leave"}],
            "retrieval": [
                {"id": "R1", "q": "模拟二", "gold": ["a.md", "b.md"]},
                {"id": "R2", "q": "模拟三", "gold": ["c.md"]},
                {"id": "R3", "q": "模拟四", "gold": ["d.md"]},
            ],
        }
        self.rows = {
            "intent": [
                {
                    "id": "I1",
                    "query": "模拟一",
                    "split": "dev",
                    "expected": "other",
                    "note": " =1+2",
                }
            ],
            "retrieval": [
                {"id": "R1", "q": "模拟二", "gold": ["b.md", "a.md"]},
                {"id": "R2", "q": "模拟三", "gold": [], "note": '没有,"证据"\n见附件'},
                {"id": "R3", "q": "模拟四", "gold": None},
            ],
            "new": [{"id": "N1", "query": "新问题", "expected": "leave"}],
            "agent_tasks": [{"id": "H1"}],
        }
        self.diffs = differences(self.rows, self.raw)
        write_review(self.file, self.diffs)
        with self.file.open(encoding="utf-8-sig", newline="") as handle:
            self.csv = list(csv.reader(handle))
        for row, decision in zip(self.csv[1:], ["保留人工", "采纳原标", "剔除"]):
            row[-2:] = [decision, "模拟依据"]

    def _read(self, rows):
        with self.file.open("w", encoding="utf-8-sig", newline="") as handle:
            csv.writer(handle).writerows(rows)
        return read_review(self.file, self.diffs)

    def test_blind_review_round_trip_and_apply(self):
        self.assertTrue(self.file.read_bytes().startswith(b"\xef\xbb\xbf"))
        self.assertEqual([r["id"] for r in self.diffs], ["I1", "R2", "R3"])
        self.assertEqual(self.csv[1][2:5], ["其他", "年假申请", "原文  =1+2"])
        self.assertEqual(self.csv[2][2], "不能回答")
        self.csv[2][4] = self.csv[2][4].replace("\n", "\r\n")
        decisions = self._read(self.csv[:1] + self.csv[:0:-1])
        records = apply(self.rows, self.raw, decisions)
        self.assertEqual(records["new"], self.rows["new"])
        self.assertEqual(records["agent_tasks"], self.rows["agent_tasks"])
        self.assertEqual(records["intent"][0]["expected"], "other")
        self.assertEqual(records["intent"][0]["split"], "dev")
        self.assertEqual(records["intent"][0]["note"], " =1+2")
        self.assertEqual(len(records["retrieval"]), 2)
        revised = records["retrieval"][1]
        self.assertEqual(revised["gold"], ["c.md"])
        self.assertEqual(revised["review"]["initial"], [])
        self.assertEqual(revised["review"]["reason"], "模拟依据")
        revised["gold"].clear()
        self.assertEqual(self.raw["retrieval"][1]["gold"], ["c.md"])
        self.assertEqual(self.rows["retrieval"][1]["gold"], [])

    def test_empty_and_no_overwrite(self):
        with self.assertRaises(FileExistsError):
            write_review(self.file, self.diffs)
        missing = self.file.with_name("no-differences.csv")
        write_review(missing, [])
        self.assertFalse(missing.exists())
        self.assertEqual(read_review(missing, []), {})
        untouched = {"new": self.rows["new"]}
        self.assertEqual(apply(untouched, self.raw, {}), untouched)
        with self.assertRaisesRegex(ValueError, "找不到"):
            read_review(missing, self.diffs)

    def test_corruption_and_unknown_decisions(self):
        for col in range(5):
            rows = deepcopy(self.csv)
            rows[1][col] = "篡改"
            with self.assertRaisesRegex(ValueError, "题号|前五列"):
                self._read(rows)
        for rows in (
            self.csv[:-1],
            self.csv + [self.csv[-1]],
            self.csv[1:],
            self.csv + [[]],
        ):
            with self.assertRaises(ValueError):
                self._read(rows)
        for choice, reason in (
            ("同意", "原文"),
            ("剔除", "   "),
            ("保留人工", "无依据"),
            ("采纳原标", " @测试"),
            ("剔除", "\t+1"),
        ):
            self.csv[-1][-2:] = [choice, reason]
            with self.assertRaises(ValueError):
                self._read(self.csv)

    def test_recheck_decisions_when_called_directly(self):
        with self.assertRaisesRegex(ValueError, "题号"):
            apply(self.rows, self.raw, {})
        decisions = self._read(self.csv)
        decisions["R3"]["decision"] = "保留人工"
        with self.assertRaisesRegex(ValueError, "无法判断"):
            apply(self.rows, self.raw, decisions)
        decisions["R3"]["decision"] = "采纳原标"
        self.assertEqual(
            apply(self.rows, self.raw, decisions)["retrieval"][2]["gold"], ["d.md"]
        )
        self.rows["intent"][0]["query"] = "另一题"
        with self.assertRaisesRegex(ValueError, "题目"):
            differences(self.rows, self.raw)
