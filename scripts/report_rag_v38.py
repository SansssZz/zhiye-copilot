"""Build a paired review with every fix, regression and unresolved example."""

from pathlib import Path
import json
import argparse
from collections import Counter


def results(path):
    return {item["id"]: item for item in map(json.loads, path.read_text().splitlines())}


def render(before, after, output):
    stages = ("变更前", "变更后")
    all_runs = [results(p / "cases.jsonl") for p in (before, after)]
    if not all_runs[0]:
        raise ValueError("评测文件为空")
    base = all_runs[0]
    end = all_runs[-1]
    if not all(set(base) == set(r) for r in all_runs):
        raise ValueError("题目不齐，不允许比较")
    counts = Counter()

    def clean(s):
        return s.replace("|", "／").replace("\n", " / ").strip()

    lines = []
    for key, q in base.items():
        cases = [r[key] for r in all_runs]
        assert all(
            c["q"] == q["q"] and c["must"] == q["must"] and c["source"] == q["source"]
            for c in cases
        )
        category = {
            (True, True): "保持通过",
            (True, False): "退步",
            (False, True): "修复",
            (False, False): "仍未通过",
        }[(q["passed"], end[key]["passed"])]
        counts[category] += 1
        if category == "保持通过":
            continue
        lines.append(f"### {key}　{category} · {q['kind']}\n\n{q['q']}\n")
        target = (
            (q["source"] + " · " + "、".join(q["must"]))
            if q["source"]
            else "应拒答或澄清，不给出确定结论"
        )
        lines.append(f"预期　{target}\n")
        for stage, item in zip(stages, cases, strict=True):
            out = item["result"]
            verdict = "通过" if item["passed"] else "未通过"
            sources = ", ".join(
                d["name"] + " v" + str(d["version"]) for d in out["docs"]
            )
            reasons = " ".join(p.get("reason", "") for p in out["parts"]).strip()
            lines.append(
                f"- {stage} {verdict}　{clean(out['answer'])}　{sources or reasons}"
            )
        lines.append("")
    heading = "# 证据问答逐题对照\n\n两次运行使用相同问题和判定条件。列出结果变化与尚未通过的题目。\n\n"
    print(dict(counts))
    with output.open("x", encoding="utf-8") as f:
        f.write(
            heading
            + "，".join(
                k + " " + str(counts[k])
                for k in ("修复", "退步", "仍未通过", "保持通过")
            )
            + "。\n\n"
            + "\n".join(lines)
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("before", "after", "output"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    render(args.before, args.after, args.output)
