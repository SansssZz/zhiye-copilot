"""V29. Evaluate first-stage routing on AI-authored scenarios, not completed tasks."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from backend.business import office

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "benchmarks/intent.jsonl"
LABELS = sorted([*office.skills, "other"])


def validate(rows):
    # Group IDs and exact duplicates are mechanical checks. Semantic overlap
    # between cases still needs a human review before calling this a blind test.
    if Counter(item["split"] for item in rows) != {"dev": 56, "holdout": 24}:
        raise ValueError("Expected 56 development and 24 holdout candidates")
    by_group = {}
    ids = set()
    seen = set()
    for item in rows:
        label = item["expected"]
        normalized = re.sub(r"\W+", "", item["query"].casefold())
        if not normalized or normalized in seen or item["id"] in ids:
            raise ValueError("Empty or duplicate intent sample")
        seen.add(normalized)
        ids.add(item["id"])
        if label not in LABELS or item["language"] not in {"zh", "en"}:
            raise ValueError("Unknown label or language")
        if by_group.setdefault(item["group"], item["split"]) != item["split"]:
            raise ValueError("Intent group crossed the split boundary")


def score(results, field):
    actual = Counter(row[field] for row in results)
    counts = Counter(row["expected"] for row in results)
    correct = Counter(
        row["expected"] for row in results if row["expected"] == row[field]
    )
    labels = sorted(counts.keys() | actual.keys())
    f1 = {
        label: 2 * correct[label] / (counts[label] + actual[label]) for label in labels
    }
    return {
        "n": len(results),
        "correct": sum(correct.values()),
        "accuracy": round(sum(correct.values()) / len(results), 4),
        "macro_f1": round(sum(f1.values()) / len(labels), 4),
        "f1_by_label": {k: round(v, 4) for k, v in f1.items()},
        "confusion": [
            {"expected": a, "predicted": b, "n": n}
            for (a, b), n in sorted(
                Counter(
                    (row["expected"], row[field])
                    for row in results
                    if row["expected"] != row[field]
                ).items()
            )
        ],
    }


def evaluate(rows, encode):
    data = []
    state = SimpleNamespace()
    for row in rows:
        q = row["query"]
        direct = office.select(q, None, state)
        label, via = office.select(q, encode, state) or ("other", "no match")
        data.append(
            {
                **row,
                "rules": direct[0] if direct else "other",
                "predicted": label,
                "via": via,
            }
        )
    return {
        "rules_only": score(data, "rules"),
        "rules_and_bge": score(data, "predicted"),
        "language": {
            lang: score([row for row in data if row["language"] == lang], "predicted")
            for lang in sorted({row["language"] for row in data})
        },
        "cases": data,
    }


def fingerprint(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        choices=["dev", "holdout"],
        default="dev",
        help="Only run holdout on a frozen release.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Write JSON. Without this option no results are saved.",
    )
    args = parser.parse_args()
    rows = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]
    validate(rows)
    from backend.rag.kb import Encoder

    model = ROOT / "data/bge"
    encoder = Encoder(str(model))
    report = {
        "scope": "V40 office.select only. Other = no office skill. No dispatch, model fallback, permissions or task execution.",
        "split": args.split,
        "origin": "AI-authored scenarios. Holdout candidates are from the same author, not independently annotated.",
        "model": "BAAI/bge-small-zh-v1.5 (local weights)",
        "sha256": {
            f.name: fingerprint(f)
            for f in [
                CASES,
                ROOT / "backend/business/office.py",
                ROOT / "backend/business/office_forms.py",
                ROOT / "backend/business/office_intent.py",
                ROOT / "backend/business/skills.json",
                model / "model.safetensors",
            ]
        },
        **evaluate([r for r in rows if r["split"] == args.split], encoder),
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    for name in ["rules_only", "rules_and_bge"]:
        s = report[name]
        print(
            f"{args.split} {name} {s['correct']}/{s['n']}, accuracy {s['accuracy']:.2%}, macro F1 {s['macro_f1']:.4f}"
        )


if __name__ == "__main__":
    main()
