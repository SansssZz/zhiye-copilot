"""Download local weights explicitly. Importing this module never accesses the network."""

import argparse

BGE_FILES = (
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "vocab.txt",
    "model.safetensors",
)
QWEN = "Qwen/Qwen3-1.7B"


def main():
    from huggingface_hub import snapshot_download

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bge-only", action="store_true", help="只下载检索测试所需的 BGE"
    )
    args = parser.parse_args()
    snapshot_download(
        "BAAI/bge-small-zh-v1.5", local_dir="data/bge", allow_patterns=list(BGE_FILES)
    )
    if not args.bge_only:
        snapshot_download(
            QWEN, allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"]
        )


if __name__ == "__main__":
    main()
