# Fictional internal policies, paired with a development and a separate evaluation query.
records = """仓库访问|新员工通过研发门户提交仓库访问申请，填写仓库名称、访问理由和所需权限，由仓库负责人审批。|谁审批仓库访问？|刚入职想看源代码找谁开权限？
账号恢复|忘记密码时，通过统一身份平台申请重置。|忘记密码怎么办？|登录口令丢了去哪里重设？
发布审批|生产发布由值班负责人审批。申请人需要提交回滚方案和测试记录。|谁审核生产发布？|上线前需要准备什么材料？
测试环境|测试环境由研发门户分配，闲置三天后自动回收。|测试环境多久回收？|测试机器一直没人用能保留几天？
出差报销|出差返回后十个工作日内向财务提交电子发票和行程单。|出差报销提交什么？|差旅回来多久要交票据？
密钥轮换|服务密钥每九十天轮换一次，通过密钥中心更新。|服务密钥如何更新？|应用凭据多久换一次？
故障升级|一级故障须在五分钟内通知值班经理。|一级故障通知谁？|严重事故几分钟内要上报？
设备申领|办公电脑由直属主管批准后向 IT 服务台领取。|电脑在哪里领取？|入职领笔记本由谁批准？
日志保留|应用日志保存三十天，审计日志保存一年。|审计日志保存多久？|应用运行记录多久会清理？
请假流程|请假须在考勤系统提交，由直属主管审批。|请假在哪提交？|休假申请要谁同意？
代码评审|合并主分支前必须有两名维护者通过代码评审。|代码评审需要多少人？|主干合并最少几人签字？
数据库备份|数据库每天凌晨两点执行备份，保留七天。|数据库几点备份？|数据库副本能保留多久？
值班交接|每周一上午十点在工单系统更新值班交接记录。|值班在哪交接？|轮班交接定在星期几？
会议室预订|通过企业日历预约会议室，最多提前十四天。|会议室通过什么预约？|开会的房间可以提前几天订？
远程办公|远程办公需要主管批准并使用公司 VPN。|远程办公要求是什么？|在家工作要用什么网络连接？
采购申请|采购金额超过五千元须追加部门经理审批。|采购超过多少元需加签？|买六千元设备需要谁额外批准？
版本回滚|发布异常时由值班负责人触发回滚，恢复上一稳定版本。|回滚谁执行？|上线失败后恢复到哪个版本？
访客登记|访客须由接待人在前台登记并领取临时卡。|访客如何登记？|外部来宾去哪里领卡？
培训安排|新员工须在入职两周内完成信息安全培训。|安全培训期限？|新人入职多久要学完信息安全课程？
数据导出|导出业务数据需先通过数据负责人审批，再执行脱敏。|数据导出审批人？|客户资料下载前要经过哪些步骤？"""
cases = [line.split("|") for line in records.splitlines()]


def seed(store):
    if store.db.execute("SELECT count(*) FROM docs").fetchone()[0]:
        return
    for title, text, *_ in cases:
        store.put(title + ".md", ("## " + title + "\n" + text).encode())
    store.put("内部演练.md", "内部演练代号是雪松。".encode(), "admin")


def install_policies(store):
    """One-time additive migration. Never replace custom, retired or restored files."""
    from pathlib import Path
    import hashlib

    base = Path(__file__).resolve().parents[2] / "policies"
    policies = sorted(base.glob("*.md"))
    if len(policies) != 30:
        raise RuntimeError("缺少模拟制度，请检查 policies 目录。")
    legacy = {
        t + ".md": hashlib.sha256(("## " + t + "\n" + v).encode()).hexdigest()
        for t, v, *_ in cases
    }
    store.db.execute(
        "CREATE TABLE IF NOT EXISTS seed_history(release_id VARCHAR(32) PRIMARY KEY)"
    )
    if store.db.execute(
        "SELECT 1 FROM seed_history WHERE release_id=?", ("policies-v26",)
    ).fetchone():
        return
    rows = {
        r["name"]: r for r in store.db.execute("SELECT * FROM docs ORDER BY version")
    }
    for path in policies:
        prior = rows.get(path.name)
        if prior is None or (
            prior["version"] == 1
            and prior["active"]
            and prior["scope"] == "public"
            and prior["digest"] == legacy.get(path.name)
        ):
            store.put(path.name, path.read_bytes())
    if "内部演练.md" not in rows:
        store.put("内部演练.md", "内部演练代号是雪松。".encode(), "admin")
    with store.db:
        store.db.execute(
            "INSERT INTO seed_history(release_id) VALUES(?)", ("policies-v26",)
        )
