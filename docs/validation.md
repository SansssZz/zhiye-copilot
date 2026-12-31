# V40 评测记录

这些实验回答不同的问题。检索测“第一篇是否正确”，问答测“引用和答案是否满足条件”，办公任务测“系统状态最终是否正确”。各组样本不能相加后报告一个总准确率。

数据使用模拟制度、模拟账户和 AI 辅助拟题。部分题目曾被检查、讨论或用于迭代，以下沿用文件中的开发与留出划分，属于固定集合复测。下列比例均按程序规则计算，未使用独立真人盲测。人工复核表与裁决原件不在公开仓库内。

## 从 V38.1 到 V40

| 检查 | V38.1 封存源码复现 | V40 完整版 |
|---|---|---|
| 后端测试 | 309 项直接通过，5 项 MySQL 另跑通过 | Mac 使用隔离 MySQL，323 项通过、0 跳过 |
| 证据问答开发集 | 25 / 25 | 25 / 25 |
| 证据问答留出集 | 95 / 100 | 95 / 100，逐题对照未见新增失败或修复 |
| 旧版分层探针 | 意图 145/150，检索 175/200，重试 40/40 | 同左，含重复变体 |
| Windows 客户端 | 本次未对封存版做 Windows 验收 | Windows Server 2022 x64 上完成离线和可选模型两种窗口测试 |
| 整套服务 | 本次未对封存版重新部署 | 在 Linux 启动七个容器，验证队列、降级、监控和重启 |

本轮主要工作是整理代码、处理跨平台依赖及验证交付，未根据留出题增加答案或修改目标。仓库内的 [GitHub Actions](https://github.com/SansssZz/zhiye-copilot/actions/workflows/check.yml) 将无本机 MySQL 的 Linux 运行与真实的容器测试分开。工作流手动运行时可勾选 Windows CPU 模型验证。

## 证据问答

[题目、文档与冻结校验](../benchmarks/v38.2/) 按主题划分为 25 条开发、100 条留出。使用本地 BGE-small、BM25、RRF、启发式排序和 Qwen3-1.7B。按问题检查版本、目标来源、原文、必需字段及拒答状态。直接调用问答引擎，未经过所有办公路由。该组没有启用 BGE-M3 或神经重排。

| 阶段 | [开发](../versions/v2/rag-dev.json) | [留出](../versions/v2/rag-holdout.json) |
|---|---:|---:|
| 首位子块覆盖必需字段 | 17/17 | 66/70 |
| 展开同一命中的父块后覆盖必需字段 | 17/17 | 69/70 |
| 有答案题通过 | 17/17 | 70/70 |
| 无充分依据时正确拒答或澄清 | 8/8 | 25/30 |
| 整题通过 | 25/25 | 95/100 |

留出题有 81 条引文能逐字回查。正确复制原文仍可能没有回答用户的问题。例如 Q034 问预约开始日期，返回了当天闭馆时间。其余失败题问演练次数、每人领取上限、邮费能否报销和携带宠物数量。五道均属于资料缺少关键条件。详见 [逐题变化与实际回答](rag-diff.md)。

## 检索消融

[70 条开发查询](../versions/v2/retrieval-m3-dev.json) 与 [30 条留出查询](../versions/v2/retrieval-m3-holdout.json) 按主题和目标文档分开。指标是文档 Top-1 命中数。在同一开发机执行，每条记录耗时，表中为单次实验的中位数。数字会随硬件、模型和系统负载变化。

| 检索配置 | 开发 Top-1 | 留出 Top-1 | 开发 P50 | 留出 P50 |
|---|---:|---:|---:|---:|
| BGE-M3 向量 | 62/70 | 29/30 | 55 ms | 53 ms |
| 向量 + BM25 + RRF | 68/70 | 28/30 | 61 ms | 45 ms |
| 混合 + BGE-Reranker-v2-m3 | 69/70 | 29/30 | 2324 ms | 2317 ms |
| 再加入查询改写 | 68/70 | 29/30 | 2503 ms | 2267 ms |

在开发集上，混合加重排比纯向量多命中 7 条。留出集二者持平，重排耗时更长。默认客户端优先保证启动和响应，重排放在 `pro`。另见 BGE-small 的 [开发](../versions/v2/retrieval-small-dev.json) 和 [留出](../versions/v2/retrieval-small-holdout.json) 报告。

## 从意图到实际任务

- 首阶段使用规则和 BGE-small，按仓库原始标签计分为 [开发 53/56](../versions/v2/intent-dev.json)、[留出 24/24](../versions/v2/intent-holdout.json)。这里只评估技能选择，未计多轮追问和 Qwen 兜底。两组中只用规则的命中数相同。
- 原标签与后续判断存在差别。dev-20 只说需要休一天，产品策略应先问假别。dev-53 的请求量统计归入质量报告。原标签和系统预测均可在 JSON 中查到。另一个旧版探针将“帮我提交休假”及四个前缀变体都标成年假申请。保留旧标签以便比较。
- [20 个开发任务](../evals/reports/development-local-small.md)、[40 个中英文对话](../evals/reports/dialogues-local-small.md) 和 [30 个留出任务](../evals/reports/holdout-local-small.md) 均通过本次程序检查。使用临时 SQLite、FastAPI TestClient、真实本地 MCP 与可用的 Qwen，日期固定为 2027-01-04。明确模拟的故障和公开库情景使用测试夹具。部分步骤由规则完成，无需调用模型。
- 30 个任务中有 32 次可检查的技能选择和 30 次可核对的参数，均符合预期。验收还检查预设的状态变化、未授权访问、重复操作与异常。该组不承担所有恢复测试，故障注入另看 [750 条旧探针](../versions/v2/legacy-750.json) 中的 40 条重试检查。重复审批只扣一次余额由独立 MySQL 测试验证。
- 本机另跑了 60 个正反请求组合，54 道不应起草的请求未新建草稿，6 道正向请求生成对应草稿。三个公开库对 6 个预设问题均在前五位检出目标文档。这些检查用于回归。

## 复现

使用 Python 3.12，在仓库根目录进入虚拟环境。首次下载权重后可在本机离线评测。报告写到新目录，避免覆盖仓库中的记录。

```sh
python -m pip install -r requirements-ci.txt
python fetch_models.py
python preflight.py local
python -m pytest -q --strict-markers -rs
python -m evaluations.eval_tasks --suite check
mkdir -p data/runs
run=$(mktemp -d data/runs/v40.XXXXXX)
for split in dev holdout
do
  python -m evaluations.eval_intent_v2 --split "$split" --output "$run/intent-$split.json"
  python -m evaluations.eval_retrieval_v2 --split "$split" --output "$run/small-$split.json"
  python scripts/eval_rag_v38.py "$run/qa-$split" "$split"
done
for group in development dialogues holdout
do
  python -m evaluations.eval_tasks --suite "$group" --mode local --out "$run"
done
python scripts/legacy_replay.py probes
python scripts/safety_v37.py . "$run/contrast.json"
python scripts/parent_probe_v38.py . "$run/parents.json"
```

Mac 已准备 `data/mysql-bin` 时可运行 `python check_mysql.py --all`，使默认跳过的数据库测试也连接到一次性独立实例。为比较两次问答实验，执行 `python scripts/report_rag_v38.py 前次结果目录 本次结果目录 新文件.md`。两个目录都应含有 `cases.jsonl`，题目及判定条件必须一致。

若需要比较大检索模型，接着运行以下命令，`run` 沿用上文。

```sh
python -m experiments.fetch_plus
python -m evaluations.eval_retrieval_v2 --m3 --split dev --output "$run/m3-dev.json"
python -m evaluations.eval_retrieval_v2 --m3 --split holdout --output "$run/m3-holdout.json"
```

`python scripts/dashboard.py` 从仓库里的固定报告生成展示汇总。它不会自动读取本次临时目录。若要更新展示，以完整实验报告替换对应文件，重新生成，并运行 `python -m pytest -q tests/test_public_v26.py`。
