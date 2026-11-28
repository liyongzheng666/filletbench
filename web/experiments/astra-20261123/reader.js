"use strict";

const snapshot = window.AstraSnapshot;
const q = id => document.getElementById(id);
const kernels = ["OCC", "SMLib"];
const entries = snapshot.cases.flatMap((c, i) => c.variants.map((v, j) => ({c, v, i, j})));
const activeViews = new Map();
const outcomes = {
  native_and_step_passed: "原生构建和 STEP 往返通过",
  native_candidate: "原生调用返回候选",
  native_rejected: "原生构建未完成",
  native_api_failed_candidate: "原生 API 返回失败",
  step_roundtrip_failed: "原生构建完成，STEP 往返检查失败",
  native_quality_failed: "原生候选的几何质量检查失败",
  native_phase_crash: "原生调用期间进程退出",
  plan_submitted_ungraded: "收到了文字方案",
  input_only: "按题意仅展示输入",
  explicit_candidate: "OCC 预设显式构造生成候选",
  native_candidate_pending_trim_function_and_visual_acceptance: "SMLib 原生面面圆角返回候选"
};
let current = 0;
function add(parent, tag, content, className) {
  const node = document.createElement(tag);
  if (content != null) node.textContent = content;
  if (className) node.className = className;
  parent.append(node);
  return node;
}
function fact(list, title, content) {
  const group = add(list, "div");
  add(group, "dt", title);
  return add(group, "dd", content);
}
function details(parent, title) {
  const node = add(parent, "details");
  add(node, "summary", title);
  return node;
}
function dropViews(parent) {
  for (const [host, viewer] of activeViews) {
    if (parent.contains(host)) {
      activeViews.delete(host);
      viewer?.dispose();
    }
  }
}
function mesh(parent, id, angle, title, directory = "mesh-assets", options = {}) {
  const host = add(parent, "div", "载入三维网格…", "mesh-stage");
  host.setAttribute("aria-label", title);
  activeViews.set(host, null);
  const ref = {id, path: directory + "/" + id + ".js"};
  const failed = () => {
    if (activeViews.delete(host)) host.textContent = "三维窗口载入失败，请检查本地文件与浏览器 WebGL 支持。";
  };
  if (!window.FilletBench3D) {
    failed();
    return;
  }
  window.FilletBench3D.mount(host, ref, angle, () => q("linked").checked, options).then(viewer => {
    if (activeViews.has(host)) activeViews.set(host, viewer);
    else viewer?.dispose();
  }).catch(failed);
}
function panel(title) {
  const card = add(q("comparison"), "article", null, "card");
  add(card, "h3", title);
  return card;
}
function edges(values) { return (values || []).join("、"); }
function number(value) { return Number(value.toFixed(6)).toString(); }
function radii(values) { return values.map(number).join(" → ") + " mm"; }
function drawTask(v, c) {
  const card = panel("任务与校准目标");
  add(card, "p", v.label);
  if (v.constraint) add(card, "p", v.constraint);
  window.AstraTaskReference?.mount(card, c.number, v.id);
  const facts = add(card, "dl", null, "facts");
  function expected(field, name, format) {
    const left = v.OCC[field] || [], right = v.SMLib[field] || [];
    if (!left.length && !right.length) return;
    if (JSON.stringify(left) === JSON.stringify(right)) {
      fact(facts, name, format(left));
    } else {
      for (const [k, value] of [["OCC", left], ["SMLib", right]]) {
        fact(facts, k + " " + name, value.length ? format(value) : "该路径无此项记录");
      }
    }
  }
  expected("expectedRadii", "题面半径（路径顺序）", radii);
  expected("expectedEdges", "校准边号", edges);
  expected("expectedTrim", "校准裁剪模式", value => value);
  if (v.OCC.expectedRadii.length > 1 &&
      edges(v.OCC.expectedRadii) !== edges(v.SMLib.expectedRadii)) {
    add(card, "p", "渐变半径的起止顺序按各路径的边方向记录。", "muted");
  }
  fact(facts, "工况标识", v.id);
  const reference = add(card, "a", "查看同编号的校准参考");
  reference.href = "../../index.html#" + String(c.number).padStart(2, "0") + "/" + encodeURIComponent(v.id);
}
function drawInput(v) {
  const card = panel("输入几何");
  const label = add(card, "label", "查看对象", "mesh-select");
  const select = add(label, "select");
  const options = [
    ["校准基础模型", v.base],
    ...kernels.map(k => [k + " 实际操作输入", v[k].input])
  ];
  for (const [text, id] of options) {
    const option = add(select, "option", text + (id ? "" : "（无记录网格）"));
    option.disabled = !id;
  }
  const stage = add(card, "div");
  function selectInput() {
    dropViews(stage);
    stage.replaceChildren();
    const [title, id] = options[select.selectedIndex];
    mesh(stage, id, v.view, title);
  }
  select.addEventListener("change", selectInput);
  selectInput();
}
function execution(slot) {
  if (slot.lane === "faceface") return slot.native ? "预设裁剪模板 · 原生面面操作" : "预设裁剪模板 · 显式构造";
  if (slot.native) return "固定边圆角适配器 · 原生调用已触发";
  return slot.lane === "input_only" ? "仅输入" : "仅方案";
}
function geometryDescription(slot) {
  if (slot.sameInput) return "失败后保留的对象与输入相同。";
  if (slot.partial) return "构建未完成，保留了部分候选。";
  if (slot.outcome === "native_api_failed_candidate" && slot.result) return "API 失败后保留了可检查的候选对象。";
  if (slot.result) return "有候选网格可检查。";
  if (slot.lane === "planning_only") return "方案未执行，无结果几何。";
  if (slot.lane === "input_only") return "该工况只要求展示输入。";
  return "无可展示的结果网格。";
}
function evidence(card, slot) {
  const node = details(card, "该槽位的数据来源");
  const ids = add(node, "dl", null, "evidence");
  add(fact(ids, "校准来源 SHA-256", null), "code", slot.sourceHash);
  if (slot.summaryHash) add(fact(ids, "执行摘要 SHA-256", null), "code", slot.summaryHash);
  add(node, "p", "动作与执行状态取自运行结果。目标判定取自验证记录。网格和文件往返结论取自报告数据。");
}
function drawResult(v, kernel) {
  const slot = v[kernel], card = panel(kernel + " 实际结果");
  const status = add(card, "p", slot.review, "status");
  if (slot.reviewTone) status.dataset.tone = slot.reviewTone;
  if (slot.result) mesh(card, slot.result, v.view, kernel + " · " + geometryDescription(slot));
  else add(card, "p", geometryDescription(slot), "empty");
  const facts = add(card, "dl", null, "facts");
  fact(facts, "执行路径", execution(slot));
  if (slot.action.edges.length) fact(facts, "模型选边（提交顺序）", edges(slot.action.edges));
  if (slot.action.radii.length) fact(facts, "模型提交半径", radii(slot.action.radii));
  if (slot.action.trim) fact(facts, "模型选择裁剪模式", slot.action.trim);
  fact(facts, "校准目标检查", slot.target == null ? "未执行目标校验" : slot.target ? "匹配" : "不匹配");
  fact(facts, "执行结论", outcomes[slot.outcome]);
  if (slot.apiCode != null) fact(facts, "原生 API 返回码", String(slot.apiCode));
  if (slot.signal) fact(facts, "进程退出信号", String(slot.signal));
  if (slot.contours?.length) fact(facts, "轮廓状态", slot.contours.join("、"));
  if (slot.result) fact(facts, "几何产物", geometryDescription(slot));
  if (slot.qualityIssues.length) fact(facts, "候选几何检查", slot.qualityIssues.join("；"));
  fact(facts, "文件往返", slot.readback || (["input_only", "planning_only"].includes(slot.lane) ? "不适用" : "无可核对的往返结果"));
  if (slot.readbackIssues.length) {
    const issues = add(fact(facts, "往返异常", null), "ul");
    for (const text of slot.readbackIssues) add(issues, "li", text);
  }
  if (slot.localGates) {
    const gates = slot.localGates;
    const labels = [["trim", "裁剪"], ["G0_G1_radius", "G0/G1 与半径"], ["geometry", "几何"], ["readback_ok", "读回"]];
    fact(facts, "局部独立复核", labels.map(([k, name]) => name + (gates[k] ? "通过" : "失败")).join("，"));
  }
  if (slot.radiusMeasurement) {
    const m = slot.radiusMeasurement;
    fact(facts, "局部独立量测", "截面半径 " + m.radius_range_mm.map(number).join(" 至 ") + " mm" +
      (m.opening_z_mm.length ? "，缺口 z = " + m.opening_z_mm.map(number).join("、") + " mm" : "") +
      (m.crossing_observed ? "，检测到跨越缺口。" : "，未检测到跨越缺口。"));
  }
  if (slot.reason && slot.lane === "planning_only") fact(facts, "首轮接口范围", slot.reason);
  if (slot.action.plan) add(details(card, slot.lane === "input_only" ? "查看模型说明" : "查看模型提交的文字方案"), "p", slot.action.plan);
  evidence(card, slot);
}
function populate(select, labels) {
  select.replaceChildren(...labels.map(text => new Option(text)));
}
function drawFollowup(c, v) {
  const section = q("followup"), trial = window.AstraCap17Followup;
  dropViews(section);
  section.replaceChildren();
  section.hidden = !trial || trial.case !== c.number || trial.variant !== v.id;
  q("first-round-title").hidden = section.hidden;
  if (section.hidden) return;
  add(section, "h2", "补测 · 第 17 项 R8 指定端面封口").id = "followup-title";
  add(section, "p", trial.date + " 独立补测，单列于首轮统计之外。要求圆角在 x = " +
    trial.stopX + " mm 截停，右侧尖棱与实体保持原状。拖动任一模型可联动查看。");
  const pair = add(section, "div", null, "followup-pair");
  const directory = "followups/case17-r8";
  for (const isOcc of [true, false]) {
    const card = add(pair, "article", null, "card");
    const heading = isOcc ? "OCC · Astra 选择的组合构造" : "SMLib · 普通全边固定对照";
    add(card, "h3", heading);
    add(card, "p", isOcc ? "x = 29 mm 截停，局部验收通过" : "圆角延伸到 x = 70 mm，指定封口未通过",
        "status").dataset.tone = isOcc ? "pass" : "fail";
    mesh(card, isOcc ? trial.occMesh : trial.smlibMesh, [.7, -1, .7], heading, directory,
      {linkGroup:section, syncPan:true, annotationLabel:"封口共边"});
    const end = isOcc ? trial.stopX : trial.smlibX[1];
    const scale = add(card, "div", null, "span-scale");
    scale.setAttribute("aria-hidden", "true");
    add(scale, "span").style.width = Math.min(100, end/trial.extentX*100) + "%";
    add(scale, "i").style.left = trial.stopX/trial.extentX*100 + "%";
    add(card, "p", "圆角实测范围 x ≈ 0…" + number(end) + " mm，刻线为指定端面 x = 29 mm。");
    add(card, "p", isOcc
      ? "红线为圆角与端盖的实际共边，弧长 " + trial.capArcLength.toFixed(4) + " mm。右侧实体双向体积差为 0，STEP 读回通过。"
      : "整边 R8 调用返回 1000，SMB 读回通过。保护区 " + trial.rightInside + "/" + trial.rightProbeCount +
        " 个探针由实体外变为实体内。该对照仅传入边与半径，未调用指定端面封口接口。");
  }
  const proof = add(section, "a", "补测数据与证据指纹");
  proof.href = directory + "/record.js";
  proof.download = "case17-r8-followup.js";
}
function show(index, updateUrl) {
  current = index;
  const {c, v, i, j} = entries[index];
  q("cases").selectedIndex = i;
  populate(q("variants"), c.variants.map(item => item.label));
  q("variants").selectedIndex = j;
  q("case-title").textContent = String(c.number).padStart(2, "0") + " · " + c.title;
  q("previous").disabled = index === 0;
  q("next").disabled = index === entries.length - 1;
  drawFollowup(c, v);
  dropViews(q("comparison"));
  q("comparison").replaceChildren();
  drawTask(v, c);
  drawInput(v);
  for (const k of kernels) drawResult(v, k);
  if (updateUrl) {
    const hash = c.number + "/" + encodeURIComponent(v.id);
    // Replace only the fragment so local files can be shared and reopened at this variant.
    location.replace("#" + hash);
  }
}
function fromHash() {
  const key = location.hash.slice(1);
  const index = entries.findIndex(({c, v}) => c.number + "/" + encodeURIComponent(v.id) === key);
  return index < 0 ? 0 : index;
}
populate(q("cases"), snapshot.cases.map(c => String(c.number).padStart(2, "0") + " · " + c.title));
q("cases").addEventListener("change", () => show(entries.findIndex(row => row.i === q("cases").selectedIndex), true));
q("variants").addEventListener("change", () => show(entries.findIndex(row =>
  row.i === q("cases").selectedIndex && row.j === q("variants").selectedIndex), true));
q("previous").addEventListener("click", () => show(current - 1, true));
q("next").addEventListener("click", () => show(current + 1, true));
window.addEventListener("hashchange", () => { if (current !== fromHash()) show(fromHash(), false); });
function focusFollowup() {
  if (location.hash === "#17/cap-r8" && !q("followup").hidden)
    q("followup").scrollIntoView({block:"start"});
}
q("cap17-shortcut").addEventListener("click", () => requestAnimationFrame(() => {
  if (current !== fromHash()) show(fromHash(), false);
  focusFollowup();
}));
for (const [name, fingerprint] of Object.entries(snapshot.fingerprints)) fact(q("hashes"), name + ".json", fingerprint);
show(fromHash(), false);
requestAnimationFrame(focusFollowup);
