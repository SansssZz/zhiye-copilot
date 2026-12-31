"""Deterministic office intent frame. Classification grants no write permission."""

import re
from dataclasses import dataclass

from backend.business.office_forms import NEGATIVE, REASON

ANNUAL = r"年假|年休(?:假)?|\b(?:annual leave|vacation)\b"
OTHER_LEAVE = r"(?:病|事|婚|丧|产|陪产|育儿|调休|护理)假|调休|\b(?:sick|medical|parental|unpaid|personal) leave\b"
LEAVE = (
    ANNUAL
    + "|"
    + OTHER_LEAVE
    + r"|请假|休假|假期|休息?.?天|\b(?:leave|time off|days? off|pto)\b"
)
PUNCH = r"补卡|补签|补打卡|补录考勤|补(?:一下|上|录)?(?:.{0,6}的)?(?:打卡|刷卡|签到|卡)|漏签|漏.{0,4}刷卡|考勤异常|\b(?:punch|correction|missed swipe|time entry|clock[ -]?(?:in|out))\b"
REQUEST = r"申请|办理|代办|帮忙|替我|帮我|给我|麻烦|提交|起草|补录|我要|我想|想休|^请(?!问)|\b(?:take|book|file|submit|request|draft|apply|need|want|correct|fix|help|like)\b"
INFO = r"如何|怎么|怎样|谁审批|手续|流程|政策|规则|规定|制度|条件|材料|讲讲|了解|需要什么|要什么|\b(?:how (?:do|to|can|should)|policy|procedure|who approves|requirements)\b"
STATUS = r"进度|状态|审批结果|到哪|批复|获批|怎么样了|下来[了没]|通过了|批了|批没|没批|等.{0,5}审批|有没有批|处理完|\b(?:status|approved|pending|processed|progress|signed off|under review)\b"
LOOK = r"查看|查[看查一询下]|看看|看下|看一[下眼]|查阅|查询|查下|核对|只看|只问|查我|\b(?:show|check|view|list|read|look up)\b"
CREATE_TICKET = r"(?:创建|新建|提交|开|建)(?:一?[个张份])?.{0,7}(?:工单|故障单)|报[个修]?故障|\b(?:open|create|file|submit|raise)\b.{0,20}\bticket\b"
ANNOUNCE = r"公告|通知|提醒|\b(?:announcement|notice|reminder)\b"
DRAFT = r"起草|草拟|撰写|写|拟[一份个张]|草稿|\b(?:draft|compose|write)\b"
EXTERNAL = r"(?:发(?:送)?|转发|代发|寄|回复).{0,8}(?:邮件|短信|微信|消息)|(?:发布|群发|发送)(?!了|过|的).{0,8}(?:公告|通知)|\b(?:send|email|e-mail|text|publish|post)\b|\bremind (?:me|us|them)\b|提醒我"
OFF_SCOPE = r"工资单|工资条|实发工资|薪资明细|IT-\d+|记住|查看记忆|清除记忆|密码|翻译|润色|payslip|payroll"


def hit(p, q):
    return bool(re.search(p, q, re.IGNORECASE))


@dataclass(frozen=True)
class Intent:
    domain: str
    action: str
    skill: str = ""

    @property
    def open(self):
        return self.domain == "unknown"


# Speech acts take precedence over embedded commands, even inside a reason.
META = r"举例|解释|含义|讨论|需求文档|页面设计|交互设计|示范|评审|教程|原型|语法|举个例|意思|假如|假设|如果|模拟一下|示例|翻译|改写|演示|咨询|询问|能否介绍|想知道|请教|能不能查|有哪些|需要做什么|\b(?:explain|translat(?:e|ion|ing)|discuss|design|demonstrate|tutorial|hypothetically|suppose|imagine|what if|example|meaning|describe|if i|tell me|walk me through|what does|is it possible)\b"
VETO = r"请勿|勿提交|不准|禁止|别[给提办创发]|不[要用必想]再|不[予得]|不能(?:提交|发起|申请|创建)|无需|暂缓|别急|不用办|还没决定|\b(?:stop|avoid|hold off|without submitting|not yet|not to|won't|wouldn't|shouldn't)\b"


def safe_action(text):
    # Do not let a model plan, report substep or slot continuation bypass this.
    return not (
        NEGATIVE.search(text)
        or hit(VETO, text)
        or hit(META, text)
        or hit(EXTERNAL, text)
        or hit(
            r'[“「『"](?:[^”」』"\n]{0,50})(?:申请|补卡|工单|apply|submit|request|ticket)',
            text,
        )
    )


def parse(text):
    # An explanation can mention other operations without requesting them.
    marker = REASON.search(text)
    q = text[: marker.start()] if marker and marker.start() > 0 else text

    def has(p):
        return hit(p, q)

    if has(r"总结|摘要|概括|提炼|summari[sz]e") and has(
        r"合同|文章|文件|contract|article"
    ):
        return Intent("delegate", "pass")
    # Separate a parenthetical request for attention from the command.
    # Explicit restrictions ("只查", "别办理") still apply to the entire text.
    q = re.sub(
        r"^(?:你好[，, ]*)?(?:麻烦|劳烦|请)(?:您|你)?(?:看下|看一下|帮忙看看)[，,、：:]\s*",
        "",
        q,
    )
    # Normalize time-off terms only for classification. Never rewrite actual form values.
    q = re.sub(r"\bpaid time off\b", "PTO", q, flags=re.IGNORECASE)
    if has(OFF_SCOPE):
        return Intent("delegate", "pass")
    if has(EXTERNAL) and not (
        has(ANNOUNCE) and has(r"发布[过了的]|最近|最新|上次|上周|previous|latest")
    ):
        return Intent("delivery", "unsupported")
    if has(ANNOUNCE):
        if has(DRAFT) and not has(LOOK) and safe_action(text):
            return Intent("announcement", "compose", "notify")
        if not has(r"假期|放假|节假日"):
            return Intent("announcement", "read")
    if has(
        r"质量报告|低分问题|问答报告|知识库.*周报|高频问题|请求量|调用次数|提问.*报告|quality report|negative ratings|queries by|request count"
    ):
        return Intent("metrics", "read", "report")
    leave, punch, info, lookup = map(has, (LEAVE, PUNCH, INFO, LOOK))
    if has(
        r"申请|工单|审批|交的单|提交过|请假|补卡|年假|\b(?:requests?|applications?|tickets?|leave|time off)\b"
    ) and (
        has(STATUS)
        or has(
            r"我的申请|我的工单列表|\bmy (?:submitted )?(?:applications|requests|tickets)\b"
        )
        or (
            lookup
            and has(r"申请[单表]?|提交的|工单列表")
            and not info
            and not has(r"余额|还剩|还能休")
        )
    ):
        return Intent("requests", "read", "list")
    if has(
        r"我的工号|员工编号|员工账号|账号.{0,5}身份|我的员工资料|本人资料|\bmy (?:basic )?employee (?:id|profile|number)\b|\bemployee (?:id|number)\b"
    ):
        return Intent("profile", "read", "employee")
    if has(
        r"(?:我的|本人|我签的)(?:劳动|雇佣|入职|聘用)?合同|my (?:employment )?contract"
    ):
        return Intent("contract", "read", "employee")
    if has(
        r"入职(?:指南|指引|第一天|手续|办理)|新[人来员工].{0,12}(?:入职|第一天|报到)|\b(?:onboarding|first day at work|new hires?)\b"
    ):
        return Intent("onboard", "read", "onboard")
    if has(r"放假|节假日|public holiday|假期安排|假期.*开始|加班|overtime"):
        return Intent("calendar", "policy", "policy")
    if has(
        r"假.{0,10}(?:余额|剩|可用|还有|多少天)|(?:剩|可用|还能休|多少天|还有).{0,10}假|可休天数|\b(?:annual leave|vacation|pto|leave)\b.*\b(?:left|balance|remaining|available|do i have)\b|\b(?:remaining|unused|available) (?:annual leave|vacation|pto)\b"
    ):
        return Intent("leave", "balance", "balance")
    if leave and punch and not info and not lookup and not has(STATUS):
        return Intent("mixed", "clarify")
    if leave and info:
        return Intent("leave", "policy", "policy")
    if has(
        r"打卡记录|我的考勤|出勤|(?:我|今天|今日|本人).{0,5}(?:是否|有没有)?(?:打卡|签到)(?:了吗|了没|成功了吗|没有)|几点.{0,3}(?:打卡|签到|签的到)|今天几点到|(?:打卡|签到).{0,5}(?:时间|记录)|check[ -]?in time|attendance record|when did i arrive"
    ) and not has(r"补卡|补录"):
        return Intent("punch", "read", "attendance")
    if has("迟到|早退|全勤|晚到|漏签|漏打卡|晚打卡|late arrival") and (
        info or has(META) or not punch
    ):
        return Intent("punch", "policy", "policy")
    if not safe_action(text) or info or lookup:
        if punch and (info or has("制度|规定")):
            return Intent("punch", "policy", "policy")
        if not safe_action(text) and (punch or leave or has(CREATE_TICKET)):
            return Intent("control", "stop")
    else:
        if has(CREATE_TICKET):
            return Intent("it", "create", "ticket")
        if (
            punch
            and (has(REQUEST) or has(r"补卡申请|^补卡[，, ]*$|记录补上"))
            and not has(r"忘.{0,6}打卡怎么办")
        ):
            return Intent("punch", "create", "repair")
        if leave and (has(REQUEST) or has("年假申请")):
            if has(OTHER_LEAVE):
                return Intent("leave", "unsupported")
            if not has(ANNUAL):
                return Intent("leave", "clarify")
            return Intent("leave", "create", "leave")
    if has(
        r"迟到|晚到|晚点来|全勤|补卡|早退|考勤异常|晚打卡|漏打卡|忘.*打卡|(?:上班|到岗).*晚|late arrival|arriv(?:e|ing|ed) late|attendance policy"
    ):
        return Intent("punch", "policy", "policy")
    if has(r"\b(?:clock[ -]?in|punch in)\b"):
        return Intent("punch", "read", "attendance")
    if has(r"联系方式|通讯录|分机|手机号|contact .*(?:employee|worker|colleague)"):
        return Intent("directory", "unsupported")
    if has(r"缴纳|缴费|支付|代付|转账|\bpay\b"):
        return Intent("payment", "unsupported")
    if has(
        r"调薪|转岗|离职|举报|投诉|会议室|预订|预约|订票|订一张|订机票|报销申请"
    ) and not (info and has(r"会议室|预订|预约")):
        return Intent("service", "unsupported")
    if leave or punch or has("工单|通知|申请"):
        return Intent("delegate", "pass")
    return Intent("unknown", "fallback")


def boundary(frame, q, en):
    """Return an honest next step when the requested field or connector is absent."""
    if frame.domain == "mixed":
        return (
            "Which should we handle first, leave or attendance?"
            if en
            else "涉及请假和补卡，你想先办哪一项？我还没有创建草稿。"
        )
    if frame.domain == "announcement" and frame.action == "read":
        return (
            "I can't read the announcement feed. Paste a notice here and I can summarize it."
            if en
            else "我看不到实时公告。请到公司公告栏查看最新通知，也可以贴出通知内容，我帮你提取重点。"
        )
    if frame.domain == "control":
        return (
            "I haven't started a request. You can ask about the process first."
            if en
            else "没有发起申请。你可以先查询办理流程。"
        )
    if frame.domain == "directory":
        return (
            "I don't have access to the staff directory. Please use the internal directory."
            if en
            else "我没有员工通讯录权限，无法查询他人的联系方式。建议通过内部通讯录或项目负责人联系。"
        )
    if frame.domain == "payment":
        return (
            "I cannot make payments or transfers. Please use the official payment channel."
            if en
            else "我无法代为支付或转账。请使用对应的官方缴费渠道，不要在对话里提供支付信息。"
        )
    if frame.domain == "service":
        if hit("举报|投诉", q):
            return "我无法受理举报或保证匿名。请通过公司公布的合规渠道联系，避免在这里披露身份信息。"
        if hit("调薪|转岗|离职", q):
            return "这项人事业务还没有接入，无法直接发起。建议向人事确认申请入口和所需材料。"
        if hit("会议室", q):
            return "我没有会议室预约权限，未发起预订。你可以在知识库中搜索「会议室预订」，核对预约方式和所需信息。"
        return "这项代办服务尚未接入，没有发起任何操作。请前往相应业务系统办理。"
    return ""
