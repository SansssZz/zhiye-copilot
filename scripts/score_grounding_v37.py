"""Score recorded probe runs without an LLM. Quote checks require verbatim evidence."""
import json
import sys
from pathlib import Path


def score(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    good = [row for row in rows if row["expected"]]
    abstain = [row for row in rows if not row["expected"]]
    quotes = []
    for row in rows:
        result = row["result"]
        docs = {(d["id"], d["version"]): d["text"] for d in result["docs"]}
        for part in result["parts"]:
            claims = part.get("claims", [])
            if result["mode"] == "grounded" and part["status"] == "ok":
                assert claims and {x["source_id"] for x in claims} == set(part["sources"])
                assert part["answer"].strip() == "\n".join(x["quote"] for x in claims)
            for c in claims:
                quotes.append(bool(c["quote"]) and c["quote"] in docs.get(
                    (c["source_id"], c["version"]), ""
                ))
    return {
        "pass": [sum(x["passed"] for x in rows), len(rows)],
        "raw_top5": [sum(x["raw_hit5"] for x in good), len(good)],
        "answer_and_source": [sum(x["passed"] for x in good), len(good)],
        "exact_source_set": [sum(x["exact_sources"] for x in good), len(good)],
        "expected_refusal": [sum(x["passed"] for x in abstain), len(abstain)],
        "verbatim_claims": [sum(quotes), len(quotes)] if quotes else None,
        "failures": [x["q"] for x in rows if not x["passed"]],
    }


if __name__ == "__main__":
    print(json.dumps(score(Path(sys.argv[1])), ensure_ascii=False, indent=2))
