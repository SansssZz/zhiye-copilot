import hashlib
import logging
import os
import re
import subprocess
import threading
import uuid
from functools import wraps
from io import BytesIO
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client import models as qm

from backend.database.database import connect
from backend.rag import kb_parents
from backend.rag.kb_rank import LexicalIndex, fuse, media_row, tokens
from backend.rag.kb_vectors import filters, identity, payload, reconcile


def recognize(raw):
    engine = Path("data/tools/recognize")
    if not engine.is_file():
        raise ValueError("OCR 工具未编译，请运行 ./experiments/build-ocr.command")
    try:
        out = subprocess.run(
            [str(engine)], input=raw, capture_output=True, timeout=60, check=True
        )
    except subprocess.SubprocessError as exc:
        raise ValueError("本机 OCR 失败，检查图片格式或尺寸") from exc
    return out.stdout.decode().strip()


def parse(name, raw):
    suffix = Path(name).suffix.lower()
    if suffix == ".xlsx":
        from backend.rag.rag_ingest import spreadsheet

        yield from spreadsheet(raw)
        return
    if suffix == ".pdf":
        import pymupdf

        with pymupdf.open(stream=raw, filetype="pdf") as pdf:
            if len(pdf) > 150:
                raise ValueError("PDF 最多 150 页")
            pages = []
            scanned = 0
            for page in pdf:
                body = page.get_text()
                if (
                    not body.strip()
                    and page.get_images()
                    and Path("data/tools/recognize").exists()
                ):
                    scanned += 1
                    if scanned > 10:
                        raise ValueError("单次最多识别 10 页扫描件")
                    scale = min(2, 2400 / max(page.rect.width, page.rect.height))
                    body = recognize(
                        page.get_pixmap(matrix=pymupdf.Matrix(scale, scale)).tobytes(
                            "png"
                        )
                    )
                pages.append(body)
        if not any(t.strip() for t in pages):
            raise ValueError("扫描件需要先做 OCR")
    elif suffix in (".png", ".jpg", ".jpeg"):
        pages = [recognize(raw)]
    elif suffix == ".docx":
        from zipfile import ZipFile

        with ZipFile(BytesIO(raw)) as z:
            if sum(x.file_size for x in z.infolist()) > 30000000:
                raise ValueError("DOCX 展开后过大")
        from docx import Document

        doc = Document(BytesIO(raw))
        pages = [
            "\n".join(
                [p.text for p in doc.paragraphs]
                + [
                    " | ".join(c.text for c in r.cells)
                    for t in doc.tables
                    for r in t.rows
                ]
            )
        ]
    elif suffix in (".md", ".txt"):
        pages = [raw.decode("utf-8-sig")]
    else:
        raise ValueError("支持 Markdown、TXT、DOCX、PDF、XLSX、PNG、JPG")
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


def _serialized(fn):
    @wraps(fn)
    def wrapped(self, *args, **kwargs):
        with self._writers:
            return fn(self, *args, **kwargs)

    return wrapped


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
    def __init__(
        self, path, encode, mysql_root=None, *, collection="kb", qdrant_url=None
    ):
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", collection)
            or collection == "notes"
        ):
            raise ValueError("不支持的知识库集合名")
        self.collection = collection
        self._writers = threading.RLock()
        self._access = threading.RLock()
        path = Path(path)
        path.mkdir(exist_ok=True, parents=True)
        self.media = path / "media"
        self.media.mkdir(exist_ok=True)
        self.db = connect(path, mysql_root)
        self.backend = "MySQL" if mysql_root else "SQLite"
        self.encode = encode
        self.prepared = {}
        self.revision = 0
        self.index = None
        try:
            self.library = identity(self.db, collection)
            if encode is None:
                if qdrant_url:
                    raise ValueError("离线模式不连接外部索引")
                kb_parents.backfill(self.db)
                return
            self.index = (
                QdrantClient(url=qdrant_url, timeout=15)
                if qdrant_url
                else QdrantClient(path=str(path / "vectors"))
            )
            size = len(encode(["测试"])[0])
            if not self.index.collection_exists(collection):
                self.index.create_collection(
                    collection,
                    vectors_config=qm.VectorParams(
                        size=size, distance=qm.Distance.COSINE
                    ),
                )
            elif (
                self.index.get_collection(collection).config.params.vectors.size != size
            ):
                raise ValueError("向量维数不匹配，请为当前模型使用独立索引")
            if qdrant_url:
                for field in ("library", "scope", "active", "media"):
                    kind = (
                        qm.PayloadSchemaType.BOOL
                        if field in ("active", "media")
                        else qm.PayloadSchemaType.KEYWORD
                    )
                    self.index.create_payload_index(
                        collection, field_name=field, field_schema=kind
                    )
            reconcile(self)
            kb_parents.backfill(self.db)
        except Exception:
            self.close()
            raise

    def close(self):
        if self.index is not None:
            self.index.close()
        self.db.close()

    @_serialized
    def put(self, name, raw, scope="public"):
        digest = hashlib.sha256(raw).hexdigest()
        last = self.db.execute(
            "SELECT * FROM docs WHERE name=? ORDER BY version DESC LIMIT 1", (name,)
        ).fetchone()
        if (
            last
            and last["active"]
            and (digest, scope) == (last["digest"], last["scope"])
        ):
            return last["version"]
        version = last["version"] + 1 if last else 1
        if Path(name).suffix.lower() in (".pdf", ".jpg", ".jpeg", ".png"):
            import json

            from backend.rag.media import parse_media

            chunks = list(parse_media(raw, recognize))
            if not chunks or len(chunks) > 500:
                raise ValueError("未获取图文或超出 500 块")
            # A unique section per source region survives version restoration.
            metadata = {}
            for i, item in enumerate(chunks):
                key = item["section"] + " · " + str(i + 1)
                item["section"] = key
                metadata[key] = {"bbox": item.pop("bbox"), "cells": item.pop("cells")}
            (self.media / digest).write_bytes(raw)
            (self.media / (digest + ".json")).write_text(
                json.dumps(metadata, ensure_ascii=False)
            )
            return self.publish(name, version, digest, scope, chunks)
        return self.publish(name, version, digest, scope, parse(name, raw))

    @_serialized
    def restore(self, name, source):
        meta = self.db.execute(
            "SELECT digest,scope FROM docs WHERE name=? AND version=?", (name, source)
        ).fetchone()
        if not meta:
            raise KeyError(name)
        version = (
            self.db.execute(
                "SELECT MAX(version) FROM docs WHERE name=?", (name,)
            ).fetchone()[0]
            + 1
        )
        chunks = self.db.execute(
            "SELECT * FROM chunks WHERE name=? AND version=? ORDER BY page,start",
            (name, source),
        )
        return self.publish(name, version, meta["digest"], meta["scope"], chunks)

    def _upsert(self, batch, scope=None):
        if self.index is None:
            return
        texts = [r["section"] + " " + r["text"] for r in batch]
        vectors = self.encode(texts)
        points = [
            qm.PointStruct(
                id=r["id"],
                vector=v.tolist(),
                payload=payload(
                    self.library, r, scope if scope is not None else r["scope"]
                ),
            )
            for r, v in zip(batch, vectors, strict=True)
        ]
        with self._access:
            self.index.upsert(self.collection, points, wait=True)

    def _retire(self, ids):
        if ids and self.index is not None:
            try:
                self.index.set_payload(
                    self.collection, payload={"active": False}, points=ids
                )
            except Exception:
                # SQL already rejects these IDs. Never roll back a committed version.
                logging.getLogger(__name__).warning(
                    "未清理旧版向量，查询仍将按 SQL 复核", exc_info=True
                )

    def _active_ids(self, name):
        return [
            r[0]
            for r in self.db.execute(
                "SELECT c.id FROM chunks c JOIN docs d USING(name,version) WHERE d.active=1 AND c.name=?",
                (name,),
            )
        ]

    @_serialized
    def publish(self, name, version, digest, scope, chunks):
        if scope not in ("public", "admin"):
            raise ValueError("文档权限仅支持 public 或 admin")
        rows = []
        for c in chunks:
            if len(rows) >= 500:
                raise ValueError("超过 500 个片段")
            rows.append(dict(c, id=str(uuid.uuid4()), name=name, version=version))
        if not rows or len(rows) > 500:
            raise ValueError("文档为空或超过 500 个片段")
        # Vectors are staged before SQL activation. Readers re-check every id.
        try:
            for i in range(0, len(rows), 16):
                self._upsert(rows[i : i + 16], scope)
            with self._access:
                old = self._active_ids(name)
                with self.db:
                    self.db.execute("UPDATE docs SET active=0 WHERE name=?", (name,))
                    self.db.execute(
                        "INSERT INTO docs VALUES(?,?,?,?,1)",
                        (name, version, digest, scope),
                    )
                    self.db.executemany(
                        "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
                        [
                            tuple(
                                row[k]
                                for k in (
                                    "id",
                                    "name",
                                    "version",
                                    "section",
                                    "text",
                                    "page",
                                    "start",
                                    "end",
                                )
                            )
                            for row in rows
                        ],
                    )
                    kb_parents.persist(self.db, rows)
                self.prepared.clear()
                self.revision += 1
                self._retire(old)
        except Exception:
            with self._access:
                self._retire([r["id"] for r in rows])
            raise
        return version

    @_serialized
    def delete(self, name):
        from contextlib import nullcontext

        # Match publish/search ordering. Never hold a DB connection waiting for the index.
        with self._access:
            old = self._active_ids(name)
            nested_mysql = self.backend == "MySQL" and self.db.in_transaction
            with nullcontext() if nested_mysql else self.db:
                self.db.execute("UPDATE docs SET active=0 WHERE name=?", (name,))
            self.prepared.clear()
            self.revision += 1
            self._retire(old)

    def visible(self, user):
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT c.* FROM chunks c JOIN docs d USING(name,version) WHERE active=1 AND (scope='public' OR ?='admin') ORDER BY name,page,start",
                (user,),
            )
        ]

    def _allowed(self, ids, user, media_only):
        """SQL check after recall, including cache hits and unpublished uploads."""
        if not ids:
            return {}
        placeholders = ",".join("?" for _ in ids)
        rows = self.db.execute(
            "SELECT c.* FROM chunks c JOIN docs d USING(name,version) WHERE d.active=1 "
            f"AND (d.scope='public' OR ?='admin') AND c.id IN ({placeholders})",
            (user, *ids),
        )
        return {
            row["id"]: dict(row) for row in rows if not media_only or media_row(row)
        }

    @_serialized
    def parent_context(self, hits, user):
        return kb_parents.fetch(self, hits, user)

    @_serialized
    def expand_context(self, hits, user):
        """Bounded local parent window. Recheck visibility, never join two versions."""
        result = {}
        for row in hits:
            ids = [row["id"]]
            if row["name"].lower().endswith((".md", ".txt", ".docx")):
                siblings = self.db.execute(
                    "SELECT id,start,end FROM chunks WHERE name=? AND version=? AND page=? AND section=? "
                    "AND start<? AND end>? ORDER BY start LIMIT 5",
                    (
                        row["name"],
                        row["version"],
                        row["page"],
                        row["section"],
                        row["end"] + 51,
                        row["start"] - 51,
                    ),
                )
                ids.extend(
                    s["id"]
                    for s in siblings
                    if s["start"] < row["end"] and s["end"] > row["start"]
                )
            allowed = self._allowed(ids, user, False)
            if row["id"] not in allowed:
                continue
            for key in ids:
                if key in allowed:
                    result[key] = allowed[key]
        return list(result.values())

    def _lexical(self, user, media_only, terms, budget):
        key = ("admin" if user == "admin" else "public", media_only)
        if key not in self.prepared:
            rows = self.visible(user)
            self.prepared[key] = LexicalIndex(
                row for row in rows if not media_only or media_row(row)
            )
        return self.prepared[key].top(terms, budget)

    def _dense(self, user, media_only, vec, budget):
        scores = {}
        for page in range(3):
            points = self.index.query_points(
                self.collection,
                query=vec.tolist(),
                query_filter=filters(self.library, user, media_only),
                limit=budget,
                offset=page * budget,
                with_payload=False,
                with_vectors=False,
            ).points
            valid = self._allowed([str(p.id) for p in points], user, media_only)
            for p in points:
                ident = str(p.id)
                if ident in valid:
                    scores[ident] = p.score
                    if len(scores) >= budget:
                        return scores
            if len(points) < budget:
                break
        return scores

    def search(self, q, user, mode="hybrid", k=5, vector=None, media_only=False):
        if k <= 0:
            return []
        if mode == "rewrite" or (mode == "rerank" and os.getenv("KB_REWRITE") == "1"):
            from backend.rag.retrieval import rewrite

            q = rewrite(q)
            vector = None
            mode = "rerank"
        if self.encode is None:
            mode = "bm25"
        terms = tokens(q)
        # Candidate width is independent of total corpus size.
        budget = max(20, min(k, 100))
        if mode != "bm25" and vector is None:
            vector = self.encode([q])[0]
        with self._access:
            dense = (
                {} if mode == "bm25" else self._dense(user, media_only, vector, budget)
            )
            lexical = (
                []
                if mode == "dense"
                else self._lexical(user, media_only, terms, budget)
            )
            ids = fuse(dense, lexical)
            rows = self._allowed(ids, user, media_only)
            order = [ident for ident in ids if ident in rows]
        if mode == "rerank" and order:
            pool = order[:10]
            if os.getenv("KB_RERANK"):
                from backend.rag.retrieval import rerank

                scores = rerank(q, [rows[i] for i in pool])
            else:
                query_terms = set(terms)
                scores = [
                    dense.get(i, 0.0)
                    + 0.25
                    * len(query_terms.intersection(tokens(rows[i]["text"])))
                    / max(1, len(query_terms))
                    for i in pool
                ]
            order = [pool[j] for j in np.argsort(-np.asarray(scores), kind="stable")]
        with self._access:
            visible = self._allowed(order[:k], user, media_only)
            return [
                dict(visible[i], similarity=round(float(dense.get(i, 0.0)), 4))
                for i in order[:k]
                if i in visible
            ]
