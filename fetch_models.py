"""Optional, only for new machines with network access."""

from huggingface_hub import snapshot_download

if __name__ == "__main__":
    snapshot_download(
        "BAAI/bge-small-zh-v1.5",
        local_dir="data/bge",
        allow_patterns=[
            "config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "vocab.txt",
            "model.safetensors",
        ],
    )
    snapshot_download(
        "Qwen/Qwen3-1.7B",
        allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja"],
    )
