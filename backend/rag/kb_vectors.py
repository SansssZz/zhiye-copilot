"""Qdrant payloads for coarse filters. SQL is authoritative for every result."""

import uuid
from collections import defaultdict

from qdrant_client import models as qm

from backend.rag.kb_rank import media_row


def payload(library, row, scope):
    return {"library": library, "scope": scope, "active": True, "media": media_row(row)}


def filters(library, user, media_only):
    match = {"library": library, "active": True}
    if user != "admin":
        match["scope"] = "public"
    if media_only:
        match["media"] = True
    return qm.Filter(
        must=[
            qm.FieldCondition(key=key, match=qm.MatchValue(value=value))
            for key, value in match.items()
        ]
    )


def identity(db, collection):
    """Guard against using one SQL database with two different collections."""
    with db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS kb_identity (slot INTEGER PRIMARY KEY, "
            "collection_name VARCHAR(128) NOT NULL, library CHAR(32) NOT NULL)"
        )
        row = db.execute(
            "SELECT collection_name,library FROM kb_identity WHERE slot=1"
        ).fetchone()
        if row:
            if row[0] != collection:
                raise ValueError("每个知识库需要独立的 SQL 数据库及索引目录")
            return row[1]
        key = uuid.uuid4().hex
        db.execute("INSERT INTO kb_identity VALUES(1,?,?)", (collection, key))
        return key


def reconcile(store):
    """Backfill legacy payloads and repair missing active vectors in pages.

    Only primary keys already authorized by this SQL database are touched.
    Inactive legacy points have no library tag and cannot match search filters.
    """
    cursor = ""
    while True:
        batch = list(
            store.db.execute(
                "SELECT c.id,c.section,d.scope FROM chunks c JOIN docs d USING(name,version) "
                "WHERE d.active=1 AND c.id>? ORDER BY c.id LIMIT 256",
                (cursor,),
            )
        )
        if not batch:
            break
        cursor = batch[-1]["id"]
        hits = store.index.retrieve(
            store.collection,
            ids=[r["id"] for r in batch],
            with_payload=True,
            with_vectors=False,
        )
        found = {str(h.id): h.payload or {} for h in hits}
        updates = defaultdict(list)
        missing = []
        for r in batch:
            key = r["id"]
            if key not in found:
                missing.append(key)
                continue
            expect = payload(store.library, r, r["scope"])
            if any(found[key].get(k) != v for k, v in expect.items()):
                updates[tuple(expect.items())].append(key)
        for attrs, ids in updates.items():
            store.index.set_payload(store.collection, payload=dict(attrs), points=ids)
        if missing:
            marks = ",".join("?" for _ in missing)
            rows = list(
                store.db.execute(
                    "SELECT c.*,d.scope FROM chunks c JOIN docs d USING(name,version) "
                    f"WHERE d.active=1 AND c.id IN ({marks})",
                    tuple(missing),
                )
            )
            for i in range(0, len(rows), 16):
                store._upsert(rows[i : i + 16])
        if len(batch) < 256:
            break
