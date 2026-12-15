"""Private native launch. No system services or shared database directories."""

import fcntl
import os
import secrets
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from redis import Redis, RedisError

from mysql_local import server


@contextmanager
def managed(args, env, **options):
    p = subprocess.Popen(args, env=env, start_new_session=True, **options)
    try:
        yield p
    finally:
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


@contextmanager
def services(folder):
    folder = Path(folder).resolve()
    folder.mkdir(exist_ok=True, parents=True)
    with (folder / "app.lock").open("a") as lock, socket.socket() as probe:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        password = secrets.token_hex(24)
        env = dict(
            os.environ,
            KB_REDIS=f"redis://:{password}@127.0.0.1:{port}/0",
            KB_PATH=str(folder),
            KB_ACCOUNTS=str(folder.parent / "employees"),
            KB_PORT=os.getenv("KB_PORT", "8768"),
            KB_WARMUP="1",
            HF_HUB_OFFLINE="1",
        )
        with managed(
            ["data/redis-7.4.6/src/redis-server", "-"],
            os.environ,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
        ) as redis:
            redis.stdin.write(
                f'bind 127.0.0.1\nport {port}\nrequirepass {password}\nsave ""\nappendonly no\n'.encode()
            )
            redis.stdin.close()
            client = Redis.from_url(env["KB_REDIS"])
            for _ in range(100):
                try:
                    if client.ping():
                        break
                except RedisError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Redis 未启动")
            with server(folder / "mysql") as root:
                env["KB_MYSQL_ROOT"] = str(root)
                with managed(
                    [
                        sys.executable,
                        "-m",
                        "celery",
                        "-A",
                        "jobs:queue",
                        "worker",
                        "--pool=solo",
                        "--concurrency=1",
                        "--without-gossip",
                        "--without-mingle",
                        "-l",
                        "WARNING",
                    ],
                    env,
                ) as worker:
                    time.sleep(1)
                    if worker.poll() is not None:
                        raise RuntimeError("Worker 未启动")
                    yield env


if __name__ == "__main__":
    try:
        with (
            services(
                "data/suite-m3" if os.getenv("KB_M3") == "1" else "data/suite"
            ) as env,
            managed([sys.executable, "app.py"], env) as app,
        ):
            sys.exit(app.wait())
    except KeyboardInterrupt:
        pass
