# 知页 Copilot · Core V39

一个面向模拟办公场景的个人学习项目。用制度问答练习检索和证据核验，用单日年假、补卡申请练习多轮工作流和工具调用。

[静态交互示例](https://sanssszz.github.io/zhiye-copilot/) · [七天复现](docs/learning.md) · [实验与失败记录](docs/changes.md) · [面试自测](docs/interview.md)

## 先试两个任务

1. 问「仓库访问由谁审批？」。对照 [模拟制度](policies/仓库访问.md) 检查回答与版本。
2. 输入「帮我申请昨天补卡」，补充「地铁延误」，再输入「改成前天」。检查草稿，点击 **确认提交**，最后输入「我的申请」。只写入本地模拟记录。

网页示例只展示三组固定内容。要自由输入或调用模型，请在本机运行。所有业务数据均为模拟数据，请勿输入个人信息。

## 本地启动

使用 Python 3.12。下载压缩包后进入包含 app.py 的目录。也可用 Git 获取固定版本。

```sh
git clone --branch v39-core https://github.com/SansssZz/zhiye-copilot.git
cd zhiye-copilot
```

先跑基础版。已附前端构建产物，无需 Node、模型权重或 API 密钥。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python app.py
```

打开 [本机工作台](http://127.0.0.1:8767)。按 Control+C 停止。基础版用 BM25 和规则筛选原文，支持完整的模拟申请流程。

想复现模型实验，在同一环境中执行以下命令。首次下载 BGE-small-zh-v1.5 和 Qwen3-1.7B 需要联网，推理在本地完成，使用 Apple MPS 或 CPU。

```sh
python -m pip install -r requirements-local.txt
python fetch_models.py
HF_HUB_OFFLINE=1 ZHIYE_LOCAL=1 python app.py
```

Mac 完成安装后可双击 `start.command` 或 `start-local.command`，两者共用端口，请一次只开一个。模拟数据默认写入 `data/core`，更换 `ZHIYE_DATA` 可创建独立实验目录。

## 一个入口，两条路径

```mermaid
flowchart TD
  UI[React 与 TypeScript] --> API[FastAPI 会话]
  API --> G{LangGraph 规则路由}
  G -->|制度咨询| K[BM25 检索 · 可选 BGE 与 Qdrant]
  K --> E[父块扩展与证据检查]
  E --> Q[原文预览或本地 Qwen 选句]
  Q --> V[核对版本与引文 / 拒答]
  G -->|申请| F[追问缺失字段]
  F --> T[MCP 日历校验]
  T --> D[限时草稿]
  D -->|用户确认| S[(SQLite 模拟申请)]
  G -->|查询记录| S
```

模型版在关键词与向量检索后用 RRF 融合，结合规则重排。问答走有出处的摘录，办理走确定性流程。单进程、匿名会话、有限的日期语法，只支持模拟提交到待审批。没有真实身份认证、扣假或企业系统对接。

## 如何验证

```sh
python -m pip install -r requirements-test.txt
python -m pytest -q
python practice/check.py --reference
```

在安装好模型的环境里复跑冻结回归集。输出路径必须是新目录，以免覆盖上次结果。

```sh
HF_HUB_OFFLINE=1 python scripts/eval_core.py data/eval-dev dev
HF_HUB_OFFLINE=1 python scripts/eval_core.py data/eval-holdout holdout
```

历史模拟留出集上 **95/100** 通过，其中有答案题 70/70，无答案题正确拒答 25/30。五道错题都暴露了同一个问题，引用真实原文也可能答非所问。[查看判分规则和逐题案例](docs/changes.md)。

[可选监控、异步评测与前端重建](docs/learning.md#可选实验) 不参与默认启动。
