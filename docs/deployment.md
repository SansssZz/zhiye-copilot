# 启动、资料库与服务部署

## 单机

最少依赖启动方式见 [README](../README.md)。前三种启动方式监听 `127.0.0.1:8766`，数据分别写入 `data/preview`、`data/local` 和 `data/suite-m3`。请先退出已有进程，避免同时打开同一份本地索引。应用通过终端提示初始密码文件位置。停服按 Ctrl+C。

- `preview` 使用 SQLite 和全文检索，不加载神经网络。`local` 增加本地 BGE-small、Qdrant 与 Qwen，使用 `python fetch_models.py` 准备权重。
- `pro` 需要先准备 `local` 环境，再用 `python -m experiments.fetch_plus` 获取额外权重。M3 与 BGE-small 索引维度不同，必须分开。模型文件不在 Git 中。
- `suite` 是已有本机服务的 macOS 开发入口。需要自行准备兼容的 MySQL 8.4 程序目录 `data/mysql-bin` 和 `data/redis-7.4.6/src/redis-server`。运行 `python launch.py suite` 后访问 `http://127.0.0.1:8768`。此模式使用本地 Unix socket 和临时 Redis 端口，账号目录为 `data/employees`。没有这些程序时建议选用下方容器部署。
- 模拟办公库自带 30 篇制度。资料管理位于工作台“知识库与统计”，由管理员上传或更新。PDF 需含文字层，纯扫描件需要另配 OCR。表格可用 XLSX，文本可用 MD、TXT 或 DOCX。

## 三个可选公开资料库

在源码的本地模型环境操作。先停掉占用本地索引的服务。命令会从上游联网取指定资料，随后在本机建立索引。

```sh
python open_corpus.py fetch
python open_corpus.py index
python -m evaluations.verify_public --output data/public-check.json
python launch.py local
```

[来源及哈希](../benchmarks/sources.json) 对应 TiDB 中文文档 240 篇、GitHub Docs 30 篇、GitLab Handbook 30 篇。它们使用不同集合，在工作台手动选择，未下载时不可用。仓库只提供来源清单与导入工具，使用者需遵循各上游许可。验证用的 6 个问题只测试各库能否正确查到目标资料。

## Docker Compose

需要 Docker Compose v2、可用的镜像源和 Python。先按首页准备本地模型文件。Docker 容器使用 CPU 和只读权重挂载。默认 Qwen 缓存位于 `~/.cache/huggingface/hub`，若路径不同可设置 `ZHIYE_HUB` 为包含 `models--Qwen--Qwen3-1.7B` 的目录。

在仓库根目录执行。先生成本机专属配置，已存在的 `.env` 不会被覆盖。后续启动保留这些值，以便连接已有数据库。请勿分享或提交此文件。

```sh
python - <<'PY'
from pathlib import Path
import os, secrets
with Path(".env").open("x", encoding="utf-8") as f:
    os.chmod(".env", 0o600)
    for name in ["ADMIN_TOKEN", "MEMBER_TOKEN", "KB_DB_PASSWORD", "GRAFANA_PASSWORD"]:
        print(name + "=" + secrets.token_hex(24), file=f)
PY
docker compose -f compose.yaml -f compose.full.yaml up -d --build --wait
docker compose -f compose.yaml -f compose.full.yaml ps
docker compose -f compose.yaml -f compose.full.yaml exec app cat data/db/full/初始账号.txt
```

最后一条命令仅在自己的终端查看模拟账号。工作台使用 [8768](http://127.0.0.1:8768/)，健康状态见 [/ready](http://127.0.0.1:8768/ready)，接口定义见 [/docs](http://127.0.0.1:8768/docs)。[Prometheus](http://127.0.0.1:9090/) 和 [Grafana](http://127.0.0.1:3000/) 分别提供指标查询和预置面板。Grafana 账号为 admin，密码见本机 `.env`。MySQL、Qdrant 和 Redis 无需对外开放端口。

```sh
docker compose -f compose.yaml -f compose.full.yaml down
```

该命令保留数据卷。不要给日常环境增加 `-v`。独立验收脚本 `sh scripts/compose_smoke.sh` 另建一次性项目，要求先导出上述四个环境变量并释放相应端口。脚本会停止该测试项目的 Redis，重启应用并在结束时删除其临时卷。为避免混用，建议在空白工作副本运行。详见 [验收脚本](../scripts/compose_smoke.sh)。

容器自动化验收使用真实 BGE 和规则可完成的任务，覆盖 MySQL、Qdrant、Celery、Redis、Prometheus 和 Grafana。CI 未在容器中验证 Qwen 生成。Windows 模型验证和开发机上的问答测试各自独立。

## 修改前端

```sh
cd frontend
npm ci
npm run build
```

使用 Node.js 22 和兼容 POSIX shell 的终端。提交源代码时也提交构建后的 `frontend/dist/workspace.js`。后端直接提供该资源。
