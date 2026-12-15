"""Relational storage. Application SQL uses positional ? parameters."""

import sqlite3

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS docs(
 name VARCHAR(160) NOT NULL, version INTEGER NOT NULL, digest CHAR(64) NOT NULL,
 scope VARCHAR(12) NOT NULL, active INTEGER NOT NULL, PRIMARY KEY(name,version))""",
    """CREATE TABLE IF NOT EXISTS chunks(
 id CHAR(36) PRIMARY KEY, name VARCHAR(160) NOT NULL, version INTEGER NOT NULL,
 section TEXT, text TEXT, page INTEGER, start INTEGER, end INTEGER,
 FOREIGN KEY(name,version) REFERENCES docs(name,version))""",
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
        self.rows = iter([])
        if cursor.description:
            fields = [f[0] for f in cursor.description]
            self.rows = iter(
                [Row(zip(fields, r, strict=True)) for r in cursor.fetchall()]
            )

    def fetchone(self):
        return next(self.rows, None)

    def __iter__(self):
        return self.rows


class MySQL:
    def __init__(self, root):
        from mysql_local import connection

        self.conn = connection(root)
        self.in_transaction = False
        self.execute("SET time_zone='+00:00'")

    def execute(self, sql, params=()):
        with self.conn.cursor() as cur:
            cur.execute(sql.replace("?", "%s"), params)
            return Result(cur)

    def executemany(self, sql, params):
        with self.conn.cursor() as cur:
            cur.executemany(sql.replace("?", "%s"), params)

    def __enter__(self):
        self.conn.begin()
        self.in_transaction = True
        return self

    def __exit__(self, kind, *_):
        try:
            if kind:
                self.conn.rollback()
            else:
                self.conn.commit()
        finally:
            self.in_transaction = False

    def close(self):
        self.conn.close()


def connect(path, mysql_root=None):
    if mysql_root:
        db = MySQL(mysql_root)
    else:
        db = sqlite3.connect(path / "kb.db", check_same_thread=False)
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
