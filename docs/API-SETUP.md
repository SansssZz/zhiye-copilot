# 在 Mac 上启用外部 API

默认使用本地 Qwen。外部模型仅供 A001 管理员选择。账号的 API 额度与其他产品订阅可能独立计费，请先核对预算。

1. 选择供应商。用自己的开发者账号创建 API Key，并在控制台确认可以调用的模型 ID。参考 [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create) 或 [DeepSeek 首次调用](https://api-docs.deepseek.com/)。
2. 双击项目目录的「配置模型API.command」，输入 openai 或 deepseek，选择 1。填模型 ID 和密钥。粘贴时终端不回显，按回车即可。不要发到聊天、提交到 Git 或录屏展示。
3. 再次双击，选择同一供应商和 2。输入 YES 将向供应商发送一句测试文本，可能产生费用。若失败，401 检查密钥，403 检查授权，404 检查型号，429 检查配额或限流。
4. 用 A001 登录，刷新页面，在智能助手或深度分析模式下选择外部模型。默认勾选云端路由，只发送本次输入及公开技能名，请供应商返回技能标签。本机处理数据库与工具。取消勾选为单轮云端文本回复，适合公开文案。知识库问答固定本地。每次选择外部模型都会确认是否允许发送。切勿在输入中包含真实员工资料、密钥或内部文档。仅拦截部分敏感词，无法自动识别全部隐私。
5. 选择 local 可切回本地。向导选 3 可删除本机设置，泄露时还应在供应商侧撤销密钥。文件 data/private/providers.json 以 0600 权限保存明文，限本机开发，目录已排除出 Git。也可以在启动服务前设置 OPENAI_API_KEY、OPENAI_MODEL 或 DEEPSEEK_API_KEY、DEEPSEEK_MODEL，环境变量优先。客户端不会获取密钥。
6. 外部调用使用固定 HTTPS Chat Completions 接口，20 秒网络超时，最多请求 512 输出 tokens。无法保证所有推理模型都支持这些参数。云端异常时退回本地写作，不自动提交业务。收到空回答请改用兼容型号。若无密钥，全部本地功能仍可使用。

## 自己的应用调用知页

使用 python launch.py local 启动源代码版后访问 http://127.0.0.1:8766/docs 查看 OpenAPI。示例使用 Python httpx，密码运行时输入，示例只查询本人模拟年假。

```python
import getpass, uuid, httpx

with httpx.Client(base_url="http://127.0.0.1:8766", headers={"X-Zhiye":"1"}, timeout=90) as c:
    c.post("/login", json={"employee":"E001","password":getpass.getpass()}).raise_for_status()
    try:
        payload = {"session":str(uuid.uuid4()),"device":str(uuid.uuid4()),"q":"我的年假余额"}
        r=c.post("/chat",json=payload)
        r.raise_for_status()
        print(r.json())
    finally:
        c.post("/logout")
```

保持相同 session 和 device 可追问。不要把本机 HTTP 接口直接暴露到公网。
