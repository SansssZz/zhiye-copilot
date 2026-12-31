"use strict";
const steps = [
  ["desk", "从一项任务开始", "选上方场景看运行截图。此网页不连接模型，也不接收个人数据。"],
  ["evidence", "新员工如何申请仓库权限？", "本地模型模式使用语义与关键词检索。回答附上《仓库访问》的原文出处，方便核实审批人。"],
  ["draft", "帮我申请昨天补卡", "离线模式先追问原因。补充“地铁延误”后生成草稿，确认前可以修改或撤销。"],
  ["approved", "切换到管理员完成审批", "管理员查看待办并批准，员工可以查询结果。重复提交同一申请不会多生成一条记录。"],
  ["report", "生成问答质量报告", "按当前账号读取模拟使用记录，汇总请求量和证据不足率。报告可下载为 Markdown。"],
];
const byId = id => document.getElementById(id);
const controls = Array.from(document.querySelectorAll("[data-step]"));
let index = 0;
function show(i) {
  index = (i + steps.length) % steps.length;
  const [image, title, text] = steps[index];
  controls.forEach((control, j) => control.setAttribute("aria-pressed", String(j === index)));
  byId("scene").alt = "知页工作台实录 · " + title;
  byId("scene").src = "./" + image + ".png";
  byId("zoom").href = "./" + image + ".png";
  byId("label").textContent = title;
  byId("desc").textContent = text;
  byId("counter").textContent = "0" + (1 + index) + " / 05";
}
controls.forEach((button, i) => {
  button.addEventListener("click", () => show(i));
  button.addEventListener("keydown", event => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    show(i + (event.key === "ArrowRight" ? 1 : -1));
    controls[index].focus();
  });
});
byId("next").addEventListener("click", () => show(index + 1));
