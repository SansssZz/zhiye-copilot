知页 Copilot V40.0｜Windows x64 免安装版

1. 右键 ZIP，全部解压，双击 Zhiye.exe。请保留旁边的 runtime、service 和 DLL 文件。无需安装 Python、Node.js、Docker 或填 API Key。
2. 登录页点击「员工 E001」，试问“新员工如何申请仓库权限？”。
3. 再问“帮我申请昨天补卡”，补充原因，核对草稿后点击提交。退出账号，选择「管理员 A001」，在「申请与审批」中审批。数据均为本机模拟数据。
4. 默认是 BM25 原文检索，配合本地规则、LangGraph、MCP 与 SQLite。不会下载模型，不使用在线生成服务。
5. 需要模型生成时，可选运行 Install-Models.cmd（首次联网，请预留至少 12 GB 空间）。成功后使用 Start-Qwen.cmd 进入本地 Qwen3-1.7B 和 BGE-small 模式。CPU 首次推理可能较慢。关闭旧窗口再切换模式。
6. 支持 Windows 10/11 x64，需要 .NET Framework 4.8 和 Microsoft Edge WebView2 Runtime。缺少 WebView2 时从 https://developer.microsoft.com/microsoft-edge/webview2/ 获取。
7. 关闭窗口会停止本机服务。账号、申请、日志及可选模型保存在 %LOCALAPPDATA%\ZhiyeFull 。删除该目录将丢失本机数据，请先自行备份。默认关闭对话历史，审批数据会保存。
8. 此软件是个人学习作品，未签名。请核对 GitHub Releases 公布的 SHA-256 并遵循设备管理要求。可切换演示身份，仅供模拟数据使用，勿录入真实企业信息。
