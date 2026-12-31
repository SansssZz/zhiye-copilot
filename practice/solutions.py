"""教学参考。实际服务还处理可见范围、事务、来源组合等。"""


def fuse(dense, lexical):
    scores = {}
    for channel in (dense, lexical):
        for rank, key in enumerate(channel, 1):
            scores[key] = scores.get(key, 0) + 1 / (60 + rank)
    return sorted(scores, key=scores.get, reverse=True)


def supports(doc, claim):
    return bool(
        doc["id"] == claim["source_id"]
        and doc["version"] == claim["version"]
        and claim["quote"].strip()
        and claim["quote"] in doc["text"]
    )


def can_submit(draft, user, token, now):
    return bool(
        draft
        and draft["user"] == user
        and draft["ready"]
        and token
        and draft["id"] == token
        and draft["expires"] > now
    )


def score(rows):
    passed = correct = expected = 0
    for need_refusal, refused, valid_answer in rows:
        if need_refusal:
            expected += 1
            correct += int(refused)
            passed += int(refused)
        else:
            passed += int(not refused and valid_answer)
    return passed, len(rows), correct, expected
