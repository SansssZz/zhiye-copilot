import os
import subprocess
import sys
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from devices import select_device
from app import create_app
from scripts.eval_core import load


@pytest.mark.parametrize("cuda,mps,expected", [
    (False, False, "cpu"), (True, False, "cuda"), (False, True, "mps"),
    (True, True, "cuda")
])
def test_device_selection(cuda, mps, expected):
    assert select_device("auto", cuda, mps) == expected
    assert select_device("cpu", cuda, mps) == "cpu"


def test_unavailable_cuda():
    with pytest.raises(ValueError):
        select_device("cuda", False, False)


def test_frozen_utf8():
    docs, queries = load()
    assert len(queries) == 125 and docs


def test_desktop(tmp_path):
    folder = tmp_path / "测试 目录"
    headers = {"x-zhiye-desktop": "first"}
    with TestClient(create_app(folder, desktop_key="first")) as c:
        assert c.get("/").status_code == 403
        assert c.post("/api/chat", json={"text": "我的申请"}).status_code == 403
        assert c.get("/", headers=headers).status_code == 200
        def ask(text, confirm=""):
            return c.post("/api/chat", headers=headers,
                          json=dict(text=text, confirm=confirm)).json()
        assert "原因" in ask("帮我申请昨天补卡")["text"]
        draft = ask("地铁晚点")
        assert "已提交" in ask("确认提交", draft["confirm"])["text"]
        assert ask("确认提交", draft["confirm"])["status"] == "stale"
    with TestClient(create_app(folder, desktop_key="second")) as c:
        assert c.get("/", headers=headers).status_code == 403
        reply = c.post("/api/chat", headers={"x-zhiye-desktop":"second"},
                       json={"text":"我的申请"})
        assert reply.json()["text"].count("地铁晚点") == 1


def test_piped_console_uses_utf8():
    result = subprocess.run(
        [sys.executable, "practice/check.py", "--reference"],
        cwd=Path(__file__).resolve().parents[1],
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
        capture_output=True, check=True,
    )
    assert "参考解 18/18" in result.stdout.decode("utf-8")
