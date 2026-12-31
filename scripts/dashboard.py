"""Build the small read-only dashboard from saved experiments. Never run holdouts here."""

from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "versions/v2"


def compile_results():
    def load(name):
        return json.loads((REPORTS / (name + ".json")).read_text(encoding="utf8"))

    rows = []

    def add(label, passed, total):
        if not 0 <= passed <= total or not total:
            raise ValueError(label)
        rows.append(dict(name=label, passed=passed, total=total))

    for mode, label in (("dev", "开发"), ("holdout", "留出")):
        rag = load("rag-" + mode)
        add(label + " · 证据问答（整题）", *rag["passed"])
        add(label + " · 证据不足时拒答或澄清", *rag["refusal"])

    for name, group in (("dev", "开发"), ("holdout", "留出")):
        intent = load("intent-" + name)["rules_and_bge"]
        add(group + " · 首阶段意图", intent["correct"], intent["n"])
        methods = load("retrieval-small-" + name)["methods"]
        for key, label in [("bm25", "BM25"), ("hybrid", "Small 混合")]:
            method = methods[key]
            add(
                group + " · " + label + " 首位命中", method["top1_correct"], method["n"]
            )
    for name, label in [
        ("development", "开发 · 办公任务"),
        ("holdout", "留出 · 办公任务"),
        ("dialogues", "双语对话 · 开发回归"),
    ]:
        file = ROOT / "evals/reports" / (name + "-local-small.json")
        doc = json.loads(file.read_text(encoding="utf-8"))
        run = doc["summary"]
        if doc.get("evidence_policy") != "grounded" or run["needs_local"]:
            raise ValueError("Missing a complete run with evidence checks: " + name)
        add(label, run["pass"], run["tasks"])
    for split, group in (("dev", "开发"), ("holdout", "留出")):
        methods = load("retrieval-m3-" + split)["methods"]
        for key, label in [
            ("dense", "M3 纯向量"),
            ("hybrid", "M3 混合"),
            ("rerank", "混合加模型重排"),
            ("rewrite", "改写加重排"),
        ]:
            series = methods[key]
            add(
                group + " · " + label + " 首位命中", series["top1_correct"], series["n"]
            )
    wix = load("wix-expert")["all"]
    add("历史 WixQA · 词法检索前五条证据齐全", wix["full_evidence_count"], wix["n"])
    for row in load("legacy-750"):
        add("旧版探针 · " + row["name"], row["passed"], row["total"])
    return rows


if __name__ == "__main__":
    (REPORTS / "dashboard.json").write_text(
        json.dumps(compile_results(), ensure_ascii=False, indent=2) + "\n"
    )
