"""Run the existing Chrome scenario with isolated test services on loopback."""

import argparse
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--suite",
        action="store_true",
        help="启动临时 MySQL、Redis、Celery 和 Qwen 预热",
    )
    args = parser.parse_args()
    os.chdir(ROOT)
    with ExitStack() as stack, socket.socket() as sock:
        folder = stack.enter_context(tempfile.TemporaryDirectory(dir=ROOT / "data"))
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("KB_", "LANGFUSE_", "ZHIYE_"))
        }
        if args.suite:
            sys.path.insert(0, str(ROOT))
            from deployment.stack import services

            config = stack.enter_context(services(folder))
            for key in ("KB_MYSQL_ROOT", "KB_REDIS", "KB_WARMUP"):
                env[key] = config[key]
        env.update(
            KB_PATH=folder,
            KB_ACCOUNTS=folder,
            HF_HUB_OFFLINE="1",
            ZHIYE_PREVIEW_ROOT=folder,
            ZHIYE_PREVIEW_PORT=port,
        )
        # Pass the bound socket to the server to avoid races with other local apps.
        with subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "backend.api.app:app",
                "--fd",
                str(sock.fileno()),
                "--no-access-log",
            ],
            pass_fds=(sock.fileno(),),
            cwd=ROOT,
            env=env,
        ) as server:
            try:
                deadline = time.monotonic() + 90
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        raise RuntimeError("工作台启动失败，请检查上方日志")
                    try:
                        with urlopen(
                            f"http://127.0.0.1:{port}/", timeout=1
                        ) as response:
                            if response.status == 200:
                                break
                    except OSError:
                        time.sleep(0.3)
                else:
                    raise TimeoutError("工作台未就绪")
                subprocess.run(
                    ["node", "react-check.cjs"],
                    cwd=ROOT,
                    env=env,
                    check=True,
                    timeout=150,
                )
            finally:
                server.terminate()
                try:
                    server.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    server.kill()


if __name__ == "__main__":
    main()
