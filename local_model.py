import os
from functools import lru_cache

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer


def device():
    return (
        "mps"
        if os.getenv("KB_DEVICE", "auto") != "cpu" and torch.backends.mps.is_available()
        else "cpu"
    )


@lru_cache(maxsize=1)
def load():
    from huggingface_hub import snapshot_download

    name = snapshot_download("Qwen/Qwen3-1.7B", local_files_only=True)
    tokenizer = AutoTokenizer.from_pretrained(name, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(
        name, local_files_only=True, dtype="auto"
    ).eval()
    if device() == "mps":
        model.to(device="mps", dtype=torch.float16)
    return tokenizer, model


def generate(prompt, limit=80, usage=None):
    tok, model = load()
    text = tok.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    ids = tok(text, return_tensors="pt").to(model.device)
    with torch.inference_mode():
        out = model.generate(**ids, max_new_tokens=limit, do_sample=False)
    if usage is not None:
        usage.append(
            {
                "input": ids.input_ids.shape[1],
                "output": out.shape[1] - ids.input_ids.shape[1],
            }
        )
    return tok.decode(
        out[0, ids.input_ids.shape[1] :], skip_special_tokens=True
    ).strip()


if __name__ == "__main__":
    torch.set_num_threads(4)
    print(
        generate(
            "根据资料回答：新员工在哪申请仓库权限？资料：新员工通过研发门户申请。", 20
        )
    )
