const fs = require("fs"),
  { chromium } = require("playwright"),
  assert = require("node:assert/strict");
(async () => {
  const root =
    process.env.ZHIYE_PREVIEW_ROOT ||
    fs.readFileSync("data/preview-dir", "utf8");
  const base =
    "http://127.0.0.1:" + (process.env.ZHIYE_PREVIEW_PORT || "18785");
  const b = await chromium.launch({ channel: "chrome" });
  const p = await b.newPage();
  p.setDefaultTimeout(25000);
  let decline = false;
  p.on("dialog", (d) => (decline ? d.dismiss() : d.accept()));
  p.on("pageerror", (e) => console.error(e.message));
  const click = (t) => p.getByRole("button", { name: t, exact: true }).click();
  const wait = (t) => p.getByText(t, { exact: false }).first().waitFor();
  async function login(id) {
    await p.goto(base + "/");
    await p.fill("[name=id]", id);
    await p.fill(
      "[name=pw]",
      fs
        .readFileSync(root + "/初始账号.txt", "utf8")
        .split(id + "  ")[1]
        .split("\n")[0],
    );
    await p.click(".primary");
    await wait("今天想处理什么");
  }
  const send = async (q) => {
    await p.fill("textarea", q);
    await p.press("textarea", "Enter");
  };
  try {
    await login("E004");
    await p.screenshot({
      path: process.env.ZHIYE_PREVIEW_ROOT
        ? root + "/newdesk.png"
        : "data/newdesk.png",
    });
    await p.getByLabel("资料来源").selectOption("tidb");
    await wait("阅读中文技术文档");
    assert(await p.getByLabel("模式").isDisabled());
    await p.getByLabel("资料来源").selectOption("office");
    await p.route(
      "**/chat",
      (r) => r.fulfill({ status: 503, json: { detail: "模拟网络失败" } }),
      { times: 1 },
    );
    await send("未发送的消息");
    await wait("模拟网络失败");
    assert.equal(await p.inputValue("textarea"), "未发送的消息");
    await p.getByText("保存历史").click();
    await send("帮我申请昨天补卡");
    await wait("请补充原因");
    await send("地铁延误");
    await wait("确认提交");
    const workspace = async () =>
      await p.evaluate(
        async () =>
          await (
            await fetch("/office", { headers: { "X-Zhiye": "1" } })
          ).json(),
      );
    const first = await workspace();
    assert.equal(first.drafts.length, 1);
    const yesterday = new Date();
    yesterday.setDate(yesterday.getDate() - 1);
    const iso = (d) =>
      [
        d.getFullYear(),
        String(d.getMonth() + 1).padStart(2, "0"),
        String(d.getDate()).padStart(2, "0"),
      ].join("-");
    const draft = first.drafts[0];
    assert.equal(draft.day, iso(yesterday));
    assert.equal(draft.reason, "地铁延误");
    decline = true;
    await click("确认提交");
    decline = false;
    assert.equal((await workspace()).applications.length, 0);
    await p.reload();
    await wait("待确认 · 仅本人可见");
    assert.equal((await workspace()).drafts[0].id, draft.id);
    await click("确认提交");
    await wait("已提交，申请编号");
    const submitted = await workspace();
    assert.equal(submitted.applications.length, 1);
    assert.equal(submitted.applications[0].id, draft.id);
    assert.equal(submitted.applications[0].state, "pending");
    await send("帮我申请补卡，原因：车辆故障");
    await wait("确认提交");
    await click("撤销");
    await wait("已撤销草稿");
    assert.equal((await workspace()).drafts.length, 0);
    console.log(
      "PASS source switch / 503 input / yesterday / free text / decline / reload / cancel",
    );
    await click("历史记录");
    await wait("地铁延误");
    await click("技能与工具");
    await wait("Calculate the insufficient");
    await click("评测中心");
    await wait("办公意图");
    await wait("首阶段意图");
    await wait("留出 · 办公任务");
    await p.setViewportSize({ width: 390, height: 844 });
    await click("智能对话");
    assert(
      await p.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    );
    await click("退出");
    await p.waitForSelector("[name=id]");
    await login("A001");
    await click("申请与审批");
    await p
      .locator("article")
      .filter({ hasText: draft.id })
      .getByRole("button", { name: "通过", exact: true })
      .click();
    await wait("已通过");
    assert.equal(
      (await workspace()).applications.find((a) => a.id === draft.id).state,
      "approved",
    );
    console.log("PASS");
  } finally {
    await b.close();
  }
})().catch((e) => {
  console.error(e.message);
  process.exitCode = 1;
});
