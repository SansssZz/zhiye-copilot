from contextvars import ContextVar

budget = ContextVar("budget", default=None)


class Exhausted(Exception):
    pass


def charge(state, n, limit):
    if state["calls"] >= 16 or state["used"] + n + limit > state["limit"]:
        raise Exhausted
    state["calls"] += 1
    state["used"] += n


def count_tokens(text):
    started = time.perf_counter()
    state = budget.get()
    with _model_slot:
        if state is not None:
            # Conversation history is tokenized before generate(), using this same lock.
            state["model_queue_ms"] = state.get("model_queue_ms", 0) + round(
                (time.perf_counter() - started) * 1000
            )
        return len(load()[0].encode(text, add_special_tokens=False))


import os
from functools import lru_cache

import torch
from transformers import AutoModelForCausalLM, AutoTokenizer


from devices import select_device


def device():
    return select_device(
        os.getenv("KB_DEVICE", "auto"),
        torch.cuda.is_available(),
        torch.backends.mps.is_available(),
    )


@lru_cache(maxsize=1)
def load():
    from huggingface_hub import snapshot_download

    name = snapshot_download("Qwen/Qwen3-1.7B", local_files_only=True)
    tokenizer = AutoTokenizer.from_pretrained(name, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(
        name, local_files_only=True, dtype="auto"
    ).eval()
    target = device()
    if target in ("cuda", "mps"):
        model.to(device=target, dtype=torch.float16)
    else:
        model.float()
    return tokenizer, model


import threading
import time

_model_slot = threading.RLock()


def generate(prompt, limit=80, usage=None):
    started = time.perf_counter()
    state = budget.get()
    with _model_slot:
        acquired = time.perf_counter()
        try:
            return _generate(prompt, limit, usage)
        finally:
            if state is not None:
                state["model_queue_ms"] = state.get("model_queue_ms", 0) + round(
                    (acquired - started) * 1000
                )
                state["model_ms"] = state.get("model_ms", 0) + round(
                    (time.perf_counter() - acquired) * 1000
                )


def _generate(prompt, limit=80, usage=None):
    tok, model = load()
    text = tok.apply_chat_template(
        [{"role": "user", "content": prompt}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=False,
    )
    ids = tok(text, return_tensors="pt").to(model.device)
    state = budget.get()
    if state is not None:
        charge(state, ids.input_ids.shape[1], limit)
    with torch.inference_mode():
        out = model.generate(**ids, max_new_tokens=limit, do_sample=False)
    if state is not None:
        state["used"] += out.shape[1] - ids.input_ids.shape[1]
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
