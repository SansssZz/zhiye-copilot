import hashlib
import re
import sqlite3
import threading
import uuid
from pathlib import Path

import kb_parents
from kb_rank import LexicalIndex, fuse, tokens

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS docs(
 name VARCHAR(160) NOT NULL, version INTEGER NOT NULL, digest CHAR(64) NOT NULL,
 scope VARCHAR(12) NOT NULL, active INTEGER NOT NULL, PRIMARY KEY(name,version))""",
    """CREATE TABLE IF NOT EXISTS chunks(
 id CHAR(36) PRIMARY KEY, name VARCHAR(160) NOT NULL, version INTEGER NOT NULL,
 section TEXT, text TEXT, page INTEGER, start INTEGER, end INTEGER,
 FOREIGN KEY(name,version) REFERENCES docs(name,version))""",
    """CREATE TABLE IF NOT EXISTS kb_parent_links(
 child_id CHAR(36) PRIMARY KEY, parent_id CHAR(36) NOT NULL,
 FOREIGN KEY(child_id) REFERENCES chunks(id) ON DELETE CASCADE,
 FOREIGN KEY(parent_id) REFERENCES chunks(id) ON DELETE CASCADE)""",
]


def parse(name, raw):
    if Path(name).suffix.lower() not in {".md", ".txt"}:
        raise ValueError("学习版只读取 Markdown 和文本")
    pages = [raw.decode("utf-8-sig")]
    for page, body in enumerate(pages, 1):
        headings = list(re.finditer(r"(?m)^(#{1,6})[ \t]+(.+)$", body))
        parents = []
        start, title = 0, name
        for h in headings + [None]:
            stop = h.start() if h else len(body)
            while start < stop:
                end = min(start + 350, stop)
                if end < stop:
                    # Prefer complete paragraphs / sentences. Keep exact source offsets.
                    segment = body[start + 235 : end]
                    for pattern in (r"\n\n", r"[。！？]|[.!?](?=\s)|\n", r"\s"):
                        breaks = list(re.finditer(pattern, segment))
                        if breaks:
                            end = start + 235 + breaks[-1].end()
                            break
                text = body[start:end].strip()
                if text:
                    offset = body.index(text, start, end)
                    yield {
                        "section": title,
                        "text": text,
                        "page": page,
                        "start": offset,
                        "end": offset + len(text),
                    }
                if end == stop:
                    break
                start = end - 50
                # Avoid starting in the middle of an English token if possible.
                if (
                    body[start - 1 : start + 1].isascii()
                    and body[start - 1 : start + 1].isalnum()
                ):
                    where = body.find(" ", start, start + 24)
                    if where >= 0:
                        start = where + 1
            if h:
                level = len(h[1])
                while parents and parents[-1][0] >= level:
                    parents.pop()
                parents.append((level, h[2].strip()))
                start, title = h.end(), " / ".join(label for _, label in parents)


class Encoder:
    def __init__(self, path="data/bge"):
        import torch
        from transformers import AutoModel, AutoTokenizer

        torch.set_num_threads(3)
        self.tokenizer = AutoTokenizer.from_pretrained(path, local_files_only=True)
        self.net = AutoModel.from_pretrained(path, local_files_only=True).eval()

    def __call__(self, texts):
        import torch

        with torch.inference_mode():
            inputs = self.tokenizer(
                texts,
                padding=True,
                truncation=True,
                max_length=512,
                return_tensors="pt",
            )
            return torch.nn.functional.normalize(
                self.net(**inputs).last_hidden_state[:, 0], dim=1
            ).numpy()


class Store:
    """Single-process corpus. SQLite is authoritative; each role has a lazy search index."""

    def __init__(self, path, encode=None):
        path = Path(path)
        path.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path / "knowledge.db", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        for sql in SCHEMA:
            self.db.execute(sql)
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS siblings ON kb_parent_links(parent_id)"
        )
        self.lock = threading.RLock()
        self.encode = encode
        self.indexes = {}

    def _clear(self):
        for _, _, client in self.indexes.values():
            if client is not None:
                client.close()
        self.indexes.clear()

    def close(self):
        self._clear()
        self.db.close()

    def put(self, name, raw, scope="public"):
        if scope not in {"public", "admin"}:
            raise ValueError("Unknown scope")
        digest = hashlib.sha256(raw).hexdigest()
        with self.lock:
            old = self.db.execute(
                "SELECT * FROM docs WHERE name=? ORDER BY version DESC LIMIT 1", (name,)
            ).fetchone()
            if (
                old
                and old["active"]
                and (old["digest"], old["scope"]) == (digest, scope)
            ):
                return old["version"]
            version = old["version"] + 1 if old else 1
            rows = [
                dict(c, id=str(uuid.uuid4()), name=name, version=version)
                for c in parse(name, raw)
            ]
            if not 1 <= len(rows) <= 500:
                raise ValueError("文档为空或超过 500 个子块")
            with self.db:
                self.db.execute("UPDATE docs SET active=0 WHERE name=?", (name,))
                self.db.execute(
                    "INSERT INTO docs VALUES(?,?,?,?,1)", (name, version, digest, scope)
                )
                self.db.executemany(
                    "INSERT INTO chunks VALUES(:id,:name,:version,:section,:text,:page,:start,:end)",
                    rows,
                )
                kb_parents.persist(self.db, rows)
            self._clear()
            return version

    def visible(self, user):
        with self.lock:
            return [
                dict(r)
                for r in self.db.execute(
                    "SELECT c.* FROM chunks c JOIN docs d USING(name,version) WHERE active=1 AND (scope='public' OR ?='admin') ORDER BY name,page,start",
                    (user,),
                )
            ]

    def _allowed(self, ids, user, _media=False):
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        return {
            r["id"]: dict(r)
            for r in self.db.execute(
                "SELECT c.* FROM chunks c JOIN docs d USING(name,version) WHERE active=1 AND (scope='public' OR ?='admin') "
                f"AND c.id IN ({marks})",
                (user, *ids),
            )
        }

    def parent_context(self, hits, user):
        with self.lock:
            return kb_parents.fetch(self, hits, user)

    def _prepare(self, user):
        rows = self.visible(user)
        client = None
        if self.encode and rows:
            from qdrant_client import QdrantClient, models

            client = QdrantClient(":memory:")
            for i in range(0, len(rows), 16):
                batch = rows[i : i + 16]
                vecs = self.encode([r["section"] + " " + r["text"] for r in batch])
                if not i:
                    client.create_collection(
                        "kb",
                        vectors_config=models.VectorParams(
                            size=len(vecs[0]), distance=models.Distance.COSINE
                        ),
                    )
                client.upsert(
                    "kb",
                    [
                        models.PointStruct(id=r["id"], vector=v.tolist())
                        for r, v in zip(batch, vecs, strict=True)
                    ],
                )
        return {r["id"]: r for r in rows}, LexicalIndex(rows), client

    def search(self, q, user="member", mode="rerank", k=5):
        with self.lock:
            if user not in self.indexes:
                self.indexes[user] = self._prepare(user)
            rows, lexical, client = self.indexes[user]
            terms = tokens(q)
            sparse = lexical.top(terms, 20)
            dense = {}
            if client and mode != "bm25":
                hits = client.query_points(
                    "kb", query=self.encode([q])[0].tolist(), limit=20
                ).points
                dense = {str(hit.id): hit.score for hit in hits}
            order = fuse(dense, sparse)
            if dense and mode == "rerank":
                query = set(terms)

                def score(i):
                    return dense.get(i, 0) + 0.25 * len(
                        query.intersection(tokens(rows[i]["text"]))
                    ) / max(1, len(query))

                order = sorted(order[:10], key=score, reverse=True)
            return [dict(rows[i]) for i in order[:k]]
