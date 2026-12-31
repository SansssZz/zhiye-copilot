"""Private local employee directory, independent from model indexes."""

import hashlib
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field


class Login(BaseModel):
    employee: str = Field(pattern=r"^[A-Za-z0-9]{3,12}$")
    password: str = Field(min_length=1, max_length=128)
    remember: bool = False


def folder():
    return Path(os.getenv("KB_ACCOUNTS", os.getenv("KB_PATH", "data/v2")))


@contextmanager
def database():
    db = sqlite3.connect(folder() / "accounts.sqlite", timeout=10)
    try:
        with db:
            yield db
    finally:
        db.close()


def derive(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=67108864
    )


def setup():
    root = folder()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    (root / "accounts.sqlite").touch(mode=0o600, exist_ok=True)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS staff(id TEXT PRIMARY KEY,salt BLOB,digest BLOB,fail INTEGER DEFAULT 0,until_ts INTEGER DEFAULT 0)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS sessions(digest BLOB PRIMARY KEY,staff TEXT,expires INTEGER)"
        )
        if db.execute("SELECT 1 FROM staff").fetchone():
            return
        lines = ["知页本机演示账号　请妥善保存，不要分享或提交到 Git。"]
        for name in ["A001", "E001", "E002", "E003", "E004"]:
            password = secrets.token_urlsafe(15)
            salt = secrets.token_bytes(16)
            db.execute(
                "INSERT INTO staff(id,salt,digest) VALUES(?,?,?)",
                (name, salt, derive(password, salt)),
            )
            lines.append(
                ("管理员" if name == "A001" else "员工") + "  " + name + "  " + password
            )
        with os.fdopen(
            os.open(root / "初始账号.txt", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
            "w",
            encoding="utf-8",
        ) as f:
            f.write("\n".join(lines) + "\n")


def token(req):
    return hashlib.sha256(req.cookies.get("zhiye15", "").encode()).digest()


def check(req):
    if req.headers.get("X-Zhiye") != "1":
        raise HTTPException(403, "请从知页工作台操作")


def current(req):
    check(req)
    with database() as db:
        row = db.execute(
            "SELECT staff FROM sessions WHERE digest=? AND expires>?",
            (token(req), time.time()),
        ).fetchone()
    if not row:
        raise HTTPException(401, "请登录")
    return row[0]


def install(app):
    @app.post("/login")
    def login(body: Login, request: Request, response: Response):
        check(request)
        name = body.employee.upper()
        now = int(time.time())
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT salt,digest,fail,until_ts FROM staff WHERE id=?", (name,)
            ).fetchone()
            if row and row[3] > now:
                raise HTTPException(429, "尝试次数过多，请稍后再试")
            candidate = derive(body.password, row[0] if row else bytes(16))
            if row and secrets.compare_digest(candidate, row[1]):
                db.execute("UPDATE staff SET fail=0,until_ts=0 WHERE id=?", (name,))
                key = secrets.token_urlsafe(32)
                ttl = 604800 if body.remember else 28800
                db.execute(
                    "DELETE FROM sessions WHERE expires<=? OR digest=?",
                    (now, token(request)),
                )
                db.execute(
                    "INSERT INTO sessions VALUES(?,?,?)",
                    (hashlib.sha256(key.encode()).digest(), name, now + ttl),
                )
                response.set_cookie(
                    "zhiye15",
                    key,
                    httponly=True,
                    samesite="strict",
                    max_age=ttl if body.remember else None,
                    secure=request.url.scheme == "https",
                )
                return {"employee": name}
            if row:
                n = row[2] + 1
                db.execute(
                    "UPDATE staff SET fail=?,until_ts=? WHERE id=?",
                    (n % 5, now + 300 if n >= 5 else 0, name),
                )
        raise HTTPException(401, "工号或密码错误")

    @app.get("/me")
    def me(request: Request):
        return {
            "employee": current(request),
            "jobs": bool(os.getenv("KB_REDIS")),
            "warehouse": os.getenv("KB_WAREHOUSE") == "1",
        }

    @app.post("/logout")
    def logout(request: Request, response: Response):
        check(request)
        with database() as db:
            db.execute("DELETE FROM sessions WHERE digest=?", (token(request),))
        response.delete_cookie("zhiye15")
        return {"ok": True}
