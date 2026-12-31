"""Check the Git index, including links that a path-based scan can skip."""

import subprocess
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
BLOCKED = {
    ".venv", "venv", "__pycache__", "node_modules", "logs", "storage",
    "providers.json", "初始账号.txt", "portable", "data", ".ds_store",
}
SUFFIXES = (
    ".db", ".sqlite", ".sqlite3", ".sqlite-wal", ".sqlite-shm", ".log",
    ".xlsx", ".csv", ".env", ".pem", ".key", ".pfx", ".safetensors",
    ".gguf", ".pt", ".pth", ".onnx", ".zip", ".exe", ".dylib", ".dll",
)


def check(entries):
    count = 0
    seen = set()
    for record in entries.split(b"\0"):
        if not record:
            continue
        metadata, path = record.split(b"\t", 1)
        mode, _, stage = metadata.split()
        name = path.decode("utf-8")
        key = name.casefold()
        parts = PurePosixPath(key).parts
        if mode not in (b"100644", b"100755") or stage != b"0":
            raise ValueError(f"Link, submodule or unmerged file: {name}")
        if key in seen or "\\" in key or ":" in key:
            raise ValueError(f"Ambiguous Windows path: {name}")
        if (
            BLOCKED.intersection(parts)
            or (parts[-1].startswith(".env") and parts[-1] != ".env.example")
            or key.endswith(SUFFIXES)
            or key.startswith(("annotations/reviews/", "annotations/gold/", "annotations/outputs/"))
        ):
            raise ValueError(f"Private or runtime file: {name}")
        seen.add(key)
        count += 1
    if not count:
        raise ValueError("No files in Git index")
    return count


if __name__ == "__main__":
    files = subprocess.check_output(["git", "ls-files", "--stage", "-z"], cwd=ROOT)
    print("Source index OK:", check(files), "tracked files")
