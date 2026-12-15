# 知页 API
运行后访问 /docs 调试。完整参数、请求体与校验条件见 [OpenAPI](openapi.json)。除首页、健康、评测、监控和文档外，添加 Authorization 头，值为 Bearer 加空格加终端令牌或 /session 返回的 access。演示角色共享，不对公网开放服务。

|方法|路径|用途|
|---|---|---|
|GET|/health|进程探活|
|GET|/evaluation|读取模拟检索评测|
|GET|/|打开工作台|
|POST|/session|换取角色会话令牌|
|POST|/jobs/{kind}|提交只读统计任务|
|GET|/jobs/{job_id}|读取本角色任务状态和结果|
|GET|/documents|文档列表或管理员上传新版本|
|POST|/documents|文档列表或管理员上传新版本|
|DELETE|/documents/{name}|管理员撤下文档|
|POST|/search|当前可见文档检索|
|POST|/ask|问答与引用|
|POST|/ask/stream|逐行 JSON 问答事件|
|POST|/data/query|生成受控的只读聚合查询|
|POST|/assistant|规划、确认并执行复合任务|
|GET|/analytics|按模式聚合用量|
|GET|/overview|运行概览|
|GET|/versions|管理员检查版本|
|POST|/restore|管理员恢复指定版本|
|GET|/traces/{trace_id}|查看问答轨迹|
|GET|/sources/{chunk_id}|验证片段当前是否可见|
|POST|/media/search|检索图文区域|
|GET|/regions/{chunk_id}|原图区域与表格单元格|
|POST|/regions/{chunk_id}/ask|就指定区域运行本地视觉问答|
|POST|/feedback|提交或覆盖反馈|
|GET|/metrics|Prometheus 文本指标|

## 操作示例

```sh
base=http://127.0.0.1:8773
curl -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"q":"工单 IT-101？按模式统计请求量？","session":"demo"}' "$base/assistant"
curl -H "Authorization: Bearer $TOKEN" -F file=@example.pdf "$base/documents?scope=admin"
```

- /ask 返回 answer、docs、status、trace_id，/ask/stream 按行读取事件。/search 和 /media/search 返回可见片段数组。/regions 返回 png（Base64）、page、bbox、cells。
- /assistant 返回 path、strategy、results 和 answer。三项任务首次只返回待确认 plan 和 approval。确认时原样重发相同会话和问题并附 approval。不要自动确认。
- /data/query 返回 plan、sql、rows、unit、summary。/jobs 返回 id，再轮询对应任务直到 SUCCESS 或 FAILURE。结果有效一小时。
- 401 令牌无效，403 无管理员权限，404 资源不可见，409 确认失效，413 文件过大，422 输入无效，429 限流，503 可选服务不可用。
## V14 对话

POST /chat 使用已登录角色，发送 JSON，例如

```json
{"q":"工单 IT-101 下一步怎么办","session":"trial","device":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","mode":"smart"}
```

实际使用时生成随机 UUID 作为 device，新对话更换 session。mode 可选 smart、deep、kb。返回 kind 和 budget，知识回答在 card 中，工具轨迹在 path、results 中，其余回答读 answer。收到 approval 后展示 plan，用户确认后使用原 session、device、mode 和 resolved 作为 q，附上 approval 重发。确认过期或不匹配返回 409。预算不足返回 kind=budget。

GET /evaluation/chat 需要身份令牌，读取最近一次离线对话评测快照。详见 [V14](../versions/V14.md)。

## V23 工作台
[API 配置与调用](API-SETUP.md)。GET /office 返回当前身份的功能、记忆、申请和历史。POST /office/applications/{ident}/{action} 更新草稿或审批状态。GET /office/tools 发现 MCP 工具。GET /office/benchmark 返回离线回归结果。
