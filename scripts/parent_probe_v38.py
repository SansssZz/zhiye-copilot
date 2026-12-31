"""Isolate context restoration from retrieval ranking. Feed every child as a hit."""

import json
import sys
import tempfile
from contextlib import closing
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(Path(sys.argv[1]).resolve()), str(root)]
from backend.rag.kb import Store


def probe(target):
    rows = []
    with (
        tempfile.TemporaryDirectory() as tmp,
        closing(Store(tmp, lambda x: np.ones((len(x), 4), dtype=np.float32))) as store,
    ):
        for line in (root / "benchmarks/v38/documents.jsonl").read_text().splitlines():
            d = json.loads(line)
            text = d["text"]
            if len(text) <= 700:
                continue
            # same heading name repeated on purpose
            raw = f"# 规则\n{text}\n# 规则\n不同小节，不能拼入。"
            store.put(d["name"], raw.encode())
            children = [
                x
                for x in store.visible("member")
                if x["name"] == d["name"] and x["start"] <= len(text) + 5
            ]
            for child in children:
                docs = getattr(store, "parent_context", store.expand_context)(
                    [child], "member"
                )
                rows.append(
                    dict(
                        group=d["group"],
                        offset=child["start"],
                        length=len(text),
                        boundaries=all(doc["text"] in text for doc in docs),
                        complete=all(
                            any(doc["start"] <= i < doc["end"] for doc in docs)
                            for i in range(raw.index(text), raw.index(text) + len(text))
                            if not raw[i].isspace()
                        ),
                        exact_single=any(doc["text"] == text for doc in docs),
                    )
                )
    counts = {
        k: sum(row[k] for row in rows)
        for k in ("complete", "boundaries", "exact_single")
    }
    print(len(rows), counts)
    with target.open("x") as f:
        json.dump(dict(n=len(rows), **counts, rows=rows), f, indent=2)


if __name__ == "__main__":
    probe(Path(sys.argv[2]))
