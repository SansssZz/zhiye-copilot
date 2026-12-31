"""One-day leave and clock-in correction forms. No calls, storage or submission here."""

import re
from dataclasses import dataclass
from datetime import date, timedelta

TTL = 600

DAYS = {
    "前天": -2,
    "昨天": -1,
    "昨日": -1,
    "今天": 0,
    "今日": 0,
    "明天": 1,
    "明日": 1,
    "后天": 2,
    "後天": 2,
    "day before yesterday": -2,
    "yesterday": -1,
    "today": 0,
    "tomorrow": 1,
    "day after tomorrow": 2,
}
DATE = re.compile(
    r"(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)|(?:\d{4}年)?\d{1,2}月\d{1,2}[日号]|"
    + "|".join(map(re.escape, sorted(DAYS, key=len, reverse=True))),
    re.IGNORECASE,
)
UNSUPPORTED_DATE = re.compile(
    r"半天|[2-9两二三四五六七八九十多几]天|\d{2,}天|[上本下这]个?[周月星礼]|星期|周[一二三四五六日天]|"
    r"\d+\s*(?:天前|天后|[./月-]\d+|[日号])|昨晚|今晚|明早|今早|"
    r"\b(?:next|last|this)\s+(?:week|month)|\b(?:half|two|three|four|five|[2-9]|\d{2,})[- ]days?\b|"
    r"\b(?:mon|tues?|wed|thu(?:rs)?|fri|sat|sun)(?:day)?\b|"
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d",
    re.IGNORECASE,
)
REASON = re.compile(
    r"(?:原因(?:改成|改为|为|是)?|因为|理由(?:是)?|\breason(?: is)?\b|\bbecause(?: of)?\b|\bdue to\b)[：:\s]*(.*)",
    re.IGNORECASE,
)
EDIT = re.compile(
    r"(?:改为|改成|换成|改到|修改日期|日期改|原因改|改一下|改下|\b(?:change|move|reschedule|switch)\b)",
    re.IGNORECASE,
)
CANCEL = re.compile(
    r"(?:算了[，, ]*)?(?:请|帮我|直接|先|别了，)?(?:取消|撤销|撤回|作废|放弃|算了|不办了|不请了|不补了)(?:这[个份张笔次条项]|刚才的|我的)?(?:请假|补卡|年假|工单)?(?:申请|草稿|办理|吧)*"
    r"|(?:please )?(?:cancel|discard|never ?mind)(?: (?:it|that|this|my|the|current|latest|request|draft|application|leave|correction|ticket))*",
    re.IGNORECASE,
)
NEGATIVE = re.compile(
    r"不要|别帮|先别|不必|不用|无需|不需要|撤销|取消|撤回|只查|只想了解|仅查|别提交|不提交|暂不|先不|不想|不办|别取消|别撤|不取消|"
    r"\b(?:cancel|discard|do not|don['’]t|never|no need|only check|just (?:tell|check))\b",
    re.IGNORECASE,
)
NEW_TOPIC = re.compile(
    r"年假|请假|补卡|审批|同事|申请|工单|权限|仓库|工资|打卡记录|考勤记录|制度|报销|查询|查看|余额|培训|入职|"
    r"你好|谢谢|笑话|确认|提交|记忆|怎么|什么|多少|请问|[?？]|"
    r"\b(?:policy|ticket|leave|apply|salary|payroll|balance|submit|confirm|show|thanks|hello|how|what|when|who)\b",
    re.IGNORECASE,
)


def english(text):
    return bool(re.search(r"[a-zA-Z]{2}", text) and not re.search("[一-龥]", text))


@dataclass
class Form:
    kind: str
    day: str = ""
    reason: str = ""
    en: bool = False
    draft_id: str = ""
    expires: int = 0
    issue: str = ""
    needs_type: bool = False
    owner: str = ""

    def accepts(self, text):
        # Date corrections must cover a whole utterance, not a date in a question.
        if DATE.search(text) and re.fullmatch(
            r"(?:其实|应该|日期|时间|我说的|是|指的|的|那天|才对|才是|[，, ]|it|was|is|for|on|actually|the date|i meant)*",
            DATE.sub("", text).strip(" 。.!！"),
            re.IGNORECASE,
        ):
            return True
        if EDIT.search(text) and not re.search(
            r"[?？]|可不可以|能不能|如何|怎么", text
        ):
            return True
        if self.draft_id:
            return False
        if REASON.match(text) or DATE.fullmatch(text.strip(" 。.!！")):
            return True
        # A short free-text reason is valid only while the current form needs it.
        return (
            len(text) <= 100
            and not re.search(
                r"^(?:好[的吧]?|是的|明白|收到)[。！ ]*$|取消|可以了|^行$|再见|查一下|^ok(?:ay)?[!. ]*$|^(?:yes|no|sure|bye|done)[!. ]*$|\b(?:please|tell|find|send|read|list|why|which|can)\b",
                text,
                re.IGNORECASE,
            )
            and not NEW_TOPIC.search(text)
            and (not self.reason or bool(DATE.search(text)))
        )

    def prompt(self):
        if self.needs_type:
            return (
                "Which type of leave do you need? I can only draft one day of annual leave. Nothing has been submitted."
                if self.en
                else "你打算请哪种假？目前只能起草单日年假申请。确认假别前，我不会建单。"
            )
        if self.issue:
            return self.issue
        if not self.day:
            return (
                "Please give one date (YYYY-MM-DD) for this request."
                if self.en
                else "目前只支持单日年假。请提供一个日期，例如「明天」或 YYYY-MM-DD。"
            )
        if not self.reason:
            return (
                "Please provide the reason. Nothing has been submitted."
                if self.en
                else "请补充原因，例如「地铁延误」。不会自动提交。"
            )
        return ""


def resolve(token, today):
    token = token.lower()
    if token in DAYS:
        return today + timedelta(days=DAYS[token])
    if "月" in token:
        parts = list(map(int, re.findall(r"\d+", token)))
        if len(parts) == 2:
            parts.insert(0, today.year)
        return date(*parts)
    return date.fromisoformat(token)


def fill(kind, text, today, previous=None):
    """Bind relative dates on the turn on which they were stated, even across midnight."""
    form = Form(kind, en=english(text))
    if previous:
        form.day, form.reason, form.draft_id = (
            previous.day,
            previous.reason,
            previous.draft_id,
        )
        form.needs_type = previous.needs_type
        if not re.search(r"[a-zA-Z一-龥]", text):
            form.en = previous.en
    reason = REASON.search(text)
    # Keep dates in explanations out of the actual request date, e.g. sick yesterday.
    request = text[: reason.start()] if reason else text
    dates = DATE.findall(request)
    if reason:
        form.reason = reason[1].strip(" 。.！!")
    elif (
        previous
        and not previous.reason
        and not previous.needs_type
        and not EDIT.search(text)
    ):
        residue = DATE.sub("", text).strip("，, 。.！!")
        if residue not in ("", "一天", "一个工作日") and not NEW_TOPIC.search(residue):
            form.reason = residue
    unsupported = UNSUPPORTED_DATE.search(DATE.sub("", request))
    try:
        if unsupported or len(dates) > 1:
            raise ValueError
        if dates:
            form.day = str(resolve(dates[0], today))
        elif EDIT.search(text) and not reason:
            raise ValueError
        elif kind == "repair" and not previous:
            form.day = str(today)
        if form.day and kind == "leave" and form.day < str(today):
            form.issue = (
                "Leave cannot be in the past." if form.en else "不能申请过去的年假。"
            )
        if form.day and kind == "repair" and form.day > str(today):
            form.issue = (
                "A correction cannot be in the future."
                if form.en
                else "不能为未来的日期申请补卡。"
            )
    except ValueError:
        form.issue = (
            "Please specify exactly one valid date (YYYY-MM-DD)."
            if form.en
            else "仅支持一个有效日期，请用 YYYY-MM-DD 格式填写。"
        )
        if previous and not previous.reason and not reason:
            form.reason = ""
    if form.issue:
        form.day = ""
    return form


def type_choice(text):
    """Accept a type with optional slots, never a question about the type."""
    if re.search(
        r"[？?]|怎么|流程|如何|是否|余额|审批|进度|取消|不要|\b(?:how|can|what|not|don't|is it)\b",
        text,
        re.IGNORECASE,
    ):
        return False
    reason = REASON.search(text)
    request = DATE.sub("", text[: reason.start()] if reason else text)
    request = re.sub(r"[，,。.！! ]+", "", request).lower()
    return bool(
        re.fullmatch(
            r"(?:请|就|用|是|我要|选|休|申请|带薪|一天|的|改成|算|那就)*年(?:休)?假(?:吧|就行|即可|一天)?|(?:paid)?(?:annualleave|vacation)(?:please)?",
            request,
        )
    )
