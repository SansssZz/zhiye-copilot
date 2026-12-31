import { useState, useEffect, useRef, FormEvent } from "react";
import { createRoot } from "react-dom/client";
type Runtime = {
  mode: "preview" | "local" | "pro";
  desktop: boolean;
  public_libraries: boolean;
  version: string;
};
type Task = {
  id: string;
  owner: string;
  kind: string;
  state: string;
  body: string;
};
type Entry = {
  id: string;
  question: string;
  answer: string;
  details: string;
  created: number;
};
type Workspace = {
  drafts: { id: string; title: string; day: string; reason: string }[];
  admin: boolean;
  models: string[];
  applications: Task[];
  history: Entry[];
  notes: { id: string; body: string }[];
  skills: Record<string, { title: string; plan: string[] }>;
};
type Reply = {
  suggestion?: string;
  answer: string;
  kind: string;
  strategy?: string;
  path?: string[];
  budget: { calls: number; used: number; limit: number };
  ms?: number;
  draft?: { id: string; title: string; reason: string; day: string };
  card?: {
    answer: string;
    docs: {
      name: string;
      text: string;
      url?: string;
      section?: string;
      page?: number;
    }[];
    trace_id: string;
  };
  approval?: string;
  resolved?: string;
  plan?: { question: string }[];
};
function ReplyBody({ reply }: { reply: Reply }) {
  const content = reply.card?.answer || reply.answer;
  // Keep the next action visible when an office step includes long quoted policies.
  const excerpts: string[] = [];
  const main = reply.kind === "office"
    ? content.replace(
        /^(相关制度原文，请核对适用条件：|Relevant excerpts from the original policy:)[\r]?\n((?:^> [^\n]*(?:\n|$))+)/gm,
        (_match, heading: string, quoted: string) => {
          excerpts.push(quoted.replace(/^> /gm, "").trim());
          return "";
        }
      ).trim()
    : content;
  if (!main || !excerpts.length) {
    return <p className="answer">{content}</p>;
  }
  return <>
    <p className="answer">{main}</p>
    <details className="policy">
      <summary>{content.includes("Relevant excerpts") ? "View the policy" : "查看相关制度原文"}</summary>
      {excerpts.map((excerpt, i) => <p key={i}>{excerpt}</p>)}
    </details>
  </>;
}

type Row = { q: string; r: Reply };
const sources = {
  office: "模拟公司",
  tidb: "TiDB 中文文档",
  github: "GitHub Docs",
  gitlab: "GitLab Handbook",
};
type Library = keyof typeof sources;
const prompts = {
  tidb: [
    "TiDB 从哪个版本开始支持断点备份？",
    "如何查看 BACKUP 和 RESTORE 任务？",
  ],
  github: [
    "How do I add people to my organization?",
    "What is an organization?",
  ],
  gitlab: [
    "How does general onboarding work?",
    "What is the code review process?",
  ],
};
const tabs = [
  "智能对话",
  "申请与审批",
  "个人记忆",
  "历史记录",
  "技能与工具",
  "评测中心",
];
const labels: Record<string, string> = {
  pending: "待审批",
  approved: "已通过",
  rejected: "未通过",
  cancelled: "已撤销",
  closed: "已关闭",
  attendance: "查看打卡",
  balance: "核对假期",
  calendar: "MCP 日历",
  policy: "核对制度",
  draft: "生成草稿",
  stats: "统计",
  summarize: "MCP 汇总",
  report: "生成报告",
  Verify: "核验",
  Planner: "规划",
  Replan: "重新规划",
  Retry: "重试",
  local: "本地 Qwen",
  openai: "OpenAI",
  deepseek: "DeepSeek",
};
const title = (s: string) => labels[s] || s;
const device = localStorage.getItem("zhiye-device") || crypto.randomUUID();
localStorage.setItem("zhiye-device", device);
async function api<T>(
  path: string,
  method = "GET",
  data?: unknown,
): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: { "X-Zhiye": "1", "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
  if (res.status === 401 && !["/me", "/login"].includes(path)) {
    location.reload();
    throw Error("请重新登录");
  }
  const v = await res.json();
  if (!res.ok)
    throw Error(
      typeof v.detail === "string" ? v.detail : "操作失败，请检查输入",
    );
  return v;
}
function Brand() {
  return (
    <div className="brand">
      <i>◫</i> 知页 <small>ZHIYE</small>
    </div>
  );
}
function App() {
  const [runtime, setRuntime] = useState<Runtime>();
  const lite = runtime?.mode === "preview";
  const version = lite ? "离线体验 · BM25 原文检索" : runtime?.mode === "pro" ? "本地 Qwen · BGE-M3" : "本地 Qwen · BGE";
  const [user, U] = useState(""),
    [error, E] = useState(""),
    [work, W] = useState<Workspace>(),
    [tab, T] = useState(0),
    [q, Q] = useState(""),
    [rows, R] = useState<Row[]>([]),
    [mode, M] = useState("smart"),
    [library, setLibrary] = useState<Library>("office"),
    [provider, P] = useState("local"),
    [busy, B] = useState(false),
    [save, S] = useState(false),
    [tools, H] = useState<{ name: string; description: string }[]>([]),
    [bench, V] = useState<{ name: string; passed: number; total: number }[]>(
      [],
    ),
    [plan, L] = useState(true);
  const inFlight = useRef(false);
  const sid = useRef<string>(crypto.randomUUID()),
    end = useRef<HTMLDivElement>(null);
  async function refresh() {
    W(await api<Workspace>("/office"));
  }
  async function enter() {
    const v = await api<{ employee: string }>("/me");
    U(v.employee);
    await refresh();
  }
  useEffect(() => {
    api<Runtime>("/capabilities").then(setRuntime).catch((e) => E(e.message));
    enter().catch((e) => {
      if (e.message !== "请登录") E(e.message);
    });
  }, []);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [rows, busy]);
  async function task(fn: () => Promise<void>) {
    if (inFlight.current) return;
    inFlight.current = true;
    B(true);
    E("");
    try {
      await fn();
    } catch (e) {
      E((e as Error).message);
    } finally {
      inFlight.current = false;
      B(false);
    }
  }
  async function login(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    await task(async () => {
      await api("/login", "POST", {
        employee: f.get("id"),
        password: f.get("pw"),
        remember: !!f.get("keep"),
      });
      await enter();
    });
  }
  function send(text: string) {
    if (busy || !text.trim()) return;
    if (
      provider !== "local" &&
      !confirm(
        "将当前输入发送给 " +
          title(provider) +
          "，可能计费。请确认没有内部资料或个人信息。",
      )
    )
      return;
    task(async () => {
      const body = {
        q: text,
        library,
        session: sid.current,
        mode,
        device,
        save_history: library === "office" && save,
        provider,
        public_text: provider !== "local",
        cloud_plan: plan,
      };
      let r = await api<Reply>("/chat", "POST", body);
      if (r.approval) {
        if (
          !confirm(
            "确认只读任务？\n" + r.plan?.map((p) => p.question).join(" / "),
          )
        )
          return;
        r = await api<Reply>("/chat", "POST", {
          ...body,
          q: r.resolved,
          approval: r.approval,
        });
      }
      Q((value) => (value === text ? "" : value));
      R((a) => [...a, { q: text, r }]);
      await refresh();
    });
  }
  function update(id: string, action: string) {
    if (!confirm("确认执行此操作？")) return;
    task(async () => {
      try {
        await api("/office/applications/" + id + "/" + action, "POST");
      } catch (e) {
        try {
          await refresh();
        } catch {
          throw Error("提交结果未知，请在申请与审批中刷新核对。");
        }
        throw Error(
          (e as Error).message + " · 已重新查询申请状态，请核对后再操作。",
        );
      }
      if (["cancel", "submit"].includes(action) && !rows.some((x) => x.r.draft?.id === id))
        E(action === "submit" ? "已提交，申请编号 " + id : "已撤销草稿");
      R((a) =>
        a.map((x) =>
          x.r.draft?.id === id
            ? {
                ...x,
                r: {
                  ...x.r,
                  draft: undefined,
                  answer:
                    action === "submit"
                      ? "已提交，申请编号 " + id
                      : "已撤销草稿",
                },
              }
            : x,
        ),
      );
      await refresh();
    });
  }
  function switchLibrary(next: Library) {
    sid.current = crypto.randomUUID();
    setLibrary(next);
    R([]);
    Q("");
    E("");
    P("local");
    M(next === "office" ? "smart" : "kb");
    nav(0);
  }
  function nav(n: number) {
    T(n);
    E("");
    if (n === 4) task(async () => H(await api("/office/tools")));
    if (n === 5) task(async () => V(await api("/office/benchmark")));
  }
  const notice = error && <div role="alert">{error}</div>;
  if (!work)
    return (
      <main className="gate">
        <form onSubmit={login}>
          <Brand />
          <h1>登录工作台</h1>
          {runtime && <p className="profile" data-mode={runtime.mode}>{version}</p>}
          {runtime?.desktop ? (
            <div className="rolePicker">
              <p>选择一个模拟身份，体验申请与审批。数据只保存在这台电脑上。</p>
              {["E001", "A001", "E002", "E003", "E004"].map((id) =>
                <button key={id} data-role={id} type="button" disabled={busy}
                  onClick={() => task(async () => {
                    await api("/desktop/session/" + id, "POST");
                    await enter();
                  })}>
                  {id === "A001" ? "管理员" : "员工"}　{id}
                </button>
              )}
            </div>
          ) : <p>使用本机员工或管理员账号</p>}
          <details open={!runtime?.desktop}>
            <summary>工号与密码登录</summary>
          <label>
            工号
            <input
              required
              name="id"
              autoComplete="username"
              placeholder="请输入工号"
            />
          </label>
          <label>
            密码
            <input
              required
              type="password"
              name="pw"
              autoComplete="current-password"
              placeholder="请输入登录密码"
            />
          </label>
          <label>
            <input type="checkbox" name="keep" /> 保持登录 7 天
          </label>
          <button disabled={busy} className="primary">
            进入工作台　→
          </button>
          </details>
          {notice}
        </form>
      </main>
    );
  const examples = [
    "今天的打卡记录是什么？",
    "申请明天一天年假，原因：个人事务",
    "帮我申请昨天补卡",
    "生成问答质量报告并创建工单",
    "新员工如何申请仓库权限？",
    "查询工单 IT-101",
  ];
  return (
    <main>
      <aside>
        <Brand />
        <button
          className="new"
          disabled={busy}
          onClick={() => {
            sid.current = crypto.randomUUID();
            R([]);
            Q("");
            nav(0);
          }}
        >
          ＋　新对话
        </button>
        <nav>
          {tabs.map((t, i) => (
            <button
              key={t}
              data-tab={i}
              className={tab === i ? "active" : ""}
              disabled={busy}
              onClick={() => nav(i)}
            >
              {t}
            </button>
          ))}
          <a href="/classic">知识库与统计 ↗</a>
        </nav>
        <footer>
          {user} · {work.admin ? "管理员" : "员工"}
          <button data-logout="1" disabled={busy}
            onClick={() =>
              task(async () => {
                await api("/logout", "POST");
                location.reload();
              })
            }
          >
            退出
          </button>
        </footer>
      </aside>
      <section>
        <header>
          <b>{tabs[tab]}</b>
          <small>
            {library === "office" ? "模拟办公 · " + version : "公开资料 · 仅本机查询"}
          </small>
        </header>
        {notice}
        <div className="content">
          {tab === 0 && (
            <>
              {library === "office" &&
                work.drafts
                  .filter((d) => !rows.some((x) => x.r.draft?.id === d.id))
                  .map((d) => (
                    <div className="panel resumeDraft" key={d.id}>
                      <small>待确认 · 仅本人可见</small>
                      <h3>
                        {d.title} · {d.day}
                      </h3>
                      <p>{d.reason}</p>
                      <button
                        disabled={busy}
                        className="primary"
                        onClick={() => update(d.id, "submit")}
                      >
                        确认提交
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => update(d.id, "cancel")}
                      >
                        撤销
                      </button>
                    </div>
                  ))}
              {library !== "office" && !rows.length && !busy && (
                <div className="welcome">
                  <small>公开资料 / {sources[library]}</small>
                  <h1>
                    阅读{library === "tidb" ? "中文技术文档" : "英文手册"}
                  </h1>
                  <p>
                    可用中文或英文提问。只查所选来源，不执行办公操作，不保存到工作历史。
                  </p>
                  <div className="grid">
                    {prompts[library].map((t) => (
                      <button key={t} onClick={() => Q(t)}>
                        {t}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {library === "office" && !rows.length && !busy && (
                <div className="welcome">
                  <small>工作助手　/　{user}</small>
                  <h1>今天想处理什么？</h1>
                  <p>查制度、核对考勤或起草申请。提交前由你确认。</p>
                  <div className="grid">
                    {examples.map((t, i) => (
                      <button key={t} data-example={i} onClick={() => Q(t)}>
                        <small>
                          {
                            [
                              "考勤",
                              "年假",
                              "补卡",
                              "数据分析",
                              "知识库",
                              "工单",
                            ][i]
                          }
                          　↗
                        </small>
                        {t}
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {rows.map(({ q, r }, i) => (
                <article key={i}>
                  <div className="bubble">{q}</div>
                  <small data-calls={r.budget.calls}>
                    知页　·　{r.strategy || "本地"}　/　{r.budget.used}{" "}
                    tokens　/　{r.budget.calls} 次调用　{r.ms} ms
                  </small>
                  {r.path && (
                    <div className="steps">{r.path.map(title).join(" → ")}</div>
                  )}
                  <ReplyBody reply={r} />
                  {r.suggestion && (
                    <button
                      onClick={() =>
                        task(async () => {
                          await api("/office/notes", "POST", {
                            text: r.suggestion,
                          });
                          await refresh();
                          E("已保存，可在个人记忆中管理");
                        })
                      }
                    >
                      确认保存 90 天 · {r.suggestion}
                    </button>
                  )}
                  {r.card?.docs.map((d, j) => (
                    <details key={j}>
                      <summary>
                        {j + 1}. {d.name}{d.section && d.section !== d.name && " · " + d.section}
                      </summary>
                      {d.url && (
                        <a
                          href={d.url}
                          rel="noopener noreferrer"
                          target="_blank"
                        >
                          查看原文 ↗
                        </a>
                      )}
                      {d.text}
                    </details>
                  ))}
                  {r.card?.trace_id &&
                    [true, false].map((v) => (
                      <button
                        key={String(v)}
                        onClick={() =>
                          task(async () => {
                            await api(
                              "/feedback?trace_id=" +
                                r.card?.trace_id +
                                "&helpful=" +
                                v,
                              "POST",
                            );
                            E("已记录反馈");
                          })
                        }
                      >
                        {v ? "有帮助" : "需改进"}
                      </button>
                    ))}
                  {r.draft && work.drafts.some((d) => d.id === r.draft?.id) && (
                    <div className="panel">
                      <b>
                        {r.draft.title} · {r.draft.day}
                      </b>
                      <p>{r.draft.reason}</p>
                      <button
                        className="primary"
                        disabled={busy}
                        data-action="submit" onClick={() => update(r.draft!.id, "submit")}
                      >
                        确认提交
                      </button>
                      <button
                        disabled={busy}
                        onClick={() => update(r.draft!.id, "cancel")}
                      >
                        撤销
                      </button>
                    </div>
                  )}
                  {r.answer && r.path?.includes("report") && (
                    <a
                      download="知识库质量报告.md"
                      href={
                        "data:text/markdown;charset=utf-8," +
                        encodeURIComponent(r.answer)
                      }
                    >
                      下载报告 ↓
                    </a>
                  )}
                </article>
              ))}
              {busy && <p>正在规划并执行任务…</p>}
              <div ref={end} />
            </>
          )}
          {tab === 1 && (
            <>
              <h2>申请与审批</h2>
              <button disabled={busy} onClick={() => task(refresh)}>
                刷新申请状态
              </button>
              <p>草稿在对话中确认后显示于此。年假批准后扣减一天。</p>
              {!work.applications.length && "暂无记录"}
              {work.applications.map((a) => (
                <article key={a.id}>
                  <small>
                    {a.owner} / {a.id} · {title(a.state)}
                  </small>
                  <h3>
                    {work.skills[a.kind].title} · {JSON.parse(a.body).day}
                  </h3>
                  <p>{JSON.parse(a.body).reason}</p>
                  {work.admin && a.state === "pending" && (
                    <>
                      <button disabled={busy} data-action="approve" onClick={() => update(a.id, "approve")}>
                        通过
                      </button>
                      <button disabled={busy} onClick={() => update(a.id, "reject")}>
                        驳回
                      </button>
                    </>
                  )}
                  {work.admin &&
                    a.kind === "ticket" &&
                    a.state === "approved" && (
                      <button onClick={() => update(a.id, "close")}>
                        关闭工单
                      </button>
                    )}
                </article>
              ))}
            </>
          )}
          {tab === 2 && (
            <>
              <h2>个人记忆</h2>
              <p>
                普通聊天按语义召回。仅保存非敏感信息，90
                天有效。同名字段会更新。
              </p>
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  const f = e.currentTarget;
                  task(async () => {
                    await api("/office/notes", "POST", {
                      text: new FormData(f).get("text"),
                    });
                    f.reset();
                    await refresh();
                  });
                }}
              >
                <input
                  name="text"
                  placeholder="岗位：Java 后端开发"
                  maxLength={120}
                  required
                />
                <button className="primary">确认保存</button>
              </form>
              {work.notes.map((n) => (
                <article key={n.id}>
                  {n.body}　
                  <button
                    onClick={() =>
                      task(async () => {
                        await api("/office/notes/" + n.id, "DELETE");
                        await refresh();
                      })
                    }
                  >
                    删除
                  </button>
                </article>
              ))}
            </>
          )}
          {tab === 3 && (
            <>
              <h2>历史记录</h2>
              <p>只显示主动保存的最近 30 天对话，最多 100 条。</p>
              <button
                onClick={() =>
                  confirm("删除全部已保存记录？") &&
                  task(async () => {
                    await api("/office/history", "DELETE");
                    await refresh();
                  })
                }
              >
                清空记录
              </button>
              {work.history.map((h) => (
                <article key={h.id}>
                  <small>
                    {new Date(h.created * 1000).toLocaleString()} ·{" "}
                    {JSON.parse(h.details).budget.used} tokens
                  </small>
                  <h3>{h.question}</h3>
                  <p>{h.answer}</p>
                  <button
                    onClick={() => {
                      switchLibrary("office");
                      Q(h.question);
                      nav(0);
                    }}
                  >
                    再次提问
                  </button>
                </article>
              ))}
            </>
          )}
          {tab === 4 && (
            <>
              <h2>本地 MCP 工具</h2>
              {tools.map((t) => (
                <p key={t.name}>
                  {t.name} · {t.description}
                </p>
              ))}
              <h2>工作技能</h2>
              {Object.values(work.skills).map((s) => (
                <article key={s.title}>
                  {s.title}
                  <div className="steps">{s.plan.map(title).join(" → ")}</div>
                </article>
              ))}
            </>
          )}
          {tab === 5 && (
            <>
              <h2>离线回归评测</h2>
              <p>
                V40 本地复测记录。问答、检索和办公任务分别计分，使用模拟数据与程序判定。
                留出题已经复测，旧版探针含重复问法。公开数据集的历史结果单列。
              </p>
              {bench.map((b) => (
                <article key={b.name}>
                  <b>
                    {b.name}　{b.passed} / {b.total}
                  </b>
                  <progress max={b.total} value={b.passed} />
                </article>
              ))}
            </>
          )}
        </div>
        {tab === 0 && (
          <div className="bottom">
            <div className="composer">
              <textarea
                maxLength={300}
                placeholder="输入问题，Enter 发送，Shift + Enter 换行"
                disabled={busy}
                value={q}
                onChange={(e) => Q(e.target.value)}
                onKeyDown={(e) => {
                  if (
                    e.key === "Enter" &&
                    !e.shiftKey &&
                    !e.nativeEvent.isComposing
                  ) {
                    e.preventDefault();
                    send(q);
                  }
                }}
              />
              <div className="bar">
                <select
                  aria-label="资料来源"
                  value={library}
                  disabled={busy}
                  onChange={(e) => switchLibrary(e.target.value as Library)}
                >
                  {Object.entries(sources).filter(([k]) => k === "office" || runtime?.public_libraries).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="模式"
                  disabled={busy || library !== "office"}
                  value={mode}
                  onChange={(e) => {
                    M(e.target.value);
                    if (e.target.value === "kb") P("local");
                  }}
                >
                  <option value="smart">智能助手</option>
                  {!lite && <option value="deep">深度分析</option>}
                  <option value="kb">知识库问答</option>
                </select>
                <select
                  aria-label="模型"
                  disabled={busy || lite || mode === "kb"}
                  value={provider}
                  onChange={(e) => P(e.target.value)}
                >
                  {work.models.map((m) => (
                    <option key={m} value={m}>
                      {lite ? "离线检索" : title(m)}
                    </option>
                  ))}
                </select>
                {provider !== "local" && (
                  <label>
                    <input
                      type="checkbox"
                      checked={plan}
                      onChange={(e) => L(e.target.checked)}
                    />
                    云端路由
                  </label>
                )}
                <label>
                  <input
                    type="checkbox"
                    disabled={library !== "office"}
                    checked={library === "office" && save}
                    onChange={(e) => S(e.target.checked)}
                  />
                  保存历史
                </label>
                <button
                  className="primary"
                  disabled={busy || !q.trim()}
                  onClick={() => send(q)}
                >
                  发送 ↑
                </button>
              </div>
            </div>
          </div>
        )}
      </section>
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
