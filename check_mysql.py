"""Run tests with a fresh disposable MySQL server on macOS."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from deployment.mysql_local import server


def run():
    Path("data").mkdir(exist_ok=True)
    all_tests = sys.argv[1:] == ["--all"]
    suites = (
        [None]
        if all_tests
        else (sys.argv[1:] or ["tests/test_sql.py", "tests/test_app.py"])
    )
    for suite in suites:
        with tempfile.TemporaryDirectory(dir="data") as folder, server(folder) as root:
            env = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("KB_", "TEST_MYSQL_ROOT", "ZHIYE_"))
            }
            env.update(HF_HUB_OFFLINE="1", TEST_MYSQL_ROOT=str(root))
            cmd = [
                sys.executable,
                "-m",
                "pytest",
                "-q",
                "--tb=short",
                "-rs",
                "--strict-markers",
            ]
            if suite is not None:
                env["KB_MYSQL_ROOT"] = str(root)
                cmd.extend([suite, "-x"])
            subprocess.run(cmd, env=env, check=True)


if __name__ == "__main__":
    run()
