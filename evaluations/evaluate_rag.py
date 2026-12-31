import json
import math
import os
import statistics
import tempfile
import time
from pathlib import Path

from backend.rag.corpus import cases, seed
from backend.rag.kb import Encoder, Store

results = []
for model in ["bge", "m3"]:
    if not Path("data/" + model + "/pytorch_model.bin").exists() and model == "m3":
        continue
    with tempfile.TemporaryDirectory() as folder:
        store = Store(folder, Encoder("data/" + model))
        seed(store)
        for mode in ["bm25", "dense", "hybrid", "rerank", "rewrite"]:
            if model == "m3" and mode == "bm25":
                continue
            if mode in ("rerank", "rewrite") and model == "m3":
                os.environ["KB_RERANK"] = "data/cross"
            else:
                os.environ.pop("KB_RERANK", None)
            scores = []
            for name, _, _, q in cases:
                t = time.perf_counter()
                docs = store.search(q, "member", mode, 5)
                names = [d["section"] for d in docs]
                assert all(d["name"] != "内部演练.md" for d in docs)
                rank = names.index(name) + 1 if name in names else 0
                scores.append(
                    {
                        "question": q,
                        "gold": name,
                        "top": names,
                        "rank": rank,
                        "ms": round(1000 * (time.perf_counter() - t), 2),
                    }
                )
            results.append(
                {
                    "model": model,
                    "mode": mode,
                    "n": len(scores),
                    "top1": sum(r["rank"] == 1 for r in scores) / len(scores),
                    "mrr": round(
                        statistics.mean(
                            1 / r["rank"] if r["rank"] else 0 for r in scores
                        ),
                        4,
                    ),
                    "ndcg": round(
                        statistics.mean(
                            1 / math.log2(1 + r["rank"]) if r["rank"] else 0
                            for r in scores
                        ),
                        4,
                    ),
                    "median_ms": statistics.median(r["ms"] for r in scores),
                    "rows": scores,
                }
            )
            print(model, mode, results[-1]["mrr"], flush=True)
            Path("data/ranking.json").write_text(
                json.dumps(results, ensure_ascii=False)
            )
        store.close()
