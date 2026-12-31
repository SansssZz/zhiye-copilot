# 知页 Copilot · V40

一个面向模拟企业办公场景的个人 Agent 项目。员工可以查制度、核对考勤、申请补卡或单日年假，管理员在同一工作台审批。系统能展示答案出处，并在申请提交前等待本人确认。

**[下载 Windows x64 免安装版](https://github.com/SansssZz/zhiye-copilot/releases/download/v40.0/Zhiye-Windows-x64-v40.0.zip)**　·　[看五个操作场景](https://sanssszz.github.io/zhiye-copilot/)　·　[评测与失败案例](docs/validation.md)　·　[版本说明](docs/changes.md)

[![知页工作台，补卡申请确认前可查看制度原文、确认或撤销](site/draft.png)](https://sanssszz.github.io/zhiye-copilot/)

## 试一次完整流程

Windows 用户请把 ZIP **全部解压**，双击文件夹中的 `Zhiye.exe`。需要 Windows x64、.NET Framework 4.8 和 Edge WebView2 运行时。默认体验不需要 Python、Docker、模型下载或 API 密钥。详见 [Windows 使用与构建](docs/windows.md)。

1. 选员工 E001，问“新员工如何申请仓库权限？”，展开引用核对审批人。
2. 新开对话，输入“帮我申请昨天补卡”。系统追问时回复“地铁延误”，核对日期和原因，点击“确认提交”。
3. 退出并切换到管理员 A001，在“申请与审批”中批准申请。关闭并重新打开知页，用 E001 查看结果。
4. 试问“能调出我上个月的工资单吗？”，检查系统是否说明能力边界。

账号和业务数据均为模拟内容。桌面版可直接切换演示身份，只适合单机体验，请勿录入真实企业文档或个人信息。

## 选择运行方式

| 运行方式 | 可体验的能力 | 准备工作 |
|---|---|---|
| Windows 默认模式 / 源码 `preview` | BM25 关键词检索、原文引用、规则分流、LangGraph 多步办理、本地 MCP、SQLite | Windows 包已带运行环境。源码需安装基础依赖 |
| Windows 可选模式 / 源码 `local` | 增加 Qwen3-1.7B、BGE-small、Qdrant 本地向量检索与记忆 | 首次另行下载模型和推理依赖 |
| 源码 `pro` | BGE-M3、关键词与语义混合召回、RRF 和 BGE-Reranker | 另备 M3 与重排权重，使用独立索引 |
| [Docker Compose](docs/deployment.md) | MySQL、Redis、Celery、独立 Qdrant、Prometheus 与 Grafana | 7 个服务，适合验证后端和故障恢复 |

Windows 客户端和源码共用后端与 React 工作台。源码环境还支持三个独立的公开文档库及可选的服务端配置。Windows 包没有捆绑这些服务。默认离线界面只显示实际可用能力。

## 从源码启动

在仓库根目录使用 Python 3.12。仓库包含编译好的 React 工作台，运行时无须 Node.js。

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python preflight.py preview
python launch.py preview
```

打开 [本机工作台](http://127.0.0.1:8766/)。首次运行自动生成四个员工及一个管理员账号，密码文件位置打印在终端。不同配置的数据目录分开，`preview` 使用 `data/preview/初始账号.txt`。按 Ctrl+C 停止。Mac 完成依赖安装后也可双击 `start.command`。Windows PowerShell 用户可用 `py -3.12 -m venv .venv`，之后用 `.\.venv\Scripts\python.exe` 代替 `python`。

要运行真实的本地模型，先退出预览服务，在同一环境中执行以下命令。

```sh
python -m pip install -r requirements-local.txt
python fetch_models.py
python preflight.py local
python launch.py local
```

首次下载需要访问 Hugging Face。模型就绪后推理在本机完成。使用 `python -m experiments.fetch_plus` 另行下载 BGE-M3 和重排权重，再执行 `python launch.py pro` 可验证进阶检索。预览与模型服务都可用 `--port` 改端口。

## 工程与评测

- [从一次请求读懂代码](docs/learning.md)　从 FastAPI 入口跟到路由、检索、MCP 和事务。
- [本地复测方法与逐题结果](docs/validation.md)　100 条证据问答留出题通过 95 条。5 道失败题的检索内容相关，但缺少用户问的关键事实。
- [人工复核](annotations/README.md)　从公开模拟样本生成空白 Excel，保留原标签和复核决定的区别。
- [服务部署与公开资料库](docs/deployment.md)　检查真实任务队列、监控、重启和 Redis 降级。
- [源码版的可选 API 配置](docs/API-SETUP.md)　默认不需要在线服务。桌面包禁用外部模型配置。
- [自动化验收](https://github.com/SansssZz/zhiye-copilot/actions/workflows/check.yml)　覆盖后端、前端、Windows 打包与容器集成。

[精简版 V39.1 源码](https://github.com/SansssZz/zhiye-copilot/tree/v39.1) 和 [该版中文解说视频](https://sanssszz.github.io/zhiye-copilot/tour.mp4) 仍可查看。V40 页面采用完整版实际操作截图。
