# Windows 本地复现

## 选择入口

**想先看效果**　[1 分 29 秒中文解说版](https://sanssszz.github.io/zhiye-copilot/tour.mp4) 演示制度检索、补卡追问和确认提交，配有中文字幕。画面经过剪辑，不能用于推断响应速度。

**想试用应用**　从 [Release](https://github.com/SansssZz/zhiye-copilot/releases/tag/v39.1) 下载 `Zhiye-Windows-x64-v39.1.zip`，完整解压到用户目录，打开 `Zhiye\Zhiye.exe`。不要只复制 EXE。轻量版内含 64 位 Python、依赖、前端与模拟制度，使用 BM25 和证据规则，可直接办理模拟申请。建议使用较短的解压目录，避免 Windows 长路径限制。

**想读源码或改代码**　下载 [V39.1 源码](https://github.com/SansssZz/zhiye-copilot/archive/refs/tags/v39.1.zip)，完整解压，安装 64 位 Python 3.12 后双击 `Start-Windows.bat`。脚本在项目内创建 .venv、安装依赖并打开本地页面。关闭源码版请在启动窗口按 Ctrl+C。

## 两分钟核验

1. 点「制度问答」，核对「仓库负责人」与「仓库访问.md · v1」。
2. 点「补卡申请」，输入「地铁延误」。出现待确认草稿后输入「改成前天」，检查日期发生变化、原因保留。
3. 点击「确认提交」，再点「记录查询」。同一身份同日同类申请最多一条，系统不对接真实审批。
4. 关闭客户端，再次打开后查记录。模拟申请写入当前系统用户的 `%LOCALAPPDATA%\ZhiyeCore\store`。一个桌面用户共用一个模拟身份。切换到源码浏览器版会进入独立数据目录。

## 模型可选

退出轻量客户端，双击 `Install-Models.cmd`，阅读提示后确认安装。模型和额外 Python 包存于 `%LOCALAPPDATA%\ZhiyeCore\models`。安装需要能访问 PyPI 和 Hugging Face，建议预留 12 GB 以上空间，CPU 模式建议至少 16 GB 内存。完成后用 `Start-Qwen.cmd` 打开。同一时间只运行一个客户端窗口。首次加载需要等待，不要反复启动。

模型是 Qwen3-1.7B 和 BGE-small-zh-v1.5，推理在本机执行。Qwen 优先使用 PyTorch 可用的 CUDA，其次为 Apple MPS 和 CPU。BGE 维持 CPU 编码。默认安装的 PyTorch 未必包含 CUDA 支持。自动选择不负责安装显卡驱动，也不保证显存充足。如需指定 CPU，可在程序目录的 PowerShell 运行下列命令。

```powershell
$env:KB_DEVICE = "cpu"
.\Zhiye.exe --local
```

## 源码核验

在含 app.py 的目录打开 PowerShell。以下命令不依赖 PowerShell 激活脚本。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe practice\check.py --reference
.\.venv\Scripts\python.exe app.py
```

手动启动默认使用 [本地 8767 端口](http://127.0.0.1:8767)。想复现本地模型评测，在源码根目录运行以下命令。源码和客户端各自管理模型，避免重复下载只需选择一种复现方式。

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-local.txt
.\.venv\Scripts\python.exe fetch_models.py
$env:HF_HUB_OFFLINE = "1"
$env:ZHIYE_LOCAL = "1"
.\.venv\Scripts\python.exe -c "from local_model import device; print(device())"
.\.venv\Scripts\python.exe scripts\eval_core.py data\eval-dev dev
.\.venv\Scripts\python.exe scripts\eval_core.py data\eval-holdout holdout
```

再次评测请换一个不存在的输出目录。不要修改冻结题库与散列文件。示例中使用的 95/100 是历史模拟问答的本机实验结果，各后端可能产生细微差异。

## 构建与排错

- 在干净的 Windows x64 源码目录准备 PowerShell 7、.NET SDK、.NET Framework 4.8 开发包、NuGet CLI 与 Python 3.12。执行 `pwsh -File windows/build.ps1`，再执行 `pwsh -File windows/smoke.ps1`。可查看 [CI 步骤](../.github/workflows/check.yml)。脚本会从 NuGet 获取 CPython 和 WebView2 组件，使用 pip 安装依赖，输出到 `portable`。重新打包请使用新检出的目录。
- 有安装限制的公司电脑请遵守设备策略。客户端使用系统 .NET Framework 4.8 和 WebView2 Runtime，缺少组件时请联系管理员或先查看视频。
- 打开失败可检查 `%LOCALAPPDATA%\ZhiyeCore\service.log`。轻量版不依赖模型。模型下载失败时可以继续用 `Zhiye.exe`。
- 免安装包未购买代码签名证书。可在 PowerShell 用 `Get-FileHash .\Zhiye-Windows-x64-v39.1.zip -Algorithm SHA256` 核对发布页的校验值。
- 关闭应用后可移除解压目录。卸载客户端不会自动清除用户目录中的模型、日志、模拟记录。
