# Windows 免安装版

[下载 V40.0 的 ZIP](https://github.com/SansssZz/zhiye-copilot/releases/download/v40.0/Zhiye-Windows-x64-v40.0.zip)　·　[校验文件和版本说明](https://github.com/SansssZz/zhiye-copilot/releases/tag/v40.0)

## 第一次打开

1. 选择 Windows x64 电脑。面向 Windows 10/11，要求 .NET Framework 4.8 和 [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/)。实际窗口验收使用 GitHub 托管的 Windows Server 2022 x64，未逐一覆盖 Windows 10/11 的版本和安全策略。
2. 用文件管理器“全部解压”，选择较短的路径。保留 `Zhiye.exe`、`service`、`runtime` 以及同级 DLL。不要从压缩包内直接双击或单独复制 EXE。
3. 双击 `Zhiye.exe` 即可在窗口中选身份，无须手填账号或令牌。员工为 E001 至 E004，管理员为 A001。按 [首页的四步体验](../README.md#试一次完整流程) 试用。
4. 关闭窗口后，本地服务随之退出。再次打开可以查看此前已提交的申请。请先关闭原窗口再切换模式。可为原位置的 EXE 创建快捷方式。

这是未签名的个人作品。可在 PowerShell 运行 `Get-FileHash .\Zhiye-Windows-x64-v40.0.zip -Algorithm SHA256`，与发布页的校验值比对。如果设备策略阻止运行，请遵循组织要求，或查看 [静态实录](https://sanssszz.github.io/zhiye-copilot/)。

## 可选本地模型

- 默认模式使用 BM25、规则路由、本地 MCP、LangGraph 和 SQLite。它能查制度、办模拟申请和看报告，界面会显示零次模型调用。
- 如需语义检索和大模型，关闭窗口，运行 `Install-Models.cmd` 并按提示确认。需要能访问 PyPI 和 Hugging Face，建议预留至少 12 GB 空间。下载成功后双击 `Start-Qwen.cmd`，使用 BGE-small 和 Qwen3-1.7B。CPU 首次回答会较慢。
- 模型安装失败时仍可打开默认版。重新运行下载脚本可重试。默认模式不会自动安装模型，也不会读取在线模型配置。
- 客户端使用本地 Qdrant 索引。BGE-M3、交叉编码重排、三套外部资料库与独立数据库服务可在 [源码环境](deployment.md) 验证。

## 数据与排查

`%LOCALAPPDATA%\ZhiyeFull` 存放服务日志、演示账号、审批、工作台缓存和可选模型。应用目录可以移动，数据目录保留。删除应用文件夹不会清除这些数据。需重置时先退出应用、备份并重命名数据目录。日志排查可查看 `service.log`，不要公开含账号或私人输入的内容。

程序只监听回环地址上的动态端口。Windows 窗口向本地服务附加每次启动生成的随机凭证，普通浏览器无法直接请求桌面快捷登录。此功能用于本机试用，请勿提供给不受信任的多人环境。

## 在 Windows 上复建和验收

从干净仓库根目录，使用 PowerShell 7、.NET SDK 和 .NET Framework 4.8 构建环境、NuGet CLI、Python 3.12、Git、WebView2 运行时执行以下命令。构建目录 `portable` 需要预先不存在。构建机需要这些工具，下载发布包的使用者不需要。

```powershell
./desktop/windows/build.ps1
./desktop/windows/smoke.ps1
# 以下可选，需要下载模型。先运行上一步，让测试脚本完成解压
./desktop/windows/smoke.ps1 -Models
```

[构建脚本](../desktop/windows/build.ps1) 调用 [压缩包校验器](../scripts/check_portable.py)，检查程序架构、文件清单、后端和前端文件内容、模拟文档数量与 CRC。工作台测试从带中文和空格的目录运行，清空系统 Python、Node 的搜索路径，实际打开 WebView2，进行员工提问、补卡、报告、管理员批准、进程退出和重启验证。模型验收额外检查模型调用次数。

`packages.txt` 记录打包时实际安装的依赖。重新构建时上游依赖可能变化，请以对应 Release 的 SHA-256 核实下载文件。
