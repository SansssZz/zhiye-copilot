import json
from pathlib import Path

from local_model import device, generate
from nlquery import understand

if __name__ == "__main__":
    out = []
    for q, m, g in [
        ("各模式的平均耗时", "latency", "mode"),
        ("每天的请求量", "requests", "day"),
        ("哪份文档被引用最多", "refs", "document"),
        ("不同模式的好评率", "helpful", "mode"),
        ("各模式消耗多少 tokens", "tokens", "mode"),
        ("按状态统计请求量", "requests", "status"),
        ("按模式统计拒答次数", "refusals", "mode"),
        ("各模式缓存命中率", "cache", "mode"),
    ]:
        p, n = understand(q, generate)
        out.append(
            {
                "question": q,
                "expected": [m, g],
                "actual": p.model_dump(),
                "attempt": n,
                "match": (p.metric, p.group) == (m, g),
            }
        )
    print(device(), sum(x["match"] for x in out), len(out))
    Path("versions/v4-results.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2)
    )
