"""SQL parent/child map: same source version, page and section. No duplicate vectors."""

from collections import defaultdict
from itertools import pairwise

MAX_PARENT = 1400
MAX_CHILDREN = 8
TEXT = (".md", ".txt", ".docx")


def compatible(left, right, origin):
    if not right["name"].lower().endswith(TEXT):
        return False
    if any(left[k] != right[k] for k in ("name", "version", "section", "page")):
        return False
    n = left["end"] - right["start"]
    # Only proven overlaps, never infer missing text or merge repeated headings.
    return (
        0 < n < len(right["text"])
        and right["end"] - origin <= MAX_PARENT
        and left["text"][-n:] == right["text"][:n]
        and all(r["end"] - r["start"] == len(r["text"]) for r in (left, right))
    )


def groups(rows):
    batch = []
    for row in sorted(rows, key=lambda d: (d["page"], d["start"], d["end"])):
        if batch and (
            len(batch) >= MAX_CHILDREN
            or not compatible(batch[-1], row, batch[0]["start"])
        ):
            yield batch
            batch = []
        batch.append(row)
    if batch:
        yield batch


def persist(db, rows):
    # First child is the anchor for existing citation FKs. Persist the relationship,
    # materialize the text only after checking access, with no duplicate SQL text.
    links = [(r["id"], group[0]["id"]) for group in groups(rows) for r in group]
    if links:
        db.executemany(
            "INSERT INTO kb_parent_links(child_id,parent_id) VALUES(?,?)", links
        )


def backfill(db):
    pending = list(
        db.execute(
            "SELECT DISTINCT c.name,c.version FROM chunks c JOIN docs d USING(name,version) "
            "LEFT JOIN kb_parent_links l ON c.id=l.child_id WHERE d.active=1 AND l.child_id IS NULL"
        )
    )
    for name, version in [(d["name"], d["version"]) for d in pending]:
        with db:
            rows = list(
                db.execute(
                    "SELECT * FROM chunks WHERE name=? AND version=?", (name, version)
                )
            )
            db.execute(
                "DELETE FROM kb_parent_links WHERE child_id IN "
                "(SELECT id FROM chunks WHERE name=? AND version=?)",
                (name, version),
            )
            persist(db, rows)


def fetch(store, hits, user):
    keys = list(dict.fromkeys(h["id"] for h in hits))
    if not keys:
        return []
    allowed = store._allowed(keys, user, False)
    if not allowed:
        return []
    # Query only siblings of permitted hits. Validate every member again on SQL.
    placeholders = ",".join("?" for _ in allowed)
    data = store.db.execute(
        "SELECT a.child_id AS hit,a.parent_id AS anchor,c.* FROM kb_parent_links a "
        "JOIN kb_parent_links b ON a.parent_id=b.parent_id JOIN chunks c ON c.id=b.child_id "
        "JOIN docs d ON c.name=d.name AND c.version=d.version "
        f"WHERE a.child_id IN ({placeholders}) AND d.active=1 AND (d.scope='public' OR ?='admin') "
        "ORDER BY c.start,c.end",
        (*allowed, user),
    )
    siblings = defaultdict(list)
    for row in data:
        siblings[row["hit"]].append(row)
    result = {}
    for key in keys:
        rows = siblings[key]
        if not rows or key not in {r["id"] for r in rows}:
            continue
        first = rows[0]
        if first["id"] != first["anchor"] or first["id"] in result:
            continue
        if len(rows) > MAX_CHILDREN or any(
            not compatible(a, b, first["start"]) for a, b in pairwise(rows)
        ):
            continue
        doc = {k: first[k] for k in allowed[key]}
        if len(rows) > 1:
            doc.update(
                parent_id=first["id"], child_ids=[r["id"] for r in rows], hit_id=key
            )
            for row in rows[1:]:
                doc["text"] += row["text"][doc["end"] - row["start"] :]
                doc["end"] = row["end"]
        result[first["id"]] = doc
    return list(result.values())
