"""Exercise adjudication on temporary, fictional archives only."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from annotations.rescore import summarize


class AnnotationRescoreTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.archive = self.root / "versions/v2"
        self.archive.mkdir(parents=True)
        self.bench = self.root / "benchmarks"
        self.bench.mkdir()
        self.policies = self.root / "policies"
        self.policies.mkdir()
        corpus = hashlib.sha256()
        for name in ("a.md", "b.md", "c.md"):
            (self.policies / name).write_bytes(b"demo")
            corpus.update(name.encode() + b"\0demo\0")

        self.intent = [
            {
                "id": f"i{i}",
                "split": split,
                "query": f"模拟问题{i}",
                "expected": "other",
            }
            for i, split in enumerate(("dev", "dev", "holdout"))
        ]
        sha = self.dataset("intent", self.intent)
        for split in ("dev", "holdout"):
            report = {
                "split": split,
                "sha256": {"intent.jsonl": sha},
                "cases": [
                    dict(r, rules="leave", predicted="other")
                    for r in self.intent
                    if r["split"] == split
                ],
            }
            self.save("intent-" + split, report)
        self.retrieval = [
            {"id": f"r{i}", "split": "dev", "q": str(i), "gold": ["c.md"]}
            for i in range(3)
        ]
        self.save(
            "retrieval-small-dev",
            {
                "split": "dev",
                "queries_sha256": self.dataset("retrieval", self.retrieval),
                "corpus_sha256": corpus.hexdigest(),
                "methods": {
                    "hybrid": {
                        "rows": [
                            {"id": "r2", "top": []},
                            {"id": "r0", "top": ["a.md", "b.md"]},
                            {"id": "r1", "top": ["a.md"]},
                        ]
                    }
                },
            },
        )

    def dataset(self, suite, rows):
        content = "\n".join(json.dumps(r) for r in rows).encode()
        (self.bench / f"{suite}.jsonl").write_bytes(content)
        return hashlib.sha256(content).hexdigest()

    def save(self, name, report):
        (self.archive / f"{name}.json").write_text(json.dumps(report), encoding="utf-8")

    def test_only_adjudicated_rows_and_labels(self):
        rows = [self.intent[2], dict(self.intent[0], expected="leave")]
        report = summarize(self.root, {"intent": rows})
        self.assertIn(
            "意图开发集（dev）　首阶段意图准确率，纯规则 1/1（100.00%），规则加 BGE 0/1",
            report,
        )
        self.assertIn(
            "意图留出集（holdout）　首阶段意图准确率，纯规则 0/1（0.00%），规则加 BGE 1/1",
            report,
        )
        self.assertNotIn("模拟问题", report)
        self.assertNotIn("leave", report)
        self.assertEqual(summarize(self.root, {"agent_tasks": [{}]}), "")

    def test_macro_recall_and_abstention(self):
        rows = [
            dict(row, gold=gold)
            for row, gold in zip(self.retrieval, [["b.md", "c.md"], ["a.md"], []])
        ]
        report = summarize(self.root, {"retrieval": rows})
        self.assertIn("不可答 1 题", report)
        self.assertIn("首位命中 1/2（50.00%），Recall@5 75.00%，MRR@5 0.7500", report)
        report = summarize(self.root, {"retrieval": [rows[-1]]})
        self.assertIn("无可计分样本", report)
        self.assertNotIn("Recall@5", report)

    def test_fingerprints_must_match(self):
        (self.policies / "b.md").write_bytes(b"changed")
        (self.bench / "intent.jsonl").write_bytes(b"changed")
        report = summarize(
            self.root, {"intent": self.intent, "retrieval": self.retrieval}
        )
        self.assertEqual(report.count("跳过重算"), 3)
        self.assertIn("题库指纹", report)
        self.assertIn("语料指纹", report)

    def test_invalid_labels_and_archives_skip_only_affected_group(self):
        for row in (
            dict(self.intent[0], query="题面已修改"),
            dict(self.intent[0], split="holdout"),
        ):
            self.assertIn("跳过重算", summarize(self.root, {"intent": [row]}))
        self.assertIn("跳过重算", summarize(self.root, {"intent": self.intent[:1] * 2}))
        self.assertIn(
            "跳过重算",
            summarize(
                self.root, {"retrieval": [dict(self.retrieval[0], gold=["x.md"])]}
            ),
        )
        (self.archive / "intent-holdout.json").unlink()
        report = summarize(self.root, {"intent": self.intent})
        self.assertEqual(report.count("跳过重算"), 1)
        self.assertIn("纯规则 0/2", report)
        self.save("intent-dev", {})
        self.assertIn("格式错误", summarize(self.root, {"intent": self.intent}))
