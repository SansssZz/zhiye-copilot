"""先独立实现，再运行 python practice/check.py。输入示例在 check.py 中。"""


def fuse(dense, lexical):
    """各路内部无重复。按 RRF 降序返回 ID，用首次出现顺序打破平局，常数 60。"""
    raise NotImplementedError


def supports(doc, claim):
    """核对 source_id、版本和非空逐字引文，返回 bool。"""
    raise NotImplementedError


def can_submit(draft, user, token, now):
    """草稿归属本人、已准备、凭据非空且匹配、尚未过期才放行。"""
    raise NotImplementedError


def score(rows):
    """返回 (通过数, 总数, 正确拒答数, 应拒答数)。rows 是 (应拒答, 实际拒答, 回答正确) 列表。"""
    raise NotImplementedError
