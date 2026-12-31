"""Start a private, socket-only MySQL instance alongside the local application."""

import os
import secrets
import subprocess
import time
import tempfile
from contextlib import contextmanager
from pathlib import Path

import pymysql

BASE = Path("data/mysql-bin").resolve()


def connection(root, user="zhiye", schema="zhiye"):
    if str(root) == "tcp":
        return pymysql.connect(
            host=os.environ["KB_DB_HOST"],
            port=int(os.getenv("KB_DB_PORT", "3306")),
            user=os.getenv("KB_DB_USER", "zhiye"),
            database=os.getenv("KB_DB_NAME", "zhiye"),
            password=os.environ["KB_DB_PASSWORD"],
            charset="utf8mb4",
            autocommit=True,
            connect_timeout=4,
            read_timeout=12,
            write_timeout=12,
        )
    root = Path(root).resolve()
    return pymysql.connect(
        unix_socket=str((root / "kb.sock").resolve()),
        user=user,
        password=(root / (user + ".key")).read_text().strip(),
        database=schema,
        charset="utf8mb4",
        autocommit=True,
        connect_timeout=4,
    )


@contextmanager
def server(directory):
    root = Path(directory).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise RuntimeError("MySQL 私有目录权限应为 700")
    sock = root / "kb.sock"
    if len(str(sock).encode()) <= 100:
        with _running(root, sock) as value:
            yield value
        return
    # macOS limits the path of a Unix socket to about 100 bytes. Keep the
    # database and its credentials in place, shorten only the live socket.
    with tempfile.TemporaryDirectory(prefix="zy-", dir="/tmp") as folder:
        short = Path(folder).resolve() / "kb.sock"
        if sock.is_symlink() and not sock.exists():
            sock.unlink()
        sock.symlink_to(short)
        try:
            with _running(root, short) as value:
                yield value
        finally:
            if sock.is_symlink() and sock.readlink() == short:
                sock.unlink()


@contextmanager
def _running(root, sock):
    datadir = root / "files"
    args = [
        str(BASE / "bin/mysqld"),
        "--no-defaults",
        f"--basedir={BASE}",
        f"--datadir={datadir}",
        f"--socket={sock}",
        "--skip-networking",
        "--mysqlx=OFF",
        f"--pid-file={root}/kb.pid",
        f"--log-error={root}/mysql.log",
        "--innodb-buffer-pool-size=64M",
        "--skip-log-bin",
        "--secure-file-priv=NULL",
    ]
    if not datadir.exists():
        subprocess.run(args + ["--initialize-insecure"], check=True)
    if not (root / "ready").exists():
        for name in ("root", "zhiye"):
            key = root / (name + ".key")
            if not key.exists():
                key.touch(mode=0o600)
                key.write_text(secrets.token_hex(24))
        init = root / "bootstrap.sql"
        init.touch(mode=0o600, exist_ok=True)
        init.write_text(f"""ALTER USER 'root'@'localhost' IDENTIFIED BY '{(root / "root.key").read_text()}';
CREATE DATABASE IF NOT EXISTS zhiye CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_bin;
CREATE USER IF NOT EXISTS 'zhiye'@'localhost' IDENTIFIED BY '{(root / "zhiye.key").read_text()}';
GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, INDEX, REFERENCES ON zhiye.* TO 'zhiye'@'localhost';
""")
        args.append("--init-file=" + str(init))
    proc = subprocess.Popen(args, start_new_session=True)
    try:
        for _ in range(150):
            if proc.poll() is not None:
                raise RuntimeError(f"启动失败，查看 {root}/mysql.log")
            try:
                with connection(root) as db, db.cursor() as cur:
                    cur.execute("SELECT VERSION()")
                    print(
                        "MySQL", cur.fetchone()[0], "· 仅本机 Unix Socket", flush=True
                    )
                break
            except pymysql.MySQLError:
                time.sleep(0.2)
        else:
            raise RuntimeError("等待 MySQL 超时")
        if not (root / "ready").exists():
            (root / "ready").touch()
            init.unlink()
        yield root
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=30)
