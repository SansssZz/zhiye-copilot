"""Read-only switches. Desktop launchers set these before importing FastAPI."""

import os


def preview():
    return os.getenv("KB_PROFILE") == "preview"


def desktop():
    return os.getenv("KB_DESKTOP") == "1"


def embedding_path():
    if os.getenv("KB_M3") == "1":
        return "data/m3"
    return os.getenv("ZHIYE_BGE", "data/bge")
