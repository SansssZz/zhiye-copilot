"""Fetch fixed snapshots and check LFS SHA256 before local inference."""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def fetch(pair):
    repo, folder = pair
    folder = Path("data") / folder
    folder.mkdir(exist_ok=True)
    prefix = ["curl", "--retry", "2", "-fsSL"]
    info = json.loads(
        subprocess.check_output(
            prefix + ["https://huggingface.co/api/models/" + repo + "?blobs=true"]
        )
    )
    for f in sorted(info["siblings"], key=lambda x: x.get("size", 0)):
        name = f["rfilename"]
        if "/" in name or not name.endswith(
            (".json", ".model", ".txt", ".bin", ".safetensors")
        ):
            continue
        path = folder / name
        if path.exists() and path.stat().st_size == f["size"]:
            continue
        tmp = path.with_suffix(path.suffix + ".part")
        subprocess.run(
            prefix
            + [
                "--max-time",
                "1800",
                "-o",
                str(tmp),
                f"https://huggingface.co/{repo}/resolve/{info['sha']}/{name}",
            ],
            check=True,
        )
        if tmp.stat().st_size != f["size"]:
            raise ValueError(name)
        if "lfs" in f:
            with tmp.open("rb") as stream:
                if (
                    hashlib.file_digest(stream, "sha256").hexdigest()
                    != f["lfs"]["sha256"]
                ):
                    raise ValueError(name)
        tmp.replace(path)
        print(path, flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        list(
            pool.map(
                fetch,
                [
                    ("BAAI/bge-m3", "m3"),
                    ("BAAI/bge-reranker-v2-m3", "cross"),
                    ("Qwen/Qwen3-VL-2B-Instruct", "vl"),
                ],
            )
        )
