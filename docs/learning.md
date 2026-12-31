# 跟着两次请求读代码

## 一、昨天的补卡申请

打开 [工作台](../frontend/main.tsx)，按顺序输入“帮我申请昨天补卡”和“地铁延误”。发送请求后，先观察响应中的 `path`、`skill`、`draft` 和 `budget.calls`，再读实现。某些步骤不必调用模型。

1. [FastAPI 入口](../backend/api/app.py) 取得登录身份，通过会话状态保留追问上下文。身份来自服务端，不能靠模型返回的工号授权。
2. [办公意图](../backend/business/office_intent.py) 区分查记录、咨询制度、请求办理与否定。规则不确定时，[办公分流](../backend/business/office.py) 可以按相似度补充只读技能，或在模型模式下使用受限分类。单凭向量相似度不能写入申请。
3. [表单](../backend/business/office_forms.py) 管理日期、原因与待补信息。LangGraph 在动作和核验之间推进，计划受技能列表和步数限制。日期校验通过本机 [MCP 服务](../backend/tools/office_mcp.py) 调用。草稿和正式申请有独立状态。
4. 提交需要用户操作。服务端再次检查申请人、当前状态、日期和角色。审批时在同一事务内更新申请和年假余额。可从 [MySQL 并发测试](../tests/test_mysql_v31.py) 查看重复批准、同日冲突以及最后一天余额争用的预期。

**练习**　把“帮我补卡”改成“只想了解补卡流程，先别提交”。比较两个响应和数据库草稿数量，再试一次未说明假别的请假请求。

## 二、新员工申请仓库权限

1. [文档库](../backend/rag/kb.py) 解析制度、记录版本和可见范围。[表格解析](../backend/rag/rag_ingest.py) 给 XLSX 内容保留行信息与表头。
2. 本地模型模式使用 BGE 和 Qdrant 召回语义相近的内容，BM25 保留原词匹配信号。RRF 按名次合并，避免直接比较两种评分的数值。[进阶排序](../backend/rag/retrieval.py) 只在配好相关模型时启用。
3. 命中的子块会按 [父块映射](../backend/rag/kb_parents.py) 补充邻近上下文。[证据处理](../backend/rag/rag_evidence.py) 与 [检查条件](../backend/rag/evidence_checks.py) 对来源、版本、引用和证据充分性做限制。文档只读，不作为执行工具的指令。
4. 回到 [问答服务](../backend/agents/serving.py) 和 [交互层](../frontend/main.tsx)，看引用折叠、用户反馈和报告。原文引用能被核实，仍需检查它是否回答了问题。具体例子见 [五道失败题](rag-diff.md)。

**练习**　用同一批文档比较纯向量与混合检索。先标定应命中的文档，再比较 Top-1 和耗时。开发题用于调整参数，新增未看过的问题留到配置固定后再评测。

## 并发与交付

- [请求执行](../backend/agents/runtime_v2.py) 和 [模型调用](../backend/models/local_model.py) 分别控制会话状态与模型资源。同一用户的多轮对话需要按序更新。不同会话能并行进入，不保证单机模型推理也能并行。
- [受限指标查询](../backend/tools/nlquery.py) 将允许的指标与分组转成参数化查询，不能把模型生成的任意 SQL 直接交给数据库。
- [任务队列](../backend/database/jobs.py) 使用 Redis 与 Celery。[容器验收](../scripts/compose_smoke.sh) 还会检查 Redis 暂停后的降级和重启后的数据。
- [Windows 窗口](../desktop/windows/) 和 [进程入口](../desktop/server.py) 负责启动后端、限制回环访问与退出清理。桌面使用独立模拟账号，网页模式仍要求登录。

若想从更小的代码量开始，可阅读 [V39.1 精简版学习路线](https://github.com/SansssZz/zhiye-copilot/blob/v39.1/docs/learning.md)。
