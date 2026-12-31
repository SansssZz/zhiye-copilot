"""Frozen WixQA ExpertWritten retrieval baseline. No network or application database."""

import hashlib
import json
import math
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from statistics import mean

from open_corpus import CACHE, WIX

REVISION = "d662dc42479c14e202eccd832f8c4b66a035c4cc"
CHECKSUMS = {
    "wix_kb_corpus.jsonl": "46b852c60b85fb1828e7c6118bb56ba796eba99120a6b69c6b984c06e1c5e1fe",
    "test.jsonl": "a1bb6888a8394f980bc88f0d09b873fcd283ff4c9782600bc203f8103c2f1bad",
}
ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "versions/v2/wix-expert.json"
STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "but",
    "by",
    "can",
    "could",
    "did",
    "do",
    "does",
    "for",
    "from",
    "have",
    "how",
    "i",
    "if",
    "in",
    "is",
    "it",
    "me",
    "my",
    "of",
    "on",
    "or",
    "should",
    "that",
    "the",
    "this",
    "to",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "with",
    "would",
    "you",
    "your",
}


def read_rows(filename):
    path = ROOT / CACHE / filename
    with path.open("rb") as fp:
        if hashlib.file_digest(fp, "sha256").hexdigest() != CHECKSUMS[filename]:
            raise ValueError(f"Checksum mismatch for {filename}")
        fp.seek(0)
        for line in fp:
            yield json.loads(line)


def build_index(db):
    db.execute(
        "CREATE VIRTUAL TABLE docs USING fts5(title, contents, tokenize='porter unicode61')"
    )
    ids = set()
    ordered = []
    with db:
        for row in read_rows("wix_kb_corpus.jsonl"):
            ident = row["id"]
            if not ident or ident in ids or not row["contents"].strip():
                raise ValueError("Duplicate document ID or incomplete document")
            ids.add(ident)
            ordered.append(ident)
            db.execute(
                "INSERT INTO docs(rowid,title,contents) VALUES(?,?,?)",
                (len(ordered), row["title"], row["contents"]),
            )
    if len(ids) != 6221 or db.execute("SELECT count(*) FROM docs").fetchone()[0] != len(
        ids
    ):
        raise ValueError("Expected the full 6,221-document corpus")
    return ordered


def retrieve(db, ordered, question):
    # Inputs are only the question and article index. No reference answers or IDs
    # are used in token selection. Quoting prevents terms being parsed as operators.
    terms = list(dict.fromkeys(re.findall("[a-z0-9]+", question.lower())))
    if not terms:
        return []
    tokens = [word for word in terms if word not in STOP] or terms
    expression = " OR ".join(f'"{word}"' for word in tokens)
    hits = db.execute(
        "SELECT rowid FROM docs WHERE docs MATCH ? ORDER BY bm25(docs,2.0,1.0),rowid LIMIT 5",
        (expression,),
    )
    return [ordered[r[0] - 1] for r in hits]


def metrics(results):
    n = len(results)
    if n == 0:
        return {"n": 0}
    times = sorted(row["ms"] for row in results)
    hit1 = sum(row["rank"] == 1 for row in results)
    complete = sum(row["found"] == row["expected"] for row in results)
    return {
        "n": n,
        "hit1_count": hit1,
        "hit_at_1": round(hit1 / n, 6),
        "recall_at_5": round(
            mean(row["found"] / row["expected"] for row in results), 6
        ),
        "full_evidence_count": complete,
        "full_evidence_at_5": round(complete / n, 6),
        "mrr_at_5": round(
            mean(1 / row["rank"] if row["rank"] else 0 for row in results), 6
        ),
        "p95_query_ms": round(times[math.ceil(0.95 * n) - 1], 3),
    }


def main():
    if WIX != REVISION:
        raise ValueError("Update WixQA release and file digests together")
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("PRAGMA temp_store=MEMORY")
        ordered = build_index(db)
        ids = set(ordered)
        cases = [
            (row["question"], set(row["article_ids"]))
            for row in read_rows("test.jsonl")
        ]
        if len(cases) != 200 or len({q for q, _ in cases}) != 200:
            raise ValueError("Expected 200 distinct expert questions")
        if any(not q.strip() or not gold for q, gold in cases):
            raise ValueError("Empty query or empty evidence set")
        missing = sum(len(gold - ids) for _, gold in cases)
        if missing:
            raise ValueError(
                f"Missing {missing} references from corpus, refusing partial evaluation"
            )
        results = []
        for question, gold in cases:
            start = time.perf_counter()
            hits = retrieve(db, ordered, question)
            ms = (time.perf_counter() - start) * 1000
            rank = next((n for n, key in enumerate(hits, 1) if key in gold), 0)
            results.append(
                {
                    "rank": rank,
                    "found": len(gold.intersection(hits)),
                    "expected": len(gold),
                    "ms": ms,
                }
            )
    report = {
        "source": "Wix.com AI Research — WixQA, ExpertWritten test",
        "url": "https://huggingface.co/datasets/Wix/WixQA",
        "revision": REVISION,
        "sha256": CHECKSUMS,
        "engine": f"SQLite {sqlite3.sqlite_version} FTS5 in-memory, Porter, BM25 title:2 contents:1, rowid tie-break",
        "scope": "Article retrieval only. English question tokens, no answers or LLM. Recall@5 averaged over questions; MRR@5 uses first relevant article. Nearest-rank query P95 excludes index build.",
        "docs": len(ordered),
        "missing_references": missing,
        "all": metrics(results),
        "single_source": metrics([r for r in results if r["expected"] == 1]),
        "multi_source": metrics([r for r in results if r["expected"] > 1]),
    }
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    OUTPUT.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(report["all"])


if __name__ == "__main__":
    main()
