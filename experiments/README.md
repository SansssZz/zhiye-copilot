# 选用的实验工具

这些文件与应用日常启动分开。没有选用对应实验时，无须安装该目录的依赖。它们未包含在 Windows 运行包里。

- **进阶检索**　`python -m experiments.fetch_plus` 只下载 BGE-M3 与 BGE-Reranker-v2-m3。准备好 `local` 环境和 curl 后运行。`python launch.py pro` 使用独立索引。参见 [检索对照](../docs/validation.md)。
- **本机 OCR 与视觉**　`build-ocr.command` 使用 macOS Swift 工具链编译文字识别程序。视觉实验需单独传入 `--vision` 下载权重，另需兼容的视觉依赖。默认不会启动。
- **数据与压测**　`warehouse.py`、`eval_warehouse.py` 和 `locustfile.py` 供独立实验环境使用。数据仓库实验使用 PySpark、JDK 和 chDB。只有自行准备了相应运行环境才可设置 `KB_WAREHOUSE=1`。压测仅用于自己的本地服务。

本版未复验视觉模型、OCR、Spark 数仓和 Locust 实验。这里的脚本不属于桌面演示或发布验收的必备功能。
