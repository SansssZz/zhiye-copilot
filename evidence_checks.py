"""Deterministic pre-generation checks independent of the evaluation datasets."""

import re
from collections import defaultdict
from difflib import SequenceMatcher
from pathlib import Path

# A matching value alone is not evidence for another attribute, intent, or population.
FIELDS = [
    r"押金|保证金|deposit",
    r"退费|退款|退还金额|退款金额|refund",
    r"罚金|罚款|滞纳金|penalty",
    r"违约金|取消费",
    r"手续费",
    r"服务费",
    r"补贴|补助|津贴|allowance",
    r"面额|面值|face value",
    r"预算|经费|budget",
    r"加急费|加急费用|加急收费",
    r"加班费|加班工资",
    r"口令|密码|密钥|验证码|passcode|password|\bcode\b",
    r"电话|手机号|联系电话|phone number",
    r"编号|代号|serial number",
    r"重量|多重|体重|weight",
    r"宽度|多宽|width",
    r"保修|包修|质保|warranty",
]
QUALIFIERS = [
    (
        r"(?<![个几少0-9])工作日|平日|weekdays?",
        r"周末|双休|weekends?",
        r"假日|节假|holidays?",
    ),
    (r"普通|常规|标准件", r"加急|紧急|加快"),
    (r"冬季|冬天|冬款", r"夏季|夏天|夏款"),
    (r"成人票|全价票", r"儿童票|小孩票", r"学生票"),
    (r"首班|第一班|最早一班", r"末班|最后一班|最晚一班"),
]
PRICE = re.compile(
    r"多少钱|多少元|价格|怎么收费|费用|单价|金额|面额|面值|how much|\b(?:cost|fee|charge|price)\b",
    re.IGNORECASE,
)
CLOCK = re.compile(r"几点|what time|opens? at|closes? at", re.IGNORECASE)
DURATION = re.compile(
    r"多久|多少(?:个)?(?:工作日|天|小时|分钟|月)|几天|期限|时限|周期|how long",
    re.IGNORECASE,
)
QUANTITY = re.compile(
    r"(\d+(?:\.\d+)?)\s*(个工作日|工作日|小时|分钟|个月|天|元|年|周|%)"
)
HOUR = re.compile(r"\d{1,2}[:：]\d{2}")
COST = re.compile(
    r"\d+(?:\.\d+)?\s*(?:元|美元|块钱)|[一二三四五六七八九十百千两]+元|免费|不收费|不收取|免收|\$\d+|free of charge",
    re.IGNORECASE,
)


def base_title(doc):
    return (
        re.sub(
            r"附录|补充说明|附件|细则|修订版|（.*?）|\(.*?\)",
            "",
            Path(doc["name"]).stem,
        )
        .casefold()
        .strip()
    )


def scope_docs(q, docs):
    # Retain alternative policies about the same topic, even when not ranked first.
    query = q.casefold()

    def anchor(doc):
        title = base_title(doc)
        m = SequenceMatcher(None, query, title, autojunk=False).find_longest_match()
        return title[m.b : m.b + m.size].strip()

    matches = [anchor(d) for d in docs]
    anchors = {
        m
        for m in matches
        if (len(m) >= 3 and re.search(r"[\u3400-\u9fff]", m)) or len(m.split()) >= 2
    }
    if not anchors:
        return docs
    return [
        d
        for d in docs
        if any(
            t in (base_title(d) + " " + d["section"] + " " + d["text"]).casefold()
            for t in anchors
        )
    ]


def find(pattern, text):
    return bool(re.search(pattern, text, re.IGNORECASE))


def compatible(q, line):
    for field in FIELDS:
        if find(field, q) and not find(field, line):
            return False
    if PRICE.search(q) and not COST.search(line):
        return False
    if CLOCK.search(q) and not (
        HOUR.search(line) or find(r"[\d一二三四五六七八九十]+点|\d+\s*(?:am|pm)", line)
    ):
        return False
    for group in QUALIFIERS:
        wanted = {i for i, p in enumerate(group) if find(p, q)}
        if not wanted:
            continue
        found = {i for i, p in enumerate(group) if find(p, line)}
        if found and not wanted.intersection(found):
            return False
        # An unqualified tariff cannot be assumed to apply to a special case.
        if (
            not found
            and (PRICE.search(q) or DURATION.search(q))
            and not find(r"无论|统一|均为|所有|一律", line)
        ):
            return False
    return True


def assess(q, options):
    # Compare different surface forms only inside a topic and a requested dimension.
    buckets = defaultdict(set)
    for _, doc, line in options:
        title = base_title(doc)
        if not title:
            continue
        if CLOCK.search(q):
            values = HOUR.findall(line)
            if len(values) == 1:
                buckets[title, "clock"].add(values[0].replace("：", ":"))
        for value, unit in QUANTITY.findall(line):
            if (PRICE.search(q) and unit == "元") or (
                DURATION.search(q) and unit not in ("元", "%")
            ):
                buckets[title, unit.removeprefix("个")].add(float(value))
    if any(len(values) > 1 for values in buckets.values()):
        return "conflict"
    return "ready" if options else "missing"
