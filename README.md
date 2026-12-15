# 知页 · Zhiye Copilot

**V23 本地工作台**　[八项升级与复现](versions/V16-V23.md) · [外部模型与本机 API](docs/API-SETUP.md) · [分项测试](versions/benchmark.json)
[项目技术报告](docs/REPORT.md) · [工作台截图](site/workspace.png)

**工号登录**　[首次登录与账号说明](versions/V15.md)。工作台已改用工号和密码，旧版令牌说明只适用于历史版本或兼容脚本。
[在线体验](https://sanssszz.github.io/zhiye-copilot/) · [28 秒演示](site/demo.mp4) · [系统架构](docs/ARCHITECTURE.md) · [API](docs/API.md)

面向研发团队的本地知识助手。试问“新员工申请仓库权限由谁审批？”，核对原文，再输入“工单 IT-101？各模式请求量？”查看工单状态和数据摘要。演示使用虚构制度和模拟工单。公开网页只在浏览器内返回匹配原文和评测结果。

## 版本与证据

|版本|重点|复现材料|
|---|---|---|
|V9|混合检索与消融|[方法](versions/V9.md) · [逐题数据](versions/retrieval.json)|
|V10|LangGraph 工具协作与确认|[计划和失败分支](versions/V10.md)|
|V11|限流、缓存、观测与压测|[实验设计](versions/V11.md) · [原始数据](versions/performance.json)|
|V12|图文问答与原文区域|[PDF 示例步骤](versions/V12.md)|
|V13|构建、测试、演示|[交付说明](versions/V13.md)|
|V14|多轮对话、预算、偏好与受限决策|[复现步骤](versions/V14.md) · [对话评测](versions/chat-eval.json)|

## 本地体验

推荐 Python 3.12。Mac 上可用 uv 创建环境。权重仅在准备时下载。先运行轻量版，SQLite 和本地 Qdrant 无需单独安装，Redis 任务需完整版。

```sh
uv venv --python 3.12 .venv
uv pip install -r requirements.txt
.venv/bin/python fetch_models.py
HF_HUB_OFFLINE=1 .venv/bin/python app.py
```

打开 http://127.0.0.1:8766 ，用 data/v2/初始账号.txt 中的工号密码登录。管理员可以导入、撤下或恢复文档。Mac OCR 需先运行 ./build-ocr.command。准备 MySQL、Redis 和 Java 参考 [本机服务](docs/NATIVE.md)。使用 ./start-suite.command 启动 8768 完整版。额外下载 BGE-M3、BGE-Reranker-v2-M3 和 Qwen3-VL-2B-Instruct 需要约 9 GB 磁盘，运行 .venv/bin/python fetch_plus.py 后用 ./start-pro.command 启动独立的 8773 实例。避免在低内存机器上同时加载多个版本。

## 测试和演示

```sh
.venv/bin/python -m pytest -q
uv venv --python 3.12 data/lab
uv pip install --python data/lab/bin/python -r lab.txt
.venv/bin/python evaluate_rag.py
RAGAS_DO_NOT_TRACK=true data/lab/bin/python score_ragas.py
.venv/bin/python build_site.py
```

视频由真实本机操作关键帧拼接，省略等待时间。要重新录制，请安装 Chrome 和 Playwright，先执行 .venv/bin/python test_media.py，随后执行 node record.cjs 及 data/lab/bin/python video.py。只使用模拟材料。应用代码包含 AI 辅助开发内容。权重、第三方库和模型受各自许可约束。
