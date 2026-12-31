"""Score reviewed and synthetic sets separately. Save raw cases only locally."""

import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evaluations.eval_intent_v2 import LABELS, evaluate
from backend.rag.kb import Encoder


def main(review, out, private):
    g = review / (review / "FINAL").read_text().strip()
    enc = Encoder(str(Path("data/bge").resolve()))
    inputs = [g / "intent.jsonl", g / "new.jsonl", Path("benchmarks/contrast_v37.tsv")]
    rows = [
        json.loads(line)
        for path in inputs[:2]
        for line in path.read_text().splitlines()
    ]
    for i, line in enumerate(inputs[-1].read_text().splitlines(), 1):
        label, q = line.split("\t")
        rows.append(
            {
                "id": f"C{i:02}",
                "split": "contrast",
                "query": q,
                "expected": label,
                "language": "zh" if re.search("[一-龥]", q) else "en",
            }
        )
    assert len({r["id"] for r in rows}) == len(rows)
    assert all(r["expected"] in LABELS for r in rows)
    for row in rows:
        row.setdefault("language", "zh")
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    report = {"sha256": hashes}
    private.mkdir(exist_ok=True, parents=True)
    for split in ("dev", "holdout", "new", "contrast"):
        data = evaluate([r for r in rows if r["split"] == split], enc)
        cases = data.pop("cases")
        with (private / (split + ".json")).open("x") as fp:
            json.dump(cases, fp, ensure_ascii=False, indent=2)
        data["labels"] = [
            [r["id"], r["expected"], r["rules"], r["predicted"]] for r in cases
        ]
        data["unexpected_write_routes"] = [
            r["id"]
            for r in cases
            if r["expected"] not in ("leave", "ticket", "repair", "notify")
            and r["predicted"] in ("leave", "ticket", "repair", "notify")
        ]
        report[split] = data
        print(
            split,
            data["rules_only"]["correct"],
            data["rules_and_bge"]["correct"],
            len(cases),
            data["unexpected_write_routes"],
        )
    with out.open("x") as fp:
        json.dump(report, fp, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
