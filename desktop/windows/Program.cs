using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class Workspace : Form {
    readonly WebView2 view = new WebView2 { Dock = DockStyle.Fill };
    readonly Label status = new Label { Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter };
    readonly string root = AppDomain.CurrentDomain.BaseDirectory;
    readonly string key = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N");
    readonly string folder;
    readonly bool local;
    readonly bool smoke;
    readonly string report;
    Process backend;
    bool closing;
    int result = 1;
    string ErrorLog => Path.Combine(folder, "service.log");

    Workspace(bool useModel, string testFolder) {
        local = useModel;
        smoke = testFolder != null;
        folder = testFolder ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "ZhiyeFull");
        Directory.CreateDirectory(folder);
        report = Path.Combine(folder, "smoke.log");
        Text = "知页 Copilot   ·   " + (local ? "本地 Qwen" : "离线体验") + "   /   V40.0";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new Size(1140, 800);
        MinimumSize = new Size(560, 540);
        StartPosition = FormStartPosition.CenterScreen;
        BackColor = Color.FromArgb(246,247,242);
        status.ForeColor = Color.FromArgb(21,97,84);
        status.Font = new Font("Microsoft YaHei UI", 13);
        status.Text = local ? "知页   /   正在加载本地模型…" : "知页   /   正在准备制度和办公工具…";
        Controls.Add(view);
        Controls.Add(status);
        status.BringToFront();
        Shown += async (s,e) => {
            try { await Start(); }
            catch (Exception ex) { Fail(ex.Message); }
        };
        FormClosing += (s,e) => {
            closing = true;
            if (backend != null && !backend.HasExited) {
                try { backend.StandardInput.Close(); } catch (IOException) { }
                if (!backend.WaitForExit(3500)) {
                    try { backend.Kill(); backend.WaitForExit(2000); } catch (InvalidOperationException) { }
                }
            }
        };
    }

    void Record(string text) {
        if (smoke) File.AppendAllText(report, text + Environment.NewLine, Encoding.UTF8);
    }
    void Fail(string text) {
        if (closing) return;
        Record("FAIL " + text);
        if (!smoke) MessageBox.Show(this, text + "\n\n运行日志\n" + ErrorLog, "知页启动提示");
        Close();
    }
    async Task Start() {
        string service = Path.Combine(root, "service");
        var info = new ProcessStartInfo {
            FileName = Path.Combine(root, "runtime", "python.exe"),
            WorkingDirectory = service,
            Arguments = "-s -B -X utf8 -u -m desktop.server",
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardInput = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardErrorEncoding = Encoding.UTF8, StandardOutputEncoding = Encoding.UTF8
        };
        var env = info.EnvironmentVariables;
        env.Remove("PYTHONHOME");
        env.Remove("PYTHONPATH");
        env["PYTHONNOUSERSITE"] = "1";
        env["PYTHONUTF8"] = "1";
        env["ZHIYE_KEY"] = key;
        env["ZHIYE_LOCAL"] = local ? "1" : "0";
        env["ZHIYE_DATA"] = Path.Combine(folder, "store");
        env["ZHIYE_BGE"] = Path.Combine(folder, "models", "data", "bge");
        env["HF_HOME"] = Path.Combine(folder, "models", "hub-cache");
        env["HF_HUB_OFFLINE"] = "1";
        if (local) {
            if (!File.Exists(Path.Combine(folder, "models", "ready"))) throw new Exception("请先运行 Install-Models.cmd。");
            env["PYTHONPATH"] = Path.Combine(folder, "models", "packages");
        }
        File.WriteAllText(ErrorLog, "");
        backend = Process.Start(info);
        backend.ErrorDataReceived += (s,e) => {
            if (e.Data != null) {
                try { File.AppendAllText(ErrorLog, e.Data + Environment.NewLine); } catch (IOException) { }
            }
        };
        backend.BeginErrorReadLine();
        Record("PID " + backend.Id);
        Task<string> ready = backend.StandardOutput.ReadLineAsync();
        if (await Task.WhenAny(ready,Task.Delay(180000)) != ready) throw new Exception("本地服务启动超时。");
        string line = await ready;
        if (closing) return;
        if (line == null || !line.StartsWith("READY ") || !int.TryParse(line.Substring(6), out int port))
            throw new Exception("本地服务未能启动。请确认已完整解压文件。");
        string address = "http://127.0.0.1:" + port + "/";
        Record("PORT " + port);
        try { CoreWebView2Environment.GetAvailableBrowserVersionString(); }
        catch (WebView2RuntimeNotFoundException) {
            throw new Exception("电脑缺少 Microsoft Edge WebView2 运行环境。请参照同目录 README.txt 的说明。");
        }
        var environment = await CoreWebView2Environment.CreateAsync(null, Path.Combine(folder, "WebView"));
        await view.EnsureCoreWebView2Async(environment);
        if (closing) return;
        var web = view.CoreWebView2;
        web.Settings.AreDevToolsEnabled = false;
        web.Settings.AreDefaultContextMenusEnabled = false;
        web.AddWebResourceRequestedFilter(address + "*", CoreWebView2WebResourceContext.All);
        web.WebResourceRequested += (s,e) => {
            if (e.Request.Uri.StartsWith(address, StringComparison.Ordinal)) e.Request.Headers.SetHeader("X-Zhiye-Desktop", key);
        };
        web.NavigationStarting += (s,e) => {
            if (e.Uri == address || e.Uri == address + "classic") return;
            e.Cancel = true;
            if (e.IsUserInitiated && e.Uri.StartsWith("https://github.com/SansssZz/zhiye-copilot"))
                Process.Start(new ProcessStartInfo(e.Uri){UseShellExecute=true});
        };
        web.NewWindowRequested += (s,e) => e.Handled = true;
        if (smoke) {
            web.Settings.AreDefaultScriptDialogsEnabled = false;
            web.ScriptDialogOpening += (s,e) => {
                if (e.Kind == CoreWebView2ScriptDialogKind.Confirm && e.Message=="确认执行此操作？") e.Accept();
            };
        }
        bool firstPage = true;
        web.NavigationCompleted += async (s,e) => {
            try {
                if (closing || e.WebErrorStatus == CoreWebView2WebErrorStatus.OperationCanceled) return;
                if (!e.IsSuccess || e.HttpStatusCode != 200) throw new Exception("页面加载失败 " + e.HttpStatusCode);
                if (!firstPage) return;
                firstPage = false;
                await WaitJS("document.querySelector('[data-role=E001]') || document.querySelector('textarea')");
                status.Visible = false;
                view.Focus();
                if (smoke) await Verify();
            } catch (Exception ex) { Fail(ex.Message); }
        };
        web.Navigate(address);
        var monitor = new System.Windows.Forms.Timer { Interval=2000 };
        monitor.Tick += (s,e) => {
            if (!closing && backend.HasExited) { monitor.Stop(); Fail("本地服务已停止，请重新打开知页。"); }
        };
        monitor.Start();
    }
    async Task WaitJS(string test) {
        for (int i=0; i<(local ? 1450 : 300); i++) {
            if (closing) throw new Exception("Window closed");
            if (await view.ExecuteScriptAsync("Boolean(" + test + ")") == "true") return;
            await Task.Delay(120);
        }
        throw new Exception("界面等待超时 " + test);
    }
    async Task Click(string selector) {
        string node = "document.querySelector('" + selector + "')";
        await WaitJS(node + " && !" + node + ".disabled");
        await view.ExecuteScriptAsync(node + ".click()");
    }
    async Task Ask(string question) {
        await WaitJS("document.querySelector('textarea') && !document.querySelector('textarea').disabled");
        await view.ExecuteScriptAsync("(()=>{const input=document.querySelector('textarea');" +
            "Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value').set.call(input,'" + question + "');" +
            "input.dispatchEvent(new Event('input',{bubbles:true}));})()");
        await Click(".bar .primary");
    }
    async Task Verify() {
        Record("PASS WebView2 ready");
        await WaitJS("document.querySelector('[data-mode=" + (local ? "local" : "preview") + "]')");
        await Click("[data-role=E001]");
        await WaitJS("document.querySelector('footer')?.innerText.includes('E001')");
        if (File.Exists(Path.Combine(folder,"verified"))) {
            await Click("[data-tab=\"1\"]");
            await WaitJS("document.querySelector('article')?.innerText.includes('已通过')");
            Record("PASS persisted approval on relaunch");
        } else {
            await Ask("新员工如何申请仓库权限？");
            await WaitJS("document.querySelector('article .answer')?.textContent.includes('仓库负责人')");
            await WaitJS("document.querySelector('article')?.innerText.includes('仓库访问.md')");
            if (local) await WaitJS("Number(document.querySelector('article small')?.dataset.calls)>0");
            Record(local ? "PASS Qwen + BGE" : "PASS BM25");
            await Ask("帮我申请昨天补卡");
            await WaitJS("document.body.innerText.includes('请补充原因')");
            await Ask("地铁延误");
            await Click("[data-action=submit]");
            await WaitJS("document.body.innerText.includes('已提交，申请编号')");
            await Ask("生成问答质量报告");
            await WaitJS("document.body.innerText.includes('证据不足率')");
            Record("PASS MCP, multi-turn form and SQLite");
            await Click("[data-logout]");
            await Click("[data-role=A001]");
            await WaitJS("document.querySelector('footer')?.innerText.includes('A001')");
            await Click("[data-tab=\"1\"]");
            await WaitJS("document.querySelector('article')?.innerText.includes('地铁延误')");
            await Click("[data-action=approve]");
            await WaitJS("document.querySelector('article')?.innerText.includes('已通过')");
            Record("PASS administrator approval");
            File.WriteAllText(Path.Combine(folder,"verified"),"ok");
        }
        result = 0;
        Close();
    }

    [STAThread]
    static int Main(string[] args) {
        bool smoke=args.Length>=2 && args[0]=="--smoke";
        using (var mutex=new Mutex(true, @"Local\ZhiyeFull400", out bool first)) {
            if (!first) { if (!smoke) MessageBox.Show("知页已在运行。"); return 2; }
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new Workspace(Array.IndexOf(args, "--local") >= 0, smoke ? args[1] : null)) {
                Application.Run(window);
                return smoke ? window.result : 0;
            }
        }
    }
}
