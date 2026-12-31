# 七天独立复现

建议每天留 45–60 分钟。先在空白纸上画出输入、输出和可能的失败，再读一个函数，最后关掉提示自己重写。前六天可用基础环境完成。下表的路径以仓库根目录为准。

## 第一天 · 一次请求如何到达后端

按 [启动说明](../README.md) 运行基础版，问「仓库访问由谁审批？」。对照 [前端](../web/main.tsx) 的 `send` 和 [后端](../app.py) 的 `chat`。浏览器提交问题与可选确认标识，服务端按会话读取草稿，再交给工作流。

打开 [接口文档](http://127.0.0.1:8767/docs) 试 `GET /api/info` 和 `POST /api/chat`。用普通窗口和隐私窗口分别查看「我的申请」。解释为什么服务端不在请求体里接收员工编号，以及为什么匿名会话仍不能替代员工身份认证。

## 第二天 · 为什么分两路检索

从 [Store.search](../kb.py) 跟到 [LexicalIndex.top 与 fuse](../kb_rank.py)。BM25 结合词频、稀有程度和文本长度打分，适合匹配具体术语。向量检索能找相似表达。基础版只用前者。模型版两路各取有限候选，再合并名次。

手算 `[甲,乙]` 和 `[乙,丙]`。第一名每次得 1/61，第二名得 1/62。乙在两路都出现，得分最高。独立实现 [tasks.py](../practice/tasks.py) 的 `fuse`，再写一条并列成绩的例子。

## 第三天 · 召回后还要查证什么

[父子块](../kb_parents.py) 允许检索命中短片段后补回上下文。只合并可证明存在重叠的同版本、同页、同章节内容，最多 8 个子块、1,400 字符。观察 [证据候选](../rag_evidence.py) 如何过滤候选，再看 [输出核验](../serving.py) 如何重新读取可见版本并核对原文。

独立实现 `supports`。试着让「每天开放至 21:30」回答「从哪天开始预约」。引文校验会通过，语义上仍缺少起始日期。写下一个必要的补充检查，并设计一道会被误伤的题。

## 第四天 · 什么时候该追问

阅读 [office.py](../office.py) 的 `route`、`fields`、`prepare`。LangGraph 每次请求只执行当前分支，跨轮信息保存在 SQLite 草稿里。比较「请假流程是什么？」和「帮我申请明天请假」。前者查制度，后者要先确认假别，不能擅自扣年假。

练习画出「申请 → 追问 → 补原因 → 改日期 → 取消」的状态表。标出每步有哪些字段，哪一步可以写正式记录。试试查询期间插入一个制度问题。

## 第五天 · 工具失败和重复点击

[客户端](../tools_mcp.py) 用标准输入输出启动 [本地 MCP 服务](../office_mcp.py)，发现允许的工具并调用日历。核验返回日期后才产生可确认的草稿。工具失败则停止。用户修改内容会更换确认标识，草稿 15 分钟过期。提交时检查当前会话的最新草稿，数据库唯一约束拦截同一会话、类型、日期的重复记录。

独立实现 `can_submit`。在 [测试](../tests/test_core.py) 里找 `test_replacement` 和 `test_duplicate`，说明旧按钮失效和同日重复提交分别由什么机制处理。练习将确认过期时间改成与当前时间相同，观察边界。

## 第六天 · 为什么评测要拆开

查看 [评测脚本](../scripts/eval_core.py) 的 `load`、`check`、`summary`。主题分组用来降低相近问题跨集合的风险。对有答案题检查来源、原文和必需字段，对无答案题检查是否安全拒答。实现 `score`，用 [五道失败题](changes.md) 解释为何要单列拒答。

```sh
python practice/check.py
# 完成后再对照
python practice/check.py --reference
python -m pytest -q
```

练习文件初始留空，第一次自测会提示待完成。参考答案在 [solutions.py](../practice/solutions.py)，只覆盖练习约定。练习检查和项目测试独立计数。

## 第七天 · 不看代码讲解

在自己的空目录用模拟文档、两组候选、一个草稿字典和一张 SQLite 表串起最小版本。先不用模型，验证三条路径。制度问题带出处，缺少假别先追问，重复确认只记录一次。再按首页运行本地模型开发集，对比其中一条回答的候选、引文与判分。没有本地权重也可以读 [已保存的结果](results/dev.json)。

合上电脑试答 [20 道问题](interview.md)。能具体说明一次失败、一个设计选择和一项尚未验证的假设后，再考虑扩展功能。

## 可选实验

- 修改前端时，用 Node 22 在 `web` 中执行 `npm ci` 和 `npm run build`。重新生成 `site/workspace.js` 后回到仓库根目录。浏览器测试需要 Chrome 和 Node 版 Playwright，可在根目录执行 `npm install --no-save --package-lock=false playwright` 后运行 `node scripts/browser.cjs`。测试使用临时数据与 18767 端口。
- 监控实验先安装 `python -m pip install -r requirements-extras.txt`，执行 `ZHIYE_METRICS=1 python app.py`。发一个请求，再访问本机 `/metrics`，查看 HTTP 状态和耗时。监控仅记录请求统计。
- 异步评测需要模型权重、扩展依赖和本机 Redis。仅在隔离的测试环境使用 6379 端口、数据库 9。执行 `python -m celery -A extensions.worker:app worker -P solo -l INFO`，在另一个激活相同环境的终端执行 `python -c "from extensions.worker import evaluate; evaluate.delay('dev')"`。结果写入 `data/eval` 下独立目录。默认问答不依赖队列。
