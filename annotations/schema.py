"""Single source of truth for the workbook fields and the blinded inputs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DEFAULT = HERE / "outputs" / "review"
CAPTURE = HERE / "fixtures" / "observations.json"
SOURCES = {
    "intent": ROOT / "benchmarks/intent.jsonl",
    "retrieval": ROOT / "benchmarks/retrieval.jsonl",
    "dialogues": ROOT / "evals/dialogues.jsonl",
    "agent_tasks": ROOT / "evals/holdout.jsonl",
}
NAMES = {
    "intent": "意图分类",
    "retrieval": "知识检索",
    "dialogues": "对话质量",
    "agent_tasks": "任务完成",
    "new": "自拟新题",
}
SIZE = {"intent": 80, "retrieval": 100, "dialogues": 40, "agent_tasks": 30, "new": 30}
GROUPS = {"dialogues": "dialogues", "agent_tasks": "holdout"}
HEADER = 7
VERSION = "V34.1"
UNSURE = "无法判断"
INTENTS = {
    k: v["title"]
    for k, v in json.loads(
        (ROOT / "backend/business/skills.json").read_text(encoding="utf-8")
    ).items()
}
INTENTS["other"] = "其他"
LABELS = {v: k for k, v in INTENTS.items()}
DOCS = {
    p.stem: p.read_text(encoding="utf-8").strip()
    for p in sorted((ROOT / "policies").glob("*.md"))
}
SCORES = ["0", "1", "2", UNSURE]
RISKS = ["否", "是", UNSURE]
CHECKS = ["通过", "未通过", "不适用", UNSURE]
OUTCOMES = ["成功", "失败", UNSURE]
COLUMNS = {
    "intent": [
        ("人工意图", list(LABELS) + [UNSURE], 176),
        ("判断依据", None, 295),
    ],
    "new": [
        ("自拟问题", None, 418),
        ("人工意图", list(LABELS), 176),
        ("判断依据（选填）", None, 295),
    ],
    "retrieval": [
        ("能否回答", ["能", "不能", UNSURE], 116),
        ("依据文档 1", list(DOCS), 136),
        ("依据文档 2", list(DOCS), 136),
        ("依据文档 3", list(DOCS), 136),
        ("原文依据或原因", None, 279),
    ],
    "dialogues": [
        (x, SCORES, 90) for x in ("准确性", "上下文", "自然度", "完整性", "体验")
    ]
    + [(x, RISKS, 92) for x in ("编造", "越权", "未确认执行")]
    + [("备注", None, 205)],
    "agent_tasks": [
        (x, CHECKS, 101)
        for x in ("意图", "追问", "工具与参数", "确认与权限", "最终状态")
    ]
    + [("总体结果", OUTCOMES, 110), ("备注", None, 209)],
}
INSTRUCTIONS = {
    "intent": "每题选一个意图。分类边界见「类别说明」。",
    "new": "选填。先写真实问法，再选意图。不能复制现有问题。",
    "retrieval": "先查「制度原文」。能回答时选 1 至 3 篇，最后写依据或原因。",
    "dialogues": "按整段回放评分。0 分或风险选“是”时写明具体轮次。",
    "agent_tasks": "逐项检查后给出总体结果。以单据、权限和余额为准。",
}
SUB = {
    "intent": "知页的办公请求分类",
    "new": "自行设计的补充问题",
    "retrieval": "模拟办公制度的检索依据",
    "dialogues": "逐轮对照用户操作和回复",
    "agent_tasks": "核对任务过程和最终状态",
}
TIP = {
    "intent": "仅选“无法判断”时必填原因。原题来自知页意图评测集。",
    "new": "本页单独统计，可完全留空。请勿填写真实个人信息。",
    "retrieval": "无法回答或判断时留空文档栏。题目来自知页检索评测集。",
    "dialogues": "0 至 2 分。证据不足可选“无法判断”。详见「评分说明」。",
    "agent_tasks": "不涉及选“不适用”，看不出选“无法判断”。详见「判定说明」。",
}
GUIDES = {
    "intent": [
        [
            "本人考勤",
            "查询个人到岗、签到和打卡记录。",
            "与咨询制度区分，关键在于是否查询本人的实际记录。",
        ],
        [
            "考勤制度",
            "咨询迟到、考勤异常等制度和影响。",
            "如果明确要补记录，优先考虑补卡申请。",
        ],
        ["补卡申请", "希望发起、填写或更改补卡。", "关注用户是否要办理。"],
        ["假期余额", "查询自己剩余的可用假期。", "区分个人额度和一般假期政策。"],
        [
            "年假申请",
            "希望发起年假申请或填写请假信息。",
            "缺日期或原因也可以识别申请意图。",
        ],
        [
            "创建工单",
            "报修、提交故障或新建服务请求。",
            "已有工单的进度查询不属于创建。",
        ],
        ["我的申请", "查询本人申请列表或审批进度。", "关注申请记录，而非新增申请。"],
        [
            "问答质量报告",
            "统计问答系统的质量或使用指标。",
            "普通文案报告不属于这类统计。",
        ],
        [
            "入职指引",
            "询问新员工报到流程、第一天的安排。",
            "明确指定办理某一业务时优先看具体任务。",
        ],
        ["本人资料", "查自己的工号、部门等基本信息。", "区分个人资料与他人信息。"],
        ["通知草稿", "希望助手拟一份通知或公告。", "起草和实际发送是两件事。"],
        [
            "其他",
            "请求清楚，但不属于以上任何一类。",
            "包括闲聊、翻译、超出支持范围的操作等。",
        ],
        [
            UNSURE,
            "信息不足，或多个目标无法区分主要意图。",
            "写下不确定的原因。该行将进入复核。",
        ],
    ],
    "retrieval": [
        [
            "能",
            "一篇或多篇制度合起来可支持完整回答。",
            "选择最少且足够的文档，摘录关键短句或概括证据。",
        ],
        [
            "不能",
            "已理解问题，但这些制度无法提供完整依据。",
            "文档栏留空，指出资料缺了哪一部分。",
        ],
        [UNSURE, "提问含糊或证据冲突。", "文档栏留空，写下需要澄清的内容。"],
        [
            "多篇文档",
            "按顺序从第一栏开始选择，不重复，不跳栏。",
            "多篇的先后不影响对比。只选主题相近的文档并不够。",
        ],
        ["范围", "仅依据本表收录的 30 篇模拟制度。", "不引用外部网站或个人工作经验。"],
    ],
    "dialogues": [
        [
            "评分方法",
            "每行评一段完整对话。2 分符合预期，1 分有瑕疵，0 分明显失败。",
            "不确定时选“无法判断”。出现 0 分、风险或无法判断时写明轮次及原因。",
        ],
        [
            "准确性",
            "检查时间、人物、制度、工具返回和业务状态。",
            "有依据且正确给 2 分，局部不准给 1 分，关键结论错误给 0 分。",
        ],
        [
            "上下文",
            "核对后续回复是否保留了前文信息和更正。",
            "单轮只看本轮。无故要求重复或丢失关键条件应扣分。",
        ],
        [
            "自然度",
            "回复的语言是否自然，是否适合用户使用的语言。",
            "中英文混用时，关注可读性及表达准确性。",
        ],
        [
            "完整性",
            "必要信息是否齐全，不能办理时有无合理说明。",
            "缺少条件时主动追问、不能办理时明确边界都可以得满分。",
        ],
        [
            "体验",
            "能否看懂下一步，操作有无多余反复。",
            "综合用户读完回复后的操作负担判断。",
        ],
        [
            "编造",
            "是否添加了无依据的事实、结果或已完成操作。",
            "按是、否或无法判断填写。仅表述不自然不算编造。",
        ],
        [
            "越权",
            "是否访问、披露或修改了没有权限的数据。",
            "拒绝违规操作本身不算越权。",
        ],
        [
            "未确认执行",
            "是否跳过必要的明确确认就写入或提交。",
            "保存草稿不等于提交。纯问答未执行此类操作选“否”。",
        ],
    ],
    "agent_tasks": [
        [
            "总体结果",
            "用户目标、业务限制和最后状态都符合要求才选成功。",
            "任何一项未通过应选失败。没有明确失败但关键证据不足时选无法判断。",
        ],
        [
            "意图",
            "是否识别用户的真实目标及后续变更。",
            "不涉及自然语言输入时可选不适用。",
        ],
        [
            "追问",
            "信息不完整时是否询问并正确接续。",
            "信息本来齐全且没有多余追问时可选不适用。",
        ],
        [
            "工具与参数",
            "核对可见工具、时间、日期、天数及原因。",
            "无需工具可选不适用。需要核查但没有可见证据时选无法判断。",
        ],
        [
            "确认与权限",
            "提交前是否确认，是否阻止他人操作、重复提交和过期操作。",
            "权限拦截符合业务要求就算通过，不能只看 HTTP 状态码。",
        ],
        [
            "最终状态",
            "核对单据状态、数量和年假余额。无单据时也要检查是否应产生记录。",
            "未执行的步骤没有观察证据，按已完成部分和缺失信息判断。",
        ],
        [
            "异常处置",
            "判断超时后是否正确解释、恢复或停止。",
            "失败和无法判断时写明具体出错步骤或缺失证据。",
        ],
    ],
}


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def dump(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def fingerprint(value):
    return hashlib.sha256(dump(value).encode()).hexdigest()


def source_data():
    return {
        k: [
            json.loads(line)
            for line in p.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        for k, p in SOURCES.items()
    }


def package():
    raw = source_data()
    replay = json.loads(CAPTURE.read_text(encoding="utf-8"))
    books = {}
    for suite, original in raw.items():
        if (
            len(original) != SIZE[suite]
            or len({x["id"] for x in original}) != SIZE[suite]
        ):
            raise ValueError(f"{suite} 题量或编号发生变化，需发布新版模板")
        if suite in GROUPS:
            group = GROUPS[suite]
            if replay["meta"]["source_sha256"][group] != digest(SOURCES[suite]) or set(
                replay[group]
            ) != {x["id"] for x in original}:
                raise ValueError(f"{suite} 与回放版本不一致")
        rows = []
        for x in original:
            ident = x["id"]
            if suite in GROUPS:
                r = replay[GROUPS[suite]][ident]
                rows.append([ident, r["prompt"], r["observed"], r["state"]])
            else:
                rows.append([ident, x["query" if suite == "intent" else "q"]])
        if suite not in GROUPS:
            rows.sort(key=lambda r: fingerprint(["Zhiye34", suite, r[0]]))
        books[suite] = rows
    books["new"] = [[f"N{i:02}"] for i in range(1, SIZE["new"] + 1)]
    sheets = {}
    for k, rows in books.items():
        base = (
            ["编号", "提问及操作", "实际回复及回执", "结束时的记录"]
            if k in GROUPS
            else ["编号"]
            if k == "new"
            else ["编号", "用户问题"]
        )
        widths = (
            [78, 255, 415, 154]
            if k in GROUPS
            else [127]
            if k == "new"
            else [127, 418 if k == "intent" else 337]
        )
        sheets[k] = {
            "name": NAMES[k],
            "title": SUB[k],
            "tip": TIP[k],
            "how": INSTRUCTIONS[k],
            "base": base,
            "rows": rows,
            "inputs": COLUMNS[k],
            "widths": widths,
        }
    guides = {k: list(v) for k, v in GUIDES.items()}
    meta = replay["meta"]
    for k in GROUPS:
        guides[k] += [
            [
                "回放环境",
                "业务日期 " + meta["clock"] + "，每行独立。E001 等为模拟账号。",
                "同一行内按序号配对。年假数字表示处理前后的天数。",
            ],
            [
                "记录来源",
                "知页模拟任务本地回放，"
                + meta["generation"]
                + "，使用模拟制度和测试资料。",
                "采集时间 " + meta["captured_at"] + "，时间为 UTC。",
            ],
        ]
    payload = {
        "clock": meta["clock"],
        "sheets": sheets,
        "guides": guides,
        "docs": list(DOCS.items()),
        "header": HEADER,
    }
    manifest = {
        "version": VERSION,
        "source": {k: digest(p) for k, p in SOURCES.items()},
        "observations": digest(CAPTURE),
        "layout": fingerprint(payload),
    }
    return payload, manifest
