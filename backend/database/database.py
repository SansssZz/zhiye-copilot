"""Relational storage. Application SQL uses positional ? parameters."""

import sqlite3
import queue
import threading
from contextlib import contextmanager

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS docs(
 name VARCHAR(160) NOT NULL, version INTEGER NOT NULL, digest CHAR(64) NOT NULL,
 scope VARCHAR(12) NOT NULL, active INTEGER NOT NULL, PRIMARY KEY(name,version))""",
    """CREATE TABLE IF NOT EXISTS chunks(
 id CHAR(36) PRIMARY KEY, name VARCHAR(160) NOT NULL, version INTEGER NOT NULL,
 section TEXT, text TEXT, page INTEGER, start INTEGER, end INTEGER,
 FOREIGN KEY(name,version) REFERENCES docs(name,version))""",
    """CREATE TABLE IF NOT EXISTS kb_parent_links(
 child_id CHAR(36) PRIMARY KEY, parent_id CHAR(36) NOT NULL,
 FOREIGN KEY(child_id) REFERENCES chunks(id) ON DELETE CASCADE,
 FOREIGN KEY(parent_id) REFERENCES chunks(id) ON DELETE CASCADE)""",
    """CREATE TABLE IF NOT EXISTS runs(
 trace CHAR(32) PRIMARY KEY, user VARCHAR(16) NOT NULL, details TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS feedback(
 trace CHAR(32) NOT NULL, user VARCHAR(16) NOT NULL, helpful INTEGER NOT NULL,
 PRIMARY KEY(trace,user), FOREIGN KEY(trace) REFERENCES runs(trace))""",
    """CREATE TABLE IF NOT EXISTS run_stats(
 seq INTEGER PRIMARY KEY {auto}, trace CHAR(32) NOT NULL UNIQUE, role_name VARCHAR(16) NOT NULL,
 mode VARCHAR(12) NOT NULL, outcome VARCHAR(20) NOT NULL, elapsed_ms INTEGER NOT NULL,
 cached INTEGER NOT NULL, calls INTEGER NOT NULL, tokens INTEGER NOT NULL,
 created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
 FOREIGN KEY(trace) REFERENCES runs(trace))""",
    """CREATE TABLE IF NOT EXISTS citations(
 trace CHAR(32) NOT NULL, chunk_id CHAR(36) NOT NULL, PRIMARY KEY(trace,chunk_id),
 FOREIGN KEY(trace) REFERENCES runs(trace), FOREIGN KEY(chunk_id) REFERENCES chunks(id))""",
]
INDEXES = {
    "idx_parent_children": "kb_parent_links(parent_id,child_id)",
    "idx_stats_role_seq": "run_stats(role_name,seq)",
    "idx_chunk_version": "chunks(name,version,page,start)",
    "idx_visible": "docs(active,scope,name)",
    "idx_feedback_role": "feedback(user,trace)",
}


class Row(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class Result:
    def __init__(self, cursor):
        self.rowcount = cursor.rowcount
        self.rows = iter([])
        if cursor.description:
            fields = [f[0] for f in cursor.description]
            self.rows = iter(
                [Row(zip(fields, r, strict=True)) for r in cursor.fetchall()]
            )

    def fetchone(self):
        return next(self.rows, None)

    def fetchall(self):
        return list(self.rows)

    def __iter__(self):
        return self.rows


class MySQL:
    """One connection per short transaction. Never pin a connection during inference."""

    dialect = "mysql"

    def __init__(self, root):
        self.root = root
        self.local = threading.local()
        self.free = queue.LifoQueue(6)
        for _ in range(6):
            self.free.put(None)

    def acquire(self):
        from deployment.mysql_local import connection

        conn = self.free.get(timeout=6)
        try:
            if conn is None or not conn.open:
                conn = connection(self.root)
            else:
                conn.ping(reconnect=False)
            with conn.cursor() as cursor:
                cursor.execute("SET time_zone='+00:00'")
            return conn
        except BaseException:
            if conn and conn.open:
                conn.close()
            self.free.put(None)
            raise

    @property
    def in_transaction(self):
        return getattr(self.local, "conn", None) is not None

    @property
    def conn(self):
        return self.local.conn

    @contextmanager
    def cursor(self):
        owned = not self.in_transaction
        conn = self.acquire() if owned else self.conn
        try:
            with conn.cursor() as cur:
                yield cur
        finally:
            if owned:
                self.free.put(conn)

    def execute(self, sql, params=()):
        with self.cursor() as cur:
            cur.execute(sql.replace("?", "%s"), params)
            return Result(cur)

    def executemany(self, sql, params):
        with self.cursor() as cur:
            cur.executemany(sql.replace("?", "%s"), params)
            return Result(cur)

    def __enter__(self):
        if self.in_transaction:
            raise RuntimeError("Nested transaction")
        conn = self.acquire()
        try:
            conn.begin()
        except BaseException:
            self.free.put(conn)
            raise
        self.local.conn = conn
        return self

    def __exit__(self, kind, *_):
        conn = self.local.conn
        try:
            if kind:
                conn.rollback()
            else:
                conn.commit()
        except BaseException:
            if conn.open:
                conn.close()
            raise
        finally:
            self.local.conn = None
            self.free.put(conn)

    def close(self):
        while not self.free.empty():
            conn = self.free.get_nowait()
            if conn and conn.open:
                conn.close()


class SQLite(sqlite3.Connection):
    """Serialize writes to the shared local SQLite connection, not whole chats."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.guard = threading.RLock()

    def __enter__(self):
        self.guard.acquire()
        return self

    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.guard.release()

    def execute(self, *a, **kw):
        with self.guard:
            return super().execute(*a, **kw)

    def executemany(self, *a, **kw):
        with self.guard:
            return super().executemany(*a, **kw)


def connect(path, mysql_root=None):
    if mysql_root:
        db = MySQL(mysql_root)
    else:
        db = sqlite3.connect(path / "kb.db", check_same_thread=False, factory=SQLite)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
    for ddl in SCHEMA:
        db.execute(ddl.format(auto="AUTO_INCREMENT" if mysql_root else "AUTOINCREMENT"))
    for name, target in INDEXES.items():
        if mysql_root:
            if db.execute(
                "SELECT 1 FROM information_schema.statistics WHERE table_schema=DATABASE() AND table_name=? AND index_name=?",
                (target.split("(")[0], name),
            ).fetchone():
                continue
            db.execute(f"CREATE INDEX {name} ON {target}")
        else:
            db.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {target}")
    return db
