from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.business import accounts


def test_staff(tmp_path, monkeypatch):
    monkeypatch.setenv("KB_ACCOUNTS", str(tmp_path))
    accounts.setup()
    path = tmp_path / "初始账号.txt"
    assert path.stat().st_mode & 0o077 == 0
    staff = path.read_text().splitlines()[1:]
    assert len(staff) == 5
    app = FastAPI()
    accounts.install(app)
    c = TestClient(app, headers={"X-Zhiye": "1"})
    for line in staff:
        _, name, pw = line.split()
        assert (
            c.post("/login", json={"employee": name, "password": pw}).status_code == 200
        )
        accounts.setup()
        assert c.get("/me").json()["employee"] == name
        c.post("/logout")
        assert c.get("/me").status_code == 401
    for code in [401] * 5 + [429]:
        assert (
            c.post("/login", json={"employee": "E001", "password": "wrong"}).status_code
            == code
        )
