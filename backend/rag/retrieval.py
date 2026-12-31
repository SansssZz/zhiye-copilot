import os
import re
from functools import lru_cache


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


BILINGUAL = {
    "仓库": "repository",
    "访问权限": "access permissions",
    "代码审查": "code review",
    "主分支": "main branch",
    "合并请求": "pull request",
    "入职": "onboarding",
    "年假": "annual leave",
    "请假": "time off",
    "考勤": "attendance",
    "补卡": "missed clock-in",
    "出差报销": "travel expenses",
    "审批": "approval",
    "重置密码": "password reset",
    "双重验证": "two-factor authentication",
    "备份": "backup",
    "恢复": "restore",
    "故障": "incident",
    "发布": "deployment",
}


def rewrite(q):
    expansion = [v for k, v in ALIASES.items() if k in q and v not in q]
    lexical = q + " " + " ".join(expansion)
    for cn, en in BILINGUAL.items():
        if cn in lexical and en not in q.lower():
            expansion.append(en)
        elif cn not in lexical and re.search(
            r"\b" + re.escape(en) + r"\b", q, re.IGNORECASE
        ):
            expansion.append(cn)
    return " ".join([q, *dict.fromkeys(expansion)])


@lru_cache(maxsize=1)
def cross(path):
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    return AutoTokenizer.from_pretrained(
        path, local_files_only=True
    ), AutoModelForSequenceClassification.from_pretrained(
        path, local_files_only=True
    ).eval()


def rerank(q, rows):
    import torch

    tokenizer, model = cross(os.environ["KB_RERANK"])
    features = tokenizer(
        [q] * len(rows),
        [r["section"] + " " + r["text"] for r in rows],
        truncation=True,
        padding=True,
        max_length=512,
        return_tensors="pt",
    )
    with torch.inference_mode():
        return model(**features).logits.flatten().tolist()
