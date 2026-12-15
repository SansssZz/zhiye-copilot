import hashlib
import os
import re
import subprocess
import uuid
from io import BytesIO
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client import models as qm
from rank_bm25 import BM25Okapi

from database import connect


def recognize(raw):
    engine = Path("data/tools/recognize")
    if not engine.is_file():
        raise ValueError("OCR 工具未编译，请运行 ./build-ocr.command")
    try:
        out = subprocess.run(
            [str(engine)], input=raw, capture_output=True, timeout=60, check=True
        )
    except subprocess.SubprocessError as exc:
        raise ValueError("本机 OCR 失败，检查图片格式或尺寸") from exc
    return out.stdout.decode().strip()


def parse(name, raw):
    suffix = Path(name).suffix.lower()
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
        raise ValueError("仅支持 Markdown、TXT、DOCX、PDF")
    for page, body in enumerate(pages, 1):
        headings = list(re.finditer(r"(?m)^#{1,3}[ \t]+(.+)$", body))
        start, title = 0, name
        for h in headings + [None]:
            stop = h.start() if h else len(body)
            while start < stop:
                end = min(start + 350, stop)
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
            if h:
                start, title = h.end(), h[1].strip()


def tokens(text):
    s = re.sub(r"[^一-龥a-z0-9]", "", text.lower())
    return list(s) + [s[i : i + 2] for i in range(len(s) - 1)]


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
    def __init__(self, path, encode, mysql_root=None):
        path = Path(path)
        path.mkdir(exist_ok=True, parents=True)
        self.media = path / "media"
        self.media.mkdir(exist_ok=True)
        self.db = connect(path, mysql_root)
        self.backend = "MySQL" if mysql_root else "SQLite"
        self.index = QdrantClient(path=str(path / "vectors"))
        self.encode = encode
        self.prepared = {}
        self.revision = 0
        if not self.index.collection_exists("kb"):
            self.index.create_collection(
                "kb",
                vectors_config=qm.VectorParams(
                    size=len(encode(["测试"])[0]), distance=qm.Distance.COSINE
                ),
            )

    def close(self):
        self.index.close()
        self.db.close()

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

            from media import parse_media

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

    def publish(self, name, version, digest, scope, chunks):
        rows = []
        for c in chunks:
            if len(rows) >= 500:
                raise ValueError("超过 500 个片段")
            rows.append(dict(c, id=str(uuid.uuid4()), name=name, version=version))
        if not rows or len(rows) > 500:
            raise ValueError("文档为空或超过 500 个片段")
        # SQLite is the visibility boundary. A partial vector upload is never searchable.
        try:
            for i in range(0, len(rows), 16):
                batch = rows[i : i + 16]
                vectors = self.encode([r["section"] + " " + r["text"] for r in batch])
                self.index.upsert(
                    "kb",
                    [
                        qm.PointStruct(id=r["id"], vector=v.tolist())
                        for r, v in zip(batch, vectors, strict=True)
                    ],
                )
            with self.db:
                self.delete(name)
                self.db.execute(
                    "INSERT INTO docs VALUES(?,?,?,?,1)", (name, version, digest, scope)
                )
                self.db.executemany(
                    "INSERT INTO chunks VALUES(?,?,?,?,?,?,?,?)",
                    [
                        tuple(
                            row[key]
                            for key in (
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
        except Exception:
            self.index.delete("kb", [r["id"] for r in rows])
            raise
        return version

    def delete(self, name):
        self.prepared.clear()
        self.revision += 1
        self.db.execute("UPDATE docs SET active=0 WHERE name=?", (name,))

    def visible(self, user):
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT c.* FROM chunks c JOIN docs d USING(name,version) WHERE active=1 AND (scope='public' OR ?='admin') ORDER BY name,page,start",
                (user,),
            )
        ]

    def search(self, q, user, mode="hybrid", k=5, vector=None, media_only=False):
        cache_key = (user, media_only)
        if cache_key not in self.prepared:
            rows = self.visible(user)
            if media_only:
                rows = [
                    r for r in rows if re.match(r"^(图片|表格|正文) · ", r["section"])
                ]
            if not rows:
                return []
            ids = {r["id"]: i for i, r in enumerate(rows)}
            corpus = [tokens(r["section"] + " " + r["text"]) for r in rows]
            bm = BM25Okapi(corpus) if len(rows) >= 4 and any(corpus) else None
            self.prepared[cache_key] = (rows, ids, corpus, bm)
        rows, ids, corpus, bm = self.prepared[cache_key]
        if mode == "rewrite" or (mode == "rerank" and os.getenv("KB_REWRITE") == "1"):
            from retrieval import rewrite

            q = rewrite(q)
            vector = None
            mode = "rerank"
        terms = tokens(q)
        if bm is not None:
            sparse = bm.get_scores(terms)
        else:
            sparse = np.array([len(set(terms) & set(t)) for t in corpus])
        dense = np.zeros(len(rows))
        if mode != "bm25":
            vec = self.encode([q])[0] if vector is None else vector
            hits = self.index.query_points(
                "kb",
                query=vec.tolist(),
                query_filter=qm.Filter(must=[qm.HasIdCondition(has_id=list(ids))]),
                limit=len(rows),
            ).points
            for hit in hits:
                dense[ids[hit.id]] = hit.score

        def rank(scores):
            return np.argsort(-scores, kind="stable")

        if mode == "bm25":
            order = rank(sparse)
        elif mode == "dense":
            order = rank(dense)
        else:
            fusion = np.zeros(len(rows))
            for scores in (dense, sparse):
                for pos, j in enumerate(rank(scores)[:20]):
                    if scores[j] > 0:
                        fusion[j] += 1 / (60 + pos)
            order = rank(fusion)
            if mode == "rerank" and os.getenv("KB_RERANK"):
                from retrieval import rerank

                pool = order[:10]
                order = pool[rank(np.array(rerank(q, [rows[j] for j in pool])))]
            elif mode == "rerank":
                pool = order[:10]
                order = pool[
                    rank(
                        dense[pool]
                        + np.array(
                            [
                                0.25
                                * len(set(terms) & set(corpus[j]))
                                / max(1, len(set(terms)))
                                for j in pool
                            ]
                        )
                    )
                ]
        return [dict(rows[j], similarity=round(float(dense[j]), 4)) for j in order[:k]]
