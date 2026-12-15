"""Use an isolated Qdrant collection for the complete retrieval path."""

import os
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app import app, keys


def run():
    with tempfile.TemporaryDirectory() as path:
        os.environ.update(
            KB_PATH=str(Path(path) / "suite-m3"),
            KB_M3="1",
            KB_REWRITE="1",
            KB_RERANK="data/cross",
            HF_HUB_OFFLINE="1",
        )
        with TestClient(
            app, headers={"Authorization": "Bearer " + keys["member"]}
        ) as client:
            got = client.post(
                "/ask", json={"q": "刚入职想看源代码找谁开权限？", "mode": "dual"}
            )
            got.raise_for_status()
            result = got.json()
            assert "仓库负责人" in result["answer"], result["answer"]
            trace = client.get("/traces/" + result["trace_id"]).json()
            assert trace["request_id"] == got.headers["X-Request-ID"]
            print(result["answer"], result["elapsed_ms"])


if __name__ == "__main__":
    run()
