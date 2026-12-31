"""Read-only local checks. Never download weights or print credentials."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

from fetch_models import BGE_FILES, QWEN

ROOT = Path(__file__).resolve().parent


def missing(folder, names):
    return [
        name
        for name in names
        if not (folder / name).is_file() or not (folder / name).stat().st_size
    ]


def qwen_missing(folder):
    files = ["config.json", "tokenizer.json", "tokenizer_config.json"]
    index = folder / "model.safetensors.index.json"
    if index.exists():
        try:
            shards = set(json.loads(index.read_text())["weight_map"].values())
            if not shards:
                return [index.name]
        except (ValueError, KeyError, TypeError, AttributeError):
            return [index.name]
        files.extend(sorted(shards))
    else:
        files.append("model.safetensors")
    return missing(folder, files)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=["preview", "core", "integration", "local", "web"],
        default="local",
        nargs="?",
    )
    mode = parser.parse_args().mode
    errors = []

    def check(name, ok, fix):
        print(("OK   " if ok else "FAIL ") + name + ("" if ok else " → " + fix))
        if not ok:
            errors.append(name)

    if mode == "web":
        node = shutil.which("node")
        version = (
            subprocess.check_output(
                [node, "-p", "process.versions.node"], text=True
            ).strip()
            if node
            else ""
        )
        check(
            "Node " + version,
            version and int(version.split(".")[0]) >= 20,
            "安装 Node 22 或 24",
        )
        bundled = ROOT / "data/npm/package/bin/npm-cli.js"
        check(
            "npm",
            shutil.which("npm") or (node and bundled.exists()),
            "安装含 npm 的 Node.js",
        )
        if not shutil.which("npm") and bundled.exists():
            print(
                "本机可在 frontend 目录用 node ../data/npm/package/bin/npm-cli.js 代替 npm"
            )
    else:
        check(
            "Python " + sys.version.split()[0],
            sys.version_info >= (3, 12),
            "uv venv --python 3.12 .venv",
        )
        modules = [
            "fastapi",
            "httpx",
            "jwt",
            "pymysql",
            "redis",
            "celery",
            "prometheus_client",
            "langchain",
            "langgraph",
            "qdrant_client",
            "rank_bm25",
            "openpyxl",
            "uvicorn",
            "mcp",
            "pymupdf",
            "PIL",
            "docx",
            "multipart",
            "numpy",
        ]
        if mode != "preview":
            modules += ["torch", "transformers", "huggingface_hub"]
        if mode in ("core", "integration"):
            modules.append("pytest")
        requirements = {
            "local": "requirements.txt -r requirements-local.txt",
            "preview": "requirements.txt",
        }.get(mode, "requirements-ci.txt")
        absent = [x for x in modules if not find_spec(x)]
        check(
            "Python 依赖",
            not absent,
            ", ".join(absent) + f" 缺失，执行 python -m pip install -r {requirements}",
        )
        if mode not in ("core", "preview"):
            absent = missing(ROOT / "data/bge", BGE_FILES)
            check(
                "BGE 文件",
                not absent,
                ", ".join(absent)
                + " 缺失或为空，执行 python fetch_models.py --bge-only",
            )
        if mode == "local":
            from_cache = False
            if find_spec("huggingface_hub"):
                from huggingface_hub import snapshot_download

                try:
                    path = snapshot_download(QWEN, local_files_only=True)
                    from_cache = not qwen_missing(Path(path))
                except (OSError, ValueError):
                    pass
            check("Qwen 权重与分片", from_cache, "执行 python fetch_models.py")
        if mode in ("local", "preview"):
            check(
                "工作台",
                not missing(ROOT / "frontend/dist", ["workspace.js"]),
                "进入 frontend 运行 npm ci && npm run build",
            )
            print(
                "可选 Redis："
                + (
                    "已配置，未探测连接"
                    if os.getenv("KB_REDIS")
                    else "未配置，轻量模式可用"
                )
            )
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
