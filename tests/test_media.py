import pymupdf
import pytest

from backend.rag.media import parse_media, render


def sample():
    with pymupdf.open() as doc:
        p = doc.new_page(width=420, height=430)
        p.insert_text((35, 35), "Staff Handbook / access")
        for x in (30, 210, 390):
            p.draw_line((x, 65), (x, 155))
        for y in (65, 110, 155):
            p.draw_line((30, y), (390, y))
        for x, y, text in [
            (45, 92, "Team"),
            (225, 92, "Seats"),
            (45, 135, "Design"),
            (225, 135, "42"),
        ]:
            p.insert_text((x, y), text)
        crop = p.get_pixmap(
            matrix=pymupdf.Matrix(2, 2), clip=pymupdf.Rect(30, 65, 390, 155)
        ).tobytes()
        p.insert_image((30, 190, 390, 280), stream=crop)
        return doc.tobytes()


def test_media(monkeypatch):
    monkeypatch.setattr("backend.rag.media.Path.exists", lambda self: True)
    monkeypatch.delenv("KB_CAPTION", raising=False)
    raw = sample()
    rows = list(parse_media(raw, lambda _: "Design Seats 42"))
    assert {"正文", "表格", "图片"} == {r["section"] for r in rows}
    assert next(r["cells"] for r in rows if r["cells"])[1] == ["Design", "42"]
    assert all(render(raw, 1, r["bbox"]).startswith(b"\x89PNG") for r in rows)


def test_scope(tmp_path, monkeypatch):
    import numpy as np
    from fastapi import HTTPException

    from backend.api import app
    from backend.rag.kb import Store

    monkeypatch.setattr("backend.rag.kb.recognize", lambda _: "Seats 42")
    monkeypatch.delenv("KB_CAPTION", raising=False)
    store = Store(tmp_path, lambda texts: np.ones((len(texts), 3)))
    monkeypatch.setattr(app, "store", store, raising=False)
    try:
        store.put("sample.pdf", sample(), "admin")
        r = store.search("Seats", "admin", "dense", media_only=True)[0]
        assert app.region(r["id"], "admin")["png"]
        with pytest.raises(HTTPException):
            app.region(r["id"], "member")
        store.delete("sample.pdf")
        with pytest.raises(HTTPException):
            app.region(r["id"], "admin")
    finally:
        store.close()


if __name__ == "__main__":
    from pathlib import Path

    from backend.rag.kb import recognize

    raw = sample()
    Path("data/demo.pdf").write_bytes(raw)
    for r in parse_media(raw, recognize):
        print(r)
        if r["section"] == "图片":
            Path("data/region.png").write_bytes(render(raw, 1, r["bbox"]))
