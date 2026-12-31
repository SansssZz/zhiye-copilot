"""Structural tests with no HTTP access or downloaded model files."""

from collections import Counter
from pathlib import Path
import json
import re
import pytest

import open_corpus
from scripts.dashboard import compile_results
from evaluations.verify_public import CASES

ROOT = Path(__file__).resolve().parents[1]


def test_public_manifest_and_ui_queries():
    manifest = json.loads((ROOT / "benchmarks/sources.json").read_text())
    assert Counter((item["library"], item["lang"]) for item in manifest) == {
        ("tidb", "zh"): 240,
        ("github", "en"): 30,
        ("gitlab", "en"): 30,
    }
    assert len({r["url"] for r in manifest}) == 300
    assert len({r["name"] for r in manifest}) == 300
    for row in manifest:
        assert Path(row["name"]).name == row["name"] and row["name"].endswith(".md")
        assert row["license"] == open_corpus.LICENSES[row["library"]]
        assert re.fullmatch("[0-9a-f]{64}", row["sha256"])
        assert row["url"].startswith(
            {
                "tidb": f"https://github.com/pingcap/docs-cn/blob/{open_corpus.TIDB}/",
                "github": f"https://raw.githubusercontent.com/github/docs/{open_corpus.GITHUB}/",
                "gitlab": "https://handbook.gitlab.com/handbook/",
            }[row["library"]]
        )
    ui = (ROOT / "frontend/main.tsx").read_text()
    for source, demos in CASES.items():
        for q, prefix in demos:
            assert q in ui
            assert any(
                r["library"] == source and r["name"].startswith(prefix)
                for r in manifest
            )


def test_public_archive_scope():
    with pytest.raises(ValueError):
        open_corpus.read_web("https://example.org/unrelated.md")


def test_dashboard_uses_recorded_counts():
    dashboard = json.loads((ROOT / "versions/v2/dashboard.json").read_text())
    assert dashboard == compile_results()
    assert all(0 <= row["passed"] <= row["total"] for row in dashboard)
    assert (
        sum(row["total"] for row in dashboard if row["name"].startswith("旧版探针"))
        == 750
    )
