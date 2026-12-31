"""Keep the original V23 reports intact when replaying bench_office / eval_dialogue."""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import shutil

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", choices=("probes", "dialogues"))
    args = parser.parse_args()
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("KB_", "OPENAI_", "DEEPSEEK_", "LANGFUSE_", "ZHIYE_"))
    }
    env.update(PYTHONPATH=str(ROOT), HF_HUB_OFFLINE="1", PYTHONDONTWRITEBYTECODE="1")
    out = (
        ROOT
        / "data"
        / "replays"
        / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    )
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as temp:
        wd = Path(temp)
        (wd / "data").mkdir()
        (wd / "versions").mkdir()
        for part in ("data/bge", "frontend", "benchmarks", "policies"):
            (wd / part).symlink_to(
                ROOT / part, target_is_directory=(ROOT / part).is_dir()
            )
        script = "bench_office.py" if args.suite == "probes" else "eval_dialogue.py"
        result = subprocess.run([sys.executable, str(ROOT / "evaluations" / script)], cwd=wd, env=env)
        for file in (wd / "versions").glob("*.json"):
            shutil.copy(file, out / file.name)
        print(out.relative_to(ROOT))
        return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
