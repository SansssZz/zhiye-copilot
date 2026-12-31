"""Zhiye entry point. Run with Python 3.12 from a source checkout."""

import argparse
import os
import runpy
import sys
from pathlib import Path


def configure(profile, port=None):
    if profile not in {"preview", "local", "pro", "suite"}:
        raise ValueError(profile)
    env = os.environ
    env.update(KB_PROFILE=profile, HF_HUB_OFFLINE="1", KB_GROUNDED="1")
    for key in ("KB_M3", "KB_RERANK", "KB_REWRITE"):
        env.pop(key, None)
    if profile == "preview":
        for key in (
            "KB_MYSQL_ROOT",
            "KB_DB_HOST",
            "KB_QDRANT_URL",
            "KB_REDIS",
            "KB_PUBLIC_ROOT",
            "KB_WAREHOUSE",
        ):
            env.pop(key, None)
        env["KB_WARMUP"] = "0"
    else:
        env.setdefault("KB_WARMUP", "0")
        env.setdefault("KB_PUBLIC_ROOT", "data/reference-bge")
        env.setdefault("KB_PUBLIC_MODEL", "bge")
    if profile == "pro":
        env.update(KB_M3="1", KB_RERANK="data/cross")
    if profile != "suite":
        env.setdefault(
            "KB_PATH",
            {"preview": "data/preview", "local": "data/local", "pro": "data/suite-m3"}[
                profile
            ],
        )
    if port:
        env["KB_PORT"] = str(port)
    env.setdefault("KB_PORT", "8768" if profile == "suite" else "8766")


def main():
    os.chdir(Path(__file__).resolve().parent)
    parser = argparse.ArgumentParser(description="知页 Copilot · 默认仅在本机运行")
    parser.add_argument(
        "profile",
        nargs="?",
        default="preview",
        choices=["preview", "local", "pro", "suite"],
        help="preview 离线体验，local Qwen+BGE，pro Qwen+BGE-M3+重排，suite Mac 本地服务",
    )
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("端口应在 1 到 65535 之间")
    if args.profile == "suite" and sys.platform != "darwin":
        parser.error(
            "suite 仅启动 Mac 本机服务。其他系统请用 Docker Compose 或 local。"
        )
    configure(args.profile, args.port)
    if args.profile != "preview":
        model = Path("data/m3" if args.profile == "pro" else "data/bge")
        if not (model / "config.json").is_file() or (
            args.profile == "pro" and not Path("data/cross/config.json").is_file()
        ):
            parser.error(
                "本地模型未就绪，请参考 README 下载相应权重，或运行 python launch.py preview。"
            )
        os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
        if args.profile in ("local", "pro"):
            os.environ["KB_WARMUP"] = "1"
    print(
        "知页 ·",
        args.profile,
        "· 服务启动后打开 http://127.0.0.1:" + os.environ["KB_PORT"],
        "· Ctrl+C 停止",
        flush=True,
    )
    runpy.run_module(
        "deployment.stack" if args.profile == "suite" else "backend.api.app",
        run_name="__main__",
    )


if __name__ == "__main__":
    main()
