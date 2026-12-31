"""Page regions with role checks delegated to the active chunk lookup."""

import base64
import io
import json
import os
import subprocess
import sys
from pathlib import Path

from PIL import Image


def vision(png, question):
    if not Path("data/vl/model.safetensors").is_file():
        raise ValueError("需要先运行 python -m experiments.fetch_plus --vision 下载视觉模型")
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "experiments.vision_worker"],
            input=json.dumps([base64.b64encode(png).decode(), question]).encode(),
            capture_output=True,
            check=True,
            timeout=180,
        )
    except subprocess.SubprocessError as exc:
        raise ValueError("视觉推理未完成，请检查内存及权重") from exc
    return proc.stdout.decode().strip()


def render(raw, page=1, box=None):
    if raw.startswith(b"%PDF"):
        import pymupdf as pdf

        with pdf.open(stream=raw, filetype="pdf") as doc:
            p = doc[page - 1]
            p.set_rotation(0)
            clip = pdf.Rect(box) & p.rect if box else p.rect
            scale = min(3, 1500 / max(1, clip.width, clip.height))
            return p.get_pixmap(matrix=pdf.Matrix(scale, scale), clip=clip).tobytes(
                "png"
            )
    with Image.open(io.BytesIO(raw)) as im:
        if im.width * im.height > 20000000:
            raise ValueError("图片过大")
        im.thumbnail((1500, 1500))
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "PNG")
        return buf.getvalue()


def parse_media(raw, ocr):
    import pymupdf

    scanned = 0

    def caption(png):
        nonlocal scanned
        scanned += 1
        if scanned > 10:
            raise ValueError("单次最多十个图像区域")
        text = ocr(png) if Path("data/tools/recognize").exists() else ""
        if os.getenv("KB_CAPTION") == "1":
            text += " " + vision(png, "描述图片内容和关键数字，仅依据画面。")
        return text.strip()

    def split(n, kind, box, text, table=None):
        for start in range(0, len(text), 300):
            part = text[start : start + 350]
            if part.strip():
                yield {
                    "page": n,
                    "section": kind,
                    "start": start,
                    "end": start + len(part),
                    "text": part,
                    "bbox": list(box),
                    "cells": table,
                }
            if start + 350 >= len(text):
                break

    if not raw.startswith(b"%PDF"):
        png = render(raw)
        with Image.open(io.BytesIO(raw)) as im:
            yield from split(1, "图片", [0, 0, im.width, im.height], caption(png))
        return
    with pymupdf.open(stream=raw, filetype="pdf") as doc:
        if len(doc) > 150:
            raise ValueError("最多 150 页")
        for n, p in enumerate(doc, 1):
            p.set_rotation(0)
            tables = p.find_tables().tables
            for t in tables:
                raw_cells = t.extract()
                keep = [
                    j
                    for j, col in enumerate(zip(*raw_cells))
                    if any((x or "").strip() for x in col)
                ]
                cells = [[row[j] for j in keep] for row in raw_cells]
                text = "\n".join(" | ".join(c or "" for c in row) for row in cells)
                yield from split(n, "表格", t.bbox, text, cells)
            for *coords, text, _, kind in p.get_text("blocks"):
                if kind == 0 and not any(
                    t.bbox
                    and (pymupdf.Rect(t.bbox) & pymupdf.Rect(coords)).get_area()
                    > 0.6 * pymupdf.Rect(coords).get_area()
                    for t in tables
                ):
                    yield from split(n, "正文", coords, text.strip())
            for img in p.get_image_info():
                box = pymupdf.Rect(img["bbox"]) & p.rect
                if min(box.width, box.height) < 24:
                    continue
                yield from split(n, "图片", box, caption(render(raw, n, list(box))))
