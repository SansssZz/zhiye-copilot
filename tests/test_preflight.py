import json

from preflight import missing, qwen_missing


def test_absent_and_empty(tmp_path):
    (tmp_path / "empty").touch()
    (tmp_path / "ok").write_text("ok")
    assert missing(tmp_path, ["absent", "empty", "ok"]) == ["absent", "empty"]


def test_qwen_shards(tmp_path):
    for name in (
        "config.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "a.safetensors",
    ):
        (tmp_path / name).write_text("ok")
    index = tmp_path / "model.safetensors.index.json"
    index.write_text(
        json.dumps({"weight_map": {"a": "a.safetensors", "b": "b.safetensors"}})
    )
    assert qwen_missing(tmp_path) == ["b.safetensors"]
    (tmp_path / "b.safetensors").write_text("ok")
    assert not qwen_missing(tmp_path)
    index.write_text("{")
    assert qwen_missing(tmp_path) == [index.name]

def test_qwen_single_file(tmp_path):
    (tmp_path / "config.json").write_text("{}")
    (tmp_path/"tokenizer_config.json").write_text("ok")
    (tmp_path/"model.safetensors").write_text("ok")
    assert qwen_missing(tmp_path) == ["tokenizer.json"]
    (tmp_path/"tokenizer.json").write_text("ok")
    assert qwen_missing(tmp_path) == []
