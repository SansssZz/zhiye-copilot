"""Recheck the six public demo queries after indexing, offline. Stop native app first."""

from pathlib import Path
import argparse
import json
import os
from backend.rag.kb import Encoder, Store

CASES = {
    "tidb": [
        ("TiDB 从哪个版本开始支持断点备份？", "br-checkpoint-backup-"),
        ("如何查看 BACKUP 和 RESTORE 任务？", "sql-statement-show-backups-"),
    ],
    "github": [
        (
            "How do I add people to my organization?",
            "adding-people-to-your-organization-",
        ),
        ("What is an organization?", "about-organizations-"),
    ],
    "gitlab": [
        ("How does general onboarding work?", "general-onboarding-"),
        ("What is the code review process?", "code-review-"),
    ],
}


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    manifest = json.loads(Path("benchmarks/sources.json").read_text())
    encoder = Encoder("data/bge")
    root = Path(os.getenv("KB_PUBLIC_ROOT", "data/reference-bge"))
    server = os.getenv("KB_QDRANT_URL")
    result = {
        "scope": "Demo query smoke check, not holdout QA",
        "backend": "server" if server else "local",
        "collections": {},
    }
    for library, cases in CASES.items():
        expected = {r["name"]: r["sha256"] for r in manifest if r["library"] == library}
        if not (root / library / "kb.db").is_file():
            raise SystemExit("Run python open_corpus.py index first")
        store = Store(
            root / library, encoder, collection=library + "_bge", qdrant_url=server
        )
        try:
            actual = {
                r["name"]: r["digest"]
                for r in store.db.execute("SELECT name,digest FROM docs WHERE active=1")
            }
            if expected != actual:
                raise ValueError(f"Unexpected source lock for {library}")
            items = []
            for q, prefix in cases:
                rows = store.search(q, "member", "rerank", 5)
                top = [r["name"] for r in rows]
                if not rows or not set(top) <= set(expected):
                    raise ValueError(library)
                rank = next(
                    (i + 1 for i, title in enumerate(top) if title.startswith(prefix)),
                    None,
                )
                items.append(dict(q=q, target_prefix=prefix, rank=rank, top=top))
            result["collections"][library] = {
                "documents": len(actual),
                "chunks": len(store.visible("member")),
                "queries": items,
            }
        finally:
            store.close()
    report = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(report)
    print(
        {k: [i["rank"] for i in v["queries"]] for k, v in result["collections"].items()}
    )


if __name__ == "__main__":
    run()
