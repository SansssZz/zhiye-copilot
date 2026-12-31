"""Verify a portable ZIP against this checkout without running its executables."""

from __future__ import annotations

import hashlib
import json
import sys
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def verify(path, root=ROOT):
    def check(valid, message):
        if not valid:
            raise ValueError(message)

    service = {
        "launch.py",
        "fetch_models.py",
        "requirements.txt",
        "requirements-local.txt",
        "desktop/server.py",
        "desktop/__init__.py",
        "frontend/index.html",
        "frontend/style.css",
        "frontend/dist/workspace.js",
        "frontend/studio.html",
        "versions/chat-eval.json",
        "versions/retrieval.json",
        "versions/v2/dashboard.json",
        "benchmarks/sources.json",
        "backend/business/skills.json",
    }
    for folder, glob in (("backend", "**/*.py"), ("policies", "*.md")):
        service.update(
            p.relative_to(root).as_posix() for p in (root / folder).glob(glob)
        )
    check(
        sum(f.startswith("policies/") for f in service) == 30,
        "Expected 30 demo policies",
    )
    with zipfile.ZipFile(path) as archive:
        check(archive.testzip() is None, "ZIP checksum failure")
        files = [info.filename for info in archive.infolist() if not info.is_dir()]
        check(
            len(set(n.casefold() for n in files)) == len(files),
            "Duplicate Windows paths",
        )
        for name in files:
            parts = PurePosixPath(name).parts
            check(
                name.startswith("Zhiye/")
                and ".." not in parts
                and "\\" not in name
                and ":" not in name,
                name,
            )
            check(
                not name.lower().endswith(
                    (
                        ".pdb",
                        ".db",
                        ".sqlite",
                        ".sqlite3",
                        ".safetensors",
                        ".env",
                        ".xlsx",
                        ".key",
                    )
                ),
                name,
            )
            check(
                parts[-1]
                not in {"初始账号.txt", "providers.json", "accounts.sqlite", ".env"},
                name,
            )
            check(
                not {".git", "node_modules", ".venv", "__pycache__"}.intersection(
                    parts
                ),
                name,
            )
        prefix = "Zhiye/service/"
        actual = {name[len(prefix) :] for name in files if name.startswith(prefix)}
        check(
            actual == service, f"Service manifest differs: {sorted(actual ^ service)}"
        )
        for name in service:
            check(
                archive.read(prefix + name) == (root / name).read_bytes(),
                f"Unexpected contents: {name}",
            )
        for name in ("Start-Qwen.cmd", "Install-Models.cmd", "README.txt"):
            data = archive.read("Zhiye/" + name)
            check(
                data.replace(b"\r\n", b"\n")
                == (root / "desktop/windows" / name)
                .read_bytes()
                .replace(b"\r\n", b"\n"),
                name,
            )
        for name in ("Zhiye.exe", "runtime/python.exe", "WebView2Loader.dll"):
            binary = archive.read("Zhiye/" + name)
            offset = int.from_bytes(binary[60:64], "little")
            check(
                binary[:2] == b"MZ"
                and binary[offset : offset + 6] == b"PE\x00\x00\x64\x86",
                "Expected x64 executable: " + name,
            )
        check("Zhiye/runtime/LICENSE.txt" in files, "Python license missing")
        check("Zhiye/packages.txt" in files, "Dependency manifest missing")
        size = sum(i.file_size for i in archive.infolist())
    with path.open("rb") as stream:
        return dict(
            name=path.name,
            size=path.stat().st_size,
            unpacked=size,
            files=len(files),
            service_files=len(service),
            policies=30,
            sha256=hashlib.file_digest(stream, "sha256").hexdigest(),
        )


def build(target, directory):
    """Pack only the new build directory, never state or developer caches."""
    if (
        directory.name != "Zhiye"
        or directory.resolve().parent != target.resolve().parent
    ):
        raise ValueError("Expected portable/Zhiye")
    with zipfile.ZipFile(target, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(directory.rglob("*")):
            if (
                not path.is_file()
                or "__pycache__" in path.parts
                or path.suffix.lower() in (".pyc", ".pdb")
            ):
                continue
            member = path.relative_to(directory.parent)
            if member.parts[:3] == ("Zhiye", "runtime", "Scripts"):
                continue  # pip entry points refer to the absolute build path. Runtime uses python -m.
            archive.write(path, member.as_posix())


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path)
    parser.add_argument("--build", type=Path)
    args = parser.parse_args()
    if args.build:
        build(args.zip, args.build)
    print(json.dumps(verify(args.zip), indent=2))
