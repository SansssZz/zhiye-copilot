知页 Copilot Core 39.1  ·  Windows x64

完整解压 ZIP 后，双击 Zhiye.exe。保留旁边的文件夹和 DLL。首次启动不联网下载模型。
需要 Windows 10/11 x64、.NET Framework 4.8 和 Microsoft Edge WebView2 Runtime。
如缺少 WebView2，可从 https://developer.microsoft.com/microsoft-edge/webview2/ 安装。
本地学习作品未签名，请核对 GitHub Releases 公布的 SHA-256，遵守所在单位的软件运行策略。

试一试
1. 点击「制度问答」查看仓库访问申请依据。轻量版展示制度原文。
2. 点击「补卡申请」，输入「地铁延误」，检查草稿后点击「确认提交」。
3. 点击「记录查询」查看模拟记录。关闭窗口会停止本地服务。

可选模型
关闭窗口后运行 Install-Models.cmd，确认联网下载依赖与权重。完成后双击 Start-Qwen.cmd。
模型模式取决于硬件与网络，默认可用 CPU，CUDA 还依赖兼容的驱动和 PyTorch 构建。
Zhiye.exe 始终启动轻量版。两个模式共用本机模拟身份和申请记录。

模拟数据、缓存和最近一次运行日志位于 %LOCALAPPDATA%\ZhiyeCore。请勿输入真实员工信息。
项目 https://github.com/SansssZz/zhiye-copilot
附带运行时及第三方库适用各自的软件许可。
