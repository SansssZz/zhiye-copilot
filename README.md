# 知页 Copilot · Core V39.1

用模拟企业制度回答员工问题，用多轮对话办理单日年假和补卡。个人学习项目，支持回查引用、修改草稿和确认后提交。

**[播放中文解说版（1 分 29 秒）](https://sanssszz.github.io/zhiye-copilot/tour.mp4)** · **[下载 Windows x64 免安装版](https://github.com/SansssZz/zhiye-copilot/releases/download/v39.1/Zhiye-Windows-x64-v39.1.zip)** · [发布记录与校验值](https://github.com/SansssZz/zhiye-copilot/releases/tag/v39.1)

Windows 体验只需完整解压 ZIP，双击 `Zhiye.exe`。轻量版内置 Python、前端及模拟制度，直接检索原文，无须下载模型、安装 Node 或申请 API 密钥。关闭窗口即停止本地服务。

需要 Windows 10/11 x64、.NET Framework 4.8 和 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。应用未进行商业代码签名，请遵守组织的软件运行规定。受限电脑可以先看视频。

[静态交互示例](https://sanssszz.github.io/zhiye-copilot/) · [七天复现](docs/learning.md) · [实验与失败记录](docs/changes.md) · [面试自测](docs/interview.md)

## 先试两个任务

1. 问「仓库访问由谁审批？」。对照 [模拟制度](policies/仓库访问.md) 检查回答与版本。
2. 输入「帮我申请昨天补卡」，补充「地铁延误」，再输入「改成前天」。检查草稿，点击 **确认提交**，最后输入「我的申请」。只写入本地模拟记录。

网页示例只展示三组固定内容。要自由输入或调用模型，请在本机运行。所有业务数据均为模拟数据，请勿输入个人信息。

## 本地启动

### Windows

| 场景 | 操作 |
|---|---|
| 快速体验 | 从上方 Releases 下载 Windows ZIP，解压后保持文件夹结构，双击 `Zhiye.exe` |
| 客户端加载模型 | 退出轻量版，运行 `Install-Models.cmd`，确认下载依赖及权重后用 `Start-Qwen.cmd` 启动。首次联网要求较高，建议预留 12 GB 存储 |
| 源码体验 | 安装 Python 3.12 x64，下载 [V39.1 源码](https://github.com/SansssZz/zhiye-copilot/archive/refs/tags/v39.1.zip)，解压后双击 `Start-Windows.bat`。首次安装依赖，启动后自动打开浏览器。按 Ctrl+C 停止 |
| 源码加载模型 | 在源码目录的 PowerShell 里运行 `.\Start-Windows.bat --local`，首次运行要能访问 PyPI 和 Hugging Face |

Windows 桌面版使用本机单一模拟身份，数据保存在 `%LOCALAPPDATA%\ZhiyeCore`。源码浏览器版使用会话隔离，启动器会自动分配空闲端口。两种入口不共享记录。

[Windows 构建、模型与排错指南](docs/windows.md) · [V39.1 测试和修改记录](docs/v39.1.md)

### macOS 与 Linux

使用 Python 3.12。下载压缩包后进入包含 app.py 的目录。也可用 Git 获取固定版本。

```sh
git clone --branch v39.1 https://github.com/SansssZz/zhiye-copilot.git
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

想复现模型实验，在同一环境中执行以下命令。首次下载 BGE-small-zh-v1.5 和 Qwen3-1.7B 需要联网，推理在本地完成，Qwen 自动选择可用的 CUDA、Apple MPS 或 CPU。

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

模型版在关键词与向量检索后用 RRF 融合，结合规则重排。问答走有出处的摘录，办理走确定性流程。单进程、有限的日期语法，只支持模拟提交到待审批。没有真实身份认证、扣假或企业系统对接。

## 如何验证

以下命令在源码目录已激活的 Python 环境运行。Windows 可将 `python` 换成 `.\.venv\Scripts\python.exe`。模型评测使用的环境变量请参考 [Windows 指南](docs/windows.md)。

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
