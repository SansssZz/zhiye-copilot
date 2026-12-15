import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, ".")
from stack import managed, services

with tempfile.TemporaryDirectory(dir="data") as d:
    os.environ.update(KB_PORT="18785")
    with services(d) as env:
        env["KB_ACCOUNTS"] = str(Path(d).resolve())
        Path("data/preview-dir").write_text(d)
        with managed([sys.executable, "app.py"], env) as proc:
            proc.wait()
