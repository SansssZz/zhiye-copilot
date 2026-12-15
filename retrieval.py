import os
from functools import lru_cache

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

# Expand rather than replacing original terms, including identifiers.
ALIASES = {
    "上线": "生产发布",
    "口令": "密码",
    "笔记本": "办公电脑",
    "源代码": "仓库",
    "差旅": "出差报销",
    "休假": "请假",
    "在家工作": "远程办公",
    "主干": "主分支",
    "培训课程": "培训",
    "客户资料": "业务数据",
    "来宾": "访客",
    "凭据": "密钥",
    "事故": "故障",
    "副本": "备份",
    "开会": "会议室",
    "轮班": "值班",
}


def rewrite(q):
    return " ".join([q] + [v for k, v in ALIASES.items() if k in q and v not in q])


@lru_cache(maxsize=1)
def cross(path):
    return AutoTokenizer.from_pretrained(
        path, local_files_only=True
    ), AutoModelForSequenceClassification.from_pretrained(
        path, local_files_only=True
    ).eval()


@torch.inference_mode()
def rerank(q, rows):
    tokenizer, model = cross(os.environ["KB_RERANK"])
    features = tokenizer(
        [q] * len(rows),
        [r["section"] + " " + r["text"] for r in rows],
        truncation=True,
        padding=True,
        max_length=512,
        return_tensors="pt",
    )
    return model(**features).logits.flatten().tolist()
