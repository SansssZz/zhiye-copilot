# 架构与技术选型

```mermaid
flowchart TD
    UI[浏览器工作台] --> API[FastAPI · JWT 与角色校验]
    API --> Supervisor --> Planner
    Planner --> Gate{三项任务}
    Gate -->|是| Approve[确认计划]
    Approve --> Dispatch
    Gate -->|否| Dispatch{逐项分派}
    Dispatch --> Knowledge --> Hybrid[BM25 + Qdrant + RRF + 可选重排]
    Hybrid --> Draft[Qwen 选段与生成]
    Draft --> Verifier
    Dispatch --> SQL[受控 SQL 编译器] --> Analysis --> Verifier
    Dispatch --> Tool[模拟工单] --> Verifier
    Verifier -->|无依据或超时| Retry[扩展词重检或有限重试] --> Dispatch
    Verifier -->|完成| Result[结果汇总与会话更新]
    API --> Media[PDF / Vision OCR / 表格 / Qwen3-VL]
    Media --> Hybrid
    API --> Store[(MySQL 或 SQLite)]
    API --> Queue[Redis / Celery] --> ETL[PySpark / Parquet / chDB]
    API --> Metrics[Prometheus] --> Grafana
```

|取舍|实现与局限|
|---|---|
|本地检索|Qdrant 本地文件便于单机复现。先按角色取可见 ID，两条召回通道都只处理这些 ID。全量扫描和进程锁限制吞吐。|
|向量与排序|独立 M3 索引防止不同维度混写。BM25 保留专名匹配，RRF 规避分数尺度差异。交叉编码只处理前十名，换取精度时需同时检查延迟。|
|工具执行|模型挑选工具，参数绑定原问题。角色由 API 注入。SQL 只允许预定义指标与分组。LangGraph 状态更新可检查，MCP 供外部客户端只读调用。|
|图文|OCR 和可选视觉描述复用文本索引。视觉问答按需加载独立子进程，启动较慢。未实现原生跨模态向量。|
|业务与分析|MySQL 保存事务记录，Redis 只缓存计划，不缓存已授权的业务数据。Worker 的统计作业按角色取快照，分层文件临时保存。|
|运行边界|角色令牌面向演示，非真实租户。只在受信任的本机使用模拟文档，勿把管理 API、指标或原始文件公开。|
