"""Run against the generated synthetic handbook only."""

import json
import tempfile
from pathlib import Path

from backend.rag.kb import Encoder, Store
from backend.rag.media import render, vision
from tests.test_media import sample


def main():
    with tempfile.TemporaryDirectory() as directory:
        store = Store(directory, Encoder())
        try:
            raw = sample()
            store.put("handbook.pdf", raw, "admin")
            regions = store.search("Design Seats", "admin", "dense", 5, media_only=True)
            assert not store.search(
                "Design Seats", "member", "dense", 5, media_only=True
            )
            image = next(x for x in regions if x["section"].startswith("图片"))
            assert "42" in image["text"]
            cells = next(x for x in regions if x["section"].startswith("表格"))
            import hashlib

            meta = json.loads(
                (store.media / (hashlib.sha256(raw).hexdigest() + ".json")).read_text()
            )
            box = meta[image["section"]]["bbox"]
            answer = vision(
                render(raw, 1, box),
                "How many seats are allocated to Design? Answer with the number only.",
            )
            result = {
                "ocr": image["text"],
                "cells": meta[cells["section"]]["cells"],
                "order": [x["section"] for x in regions],
                "bbox": box,
                "answer": answer,
            }
            print(result, flush=True)
            assert "42" in answer
            Path("versions/vision.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=2)
            )
        finally:
            store.close()


if __name__ == "__main__":
    main()
