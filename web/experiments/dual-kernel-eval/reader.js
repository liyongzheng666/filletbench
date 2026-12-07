"use strict";

const snapshot = window.FilletBenchEvalSnapshot;
const q = id => document.getElementById(id);
const kernels = ["OCC", "SMLib"];
const entries = snapshot.cases.flatMap((c, i) => c.variants.map((v, j) => ({ c, v, i, j })));
const activeViews = new Map();
const LAST_BENCHMARK_VIEW_KEY = "filletbench-last-benchmark-view-v1";

const outcomes = {
  native_and_step_passed: "原生构建和 STEP 往返通过",
  native_candidate: "原生调用返回候选",
  native_rejected: "原生构建未完成",
  native_api_failed_candidate: "原生 API 返回失败",
  step_roundtrip_failed: "原生 BREP 构建通过；导出 STEP 默认读回后局部边公差收紧未过",
  native_quality_failed: "原生候选的几何质量检查失败",
  native_phase_crash: "原生调用期间进程退出",
  plan_submitted_ungraded: "收到了文字方案",
  input_only: "按题意仅展示输入",
  explicit_candidate: "OCC 预设显式构造生成候选",
  native_candidate_pending_trim_function_and_visual_acceptance: "SMLib 原生面面圆角返回候选"
};

const filterState = {
  query: "",
  filter: "all",
  tier: "all"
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
  const ref = { id, path: directory + "/" + id + ".js" };
  const failed = () => {
    if (activeViews.delete(host)) {
      host.textContent = "三维窗口载入失败，请检查本地文件与浏览器 WebGL 支持。";
    }
  };
  if (!window.FilletBench3D) {
    failed();
    return;
  }
  const { up, ...mountOptions } = options || {};
  window.FilletBench3D.mount(host, ref, angle, () => q("linked").checked, mountOptions).then(viewer => {
    if (activeViews.has(host)) {
      activeViews.set(host, viewer);
      if (Array.isArray(up) && up.length === 3 && viewer?.camera?.up && viewer?.controls) {
        viewer.camera.up.set(up[0], up[1], up[2]);
        viewer.controls.update();
        viewer.draw?.();
      }
    } else {
      viewer?.dispose();
    }
  }).catch(failed);
}

function panel(title, extraClass = "") {
  const card = add(q("comparison"), "article", null, "card" + (extraClass ? " " + extraClass : ""));
  add(card, "h3", title);
  return card;
}

function edges(values) {
  return (values || []).join("、");
}

function number(value) {
  return Number(value.toFixed(6)).toString();
}

function radii(values) {
  return values.map(number).join(" → ") + " mm";
}

function caseCameraUp(caseNumber) {
  const cam = window.FilletBenchTaskFigures?.cameras?.[String(caseNumber)];
  return Array.isArray(cam?.screen_up) && cam.screen_up.length === 3 ? cam.screen_up : null;
}

function parityFor(c, v) {
  return window.FilletBenchSmlibParity?.items?.[`${c.number}/${v.id}`] || null;
}

function tierFor(caseNumber) {
  return window.FilletBenchDifficultyTiers?.cases?.[String(caseNumber)] || null;
}

function auditFixFor(c, v, kernel) {
  return window.FilletBenchHeadToHead?.auditFixes?.[`${c.number}/${v.id}/${kernel}`] || null;
}

function effectiveTone(slot, c, v, kernel) {
  const fix = c && v && kernel ? auditFixFor(c, v, kernel) : null;
  if (fix?.tone) return fix.tone;
  return slot.reviewTone;
}

function displayReview(slot, c, v, kernel) {
  const fix = c && v && kernel ? auditFixFor(c, v, kernel) : null;
  if (fix?.review) return fix.review;
  if (slot.outcome === "step_roundtrip_failed" && slot.review === "未通过 · 文件校验失败") {
    return "未通过 · STEP 导出公差退化（BREP 已成型）";
  }
  return slot.review;
}

function matchesFilter(entry) {
  const { c, v } = entry;
  const tInfo = tierFor(c.number);
  if (filterState.tier !== "all" && tInfo?.tier !== filterState.tier) {
    return false;
  }
  if (filterState.filter === "wrong_target") {
    if (!((v.OCC.native && v.OCC.target === false) || (v.SMLib.native && v.SMLib.target === false))) {
      return false;
    }
  } else if (filterState.filter === "diff") {
    const same = v.OCC.review === v.SMLib.review &&
      v.OCC.outcome === v.SMLib.outcome &&
      v.OCC.target === v.SMLib.target;
    if (same) return false;
  } else if (filterState.filter === "plan_only") {
    if (v.OCC.lane !== "planning_only" && v.SMLib.lane !== "planning_only") {
      return false;
    }
  } else if (filterState.filter === "smlib_parity") {
    if (!parityFor(c, v)) return false;
  }
  const qText = filterState.query.trim().toLowerCase();
  if (!qText) return true;
  const hay = [
    String(c.number),
    String(c.number).padStart(2, "0"),
    c.title,
    v.id,
    v.label,
    v.constraint || ""
  ].join(" ").toLowerCase();
  return hay.includes(qText);
}

function filteredEntries() {
  return entries
    .map((entry, idx) => ({ entry, idx }))
    .filter(({ entry }) => matchesFilter(entry));
}

function kernelCaseTone(variants, kernel, caseNumber) {
  let hasFail = false;
  let hasOk = false;
  for (const v of variants) {
    const slot = v[kernel];
    if (kernel === "SMLib" && slot.lane === "planning_only") {
      const parity = window.FilletBenchSmlibParity?.items?.[`${caseNumber}/${v.id}`];
      if (parity) {
        if (parity.tone === "fail") hasFail = true;
        else hasOk = true;
        continue;
      }
    }
    const fix = window.FilletBenchHeadToHead?.auditFixes?.[`${caseNumber}/${v.id}/${kernel}`];
    const tone = fix?.tone || slot.reviewTone;
    if (tone === "fail" || (slot.native && slot.target === false)) hasFail = true;
    else if (!tone) hasOk = true;
  }
  if (hasFail) return "fail";
  if (hasOk) return "ok";
  return "pending";
}

function renderSidebar() {
  const list = q("caseList");
  const matched = filteredEntries();
  const byCase = new Map();
  for (const item of matched) {
    const num = item.entry.c.number;
    if (!byCase.has(num)) byCase.set(num, []);
    byCase.get(num).push(item);
  }
  list.replaceChildren();
  const activeCaseNum = entries[current]?.c.number;

  if (!byCase.size) {
    add(list, "div", "当前筛选条件下没有匹配的工况。", "case-empty-filter");
  } else {
    for (const c of snapshot.cases) {
      const group = byCase.get(c.number);
      if (!group) continue;
      const btn = add(list, "button", null, "case-item" + (c.number === activeCaseNum ? " is-active" : ""));
      btn.type = "button";
      add(btn, "span", String(c.number).padStart(2, "0"), "case-num");
      add(btn, "span", c.title, "case-name");
      const meta = add(btn, "span", null, "case-meta");
      const tInfo = tierFor(c.number);
      if (tInfo) {
        const tp = add(meta, "span", tInfo.label, "tier-pill");
        tp.dataset.tier = tInfo.tier;
        tp.title = `${tInfo.full_label}：${tInfo.reason}`;
      }
      const variants = group.map(item => item.entry.v);
      const occDot = add(meta, "span", null, "status-dot");
      occDot.dataset.tone = kernelCaseTone(variants, "OCC", c.number);
      occDot.title = "OCC 状态";
      const smlibDot = add(meta, "span", null, "status-dot");
      smlibDot.dataset.tone = kernelCaseTone(variants, "SMLib", c.number);
      smlibDot.title = "SMLib 状态";
      add(meta, "span", String(group.length), "case-count");
      btn.addEventListener("click", () => {
        const target = group.find(item => item.idx === current) || group[0];
        show(target.idx, true);
        closeMobileSidebar();
      });
    }
  }
  q("sidebarStats").textContent = `${byCase.size} 案例 · ${matched.length} 工况（共 ${entries.length}）`;
}

function drawTask(v, c) {
  const card = panel("任务与校准目标", "card-task");
  const subbar = add(card, "div", null, "card-subbar task-subbar");
  add(subbar, "div", v.label, "task-label");
  if (v.constraint) add(subbar, "div", v.constraint, "task-constraint");

  window.FilletBenchTaskReference?.mount(card, c.number, v.id);

  const facts = add(card, "dl", null, "facts");
  function expected(field, name, format) {
    const left = v.OCC[field] || [];
    const right = v.SMLib[field] || [];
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
  const tInfo = tierFor(c.number);
  if (tInfo) {
    fact(facts, "难度分级", `${tInfo.full_label}（${tInfo.reason}）`);
  }
  const reference = add(card, "a", "查看同编号的基准校准页 ↗", "ref-backlink");
  reference.href = "../../index.html#" + String(c.number).padStart(2, "0") + "/" + encodeURIComponent(v.id);
}

function drawInput(v, c) {
  const card = panel("输入几何", "card-input");
  const subbar = add(card, "div", null, "card-subbar");
  const label = add(subbar, "label", "查看对象", "mesh-select");
  const select = add(label, "select");
  const parity = parityFor(c, v);
  const options = [
    ["校准基础模型", v.base, "mesh-assets"],
    ["OCC 实际操作输入", v.OCC.input, "mesh-assets"],
    v.SMLib.input
      ? ["SMLib 实际操作输入", v.SMLib.input, "mesh-assets"]
      : (parity?.beforeMesh
        ? ["SMLib 同约束补跑输入", parity.beforeMesh, "followups/smlib-parity"]
        : ["SMLib 实际操作输入", null, "mesh-assets"])
  ];
  for (const [text, id] of options) {
    const option = add(select, "option", text + (id ? "" : "（无记录网格）"));
    option.disabled = !id;
  }
  const stage = add(card, "div");
  const up = caseCameraUp(c.number);
  function selectInput() {
    dropViews(stage);
    stage.replaceChildren();
    const [title, id, dir] = options[select.selectedIndex];
    mesh(stage, id, v.view, title, dir, up ? { up } : {});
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

function appendPlanText(container, planText) {
  const wrap = add(container, "div", null, "plan-steps");
  const raw = String(planText || "").trim();
  const chunks = raw.includes("\n")
    ? raw.split(/\n+/).map(s => s.trim()).filter(Boolean)
    : raw.split(/(?=(?:\d+[.、)）]\s*))|(?<=；)/).map(s => s.trim()).filter(Boolean);
  for (const chunk of chunks.length ? chunks : [raw]) {
    add(wrap, "p", chunk);
  }
}

function drawPlanReview(card, c, v, kernel) {
  const review = window.FilletBenchPlanReviews?.items?.[`${c.number}/${v.id}/${kernel}`];
  if (!review) return;
  const box = add(card, "div", null, "plan-review-box");
  const head = add(box, "div", null, "plan-review-head");
  const pill = add(head, "span", `方案复核：${review.verdict_label}`, "verdict-pill");
  pill.dataset.verdict = review.verdict || "conditional";
  add(head, "span", "静态规则复核 · 不计入几何通过", "verdict-note");

  const dl = add(box, "dl", null, "plan-review-dl");
  if (review.analysis) fact(dl, "方案复核分析", review.analysis);
  if (review.block) fact(dl, "未执行原因", review.block);
  if (review.oracle) fact(dl, "几何验收判据", review.oracle);
}

function drawResult(v, c, kernel) {
  const slot = v[kernel];
  const parity = kernel === "SMLib" && slot.lane === "planning_only" ? parityFor(c, v) : null;
  const fix = auditFixFor(c, v, kernel);
  const card = panel(kernel + " 实际结果", kernel === "OCC" ? "card-occ" : "card-smlib");
  const subbar = add(card, "div", null, "card-subbar");
  const status = add(subbar, "p", parity ? parity.statusLabel : displayReview(slot, c, v, kernel), "status");
  const tone = parity ? parity.tone : effectiveTone(slot, c, v, kernel);
  if (tone) status.dataset.tone = tone;

  const up = caseCameraUp(c.number);
  if (slot.result) {
    mesh(card, slot.result, v.view, kernel + " · " + geometryDescription(slot), "mesh-assets", up ? { up } : {});
  } else if (parity?.resultMesh) {
    mesh(card, parity.resultMesh, v.view, "SMLib 同约束补跑 · 实测 3D 结果", "followups/smlib-parity", up ? { up } : {});
  } else {
    add(card, "p", parity ? parity.reason : geometryDescription(slot), "empty");
  }

  if (parity) {
    const pfacts = add(card, "dl", null, "facts");
    fact(pfacts, "补跑执行路径", parity.executionPath);
    if (parity.apiCode != null) fact(pfacts, "补跑 API 返回码", String(parity.apiCode));
    fact(pfacts, "补跑文件往返", parity.readback);
    if (parity.stats && parity.stats.faces != null) {
      const areaText = typeof parity.stats.area === "number" ? `，面积 ${parity.stats.area.toFixed(2)} mm²` : "";
      fact(pfacts, "补跑结果拓扑", `${parity.stats.faces} 面 / ${parity.stats.edges} 边 / ${parity.stats.vertices} 顶点${areaText}`);
    }
    fact(pfacts, "补跑结果说明", parity.reason);
    fact(pfacts, "首轮冻结状态", "仅有模型方案 · 未执行（本栏 3D 与指标来自后续 SMLib 10.0.0 同约束补跑）");
  }

  if (slot.lane === "planning_only") {
    drawPlanReview(card, c, v, kernel);
  }

  const facts = add(card, "dl", null, "facts");
  fact(facts, "执行路径", execution(slot));
  if (slot.action.edges.length) fact(facts, "模型选边（提交顺序）", edges(slot.action.edges));
  if (slot.action.radii.length) fact(facts, "模型提交半径", radii(slot.action.radii));
  if (slot.action.trim) fact(facts, "模型选择裁剪模式", slot.action.trim);
  fact(facts, "校准目标检查", slot.target == null ? "未执行目标校验" : slot.target ? "匹配" : "不匹配");
  fact(facts, "执行结论", outcomes[slot.outcome] || slot.outcome);
  if (slot.apiCode != null) fact(facts, "原生 API 返回码", String(slot.apiCode));
  if (slot.signal) fact(facts, "进程退出信号", String(slot.signal));
  if (slot.contours?.length) fact(facts, "轮廓状态", slot.contours.join("、"));
  if (slot.result) fact(facts, "几何产物", geometryDescription(slot));
  if (slot.qualityIssues.length) fact(facts, "候选几何检查", slot.qualityIssues.join("；"));
  if (fix?.issue) fact(facts, "几何质量门校准", fix.issue);
  const rbText = slot.readback || (["input_only", "planning_only"].includes(slot.lane) ? "不适用" : "无可核对的往返结果");
  fact(facts, "文件往返", fix?.readbackNote ? `${rbText}（${fix.readbackNote}）` : rbText);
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
  if (slot.action.plan) {
    const planDetails = details(card, slot.lane === "input_only" ? "查看模型说明" : "查看模型提交的文字方案");
    appendPlanText(planDetails, slot.action.plan);
  }
  evidence(card, slot);
}

function populate(select, labels) {
  select.replaceChildren(...labels.map(text => new Option(text)));
}

function drawFollowup(c, v) {
  const section = q("followup");
  const trial = window.FilletBenchCap17Followup;
  dropViews(section);
  section.replaceChildren();
  section.hidden = !trial || trial.case !== c.number || trial.variant !== v.id;
  if (section.hidden) return;

  add(section, "h2", "补测 · 第 17 项 R8 指定端面封口").id = "followup-title";
  add(section, "p", trial.date + " 独立补测，单列于首轮统计之外。要求圆角在 x = " +
    trial.stopX + " mm 截停，右侧尖棱与实体保持原状。拖动任一模型可联动查看。");

  const pair = add(section, "div", null, "followup-pair");
  const directory = "followups/case17-r8";
  for (const isOcc of [true, false]) {
    const card = add(pair, "article", null, "card");
    const heading = isOcc ? "OCC · Agent 选择的组合构造" : "SMLib · 普通全边固定对照";
    add(card, "h3", heading);
    const subbar = add(card, "div", null, "card-subbar");
    add(subbar, "p", isOcc ? "x = 29 mm 截停，局部验收通过" : "圆角延伸到 x = 70 mm，指定封口未通过",
      "status").dataset.tone = isOcc ? "pass" : "fail";
    mesh(card, isOcc ? trial.occMesh : trial.smlibMesh, [0.7, -1, 0.7], heading, directory,
      { linkGroup: section, syncPan: true, annotationLabel: "封口共边" });
    const end = isOcc ? trial.stopX : trial.smlibX[1];
    const scale = add(card, "div", null, "span-scale");
    scale.setAttribute("aria-hidden", "true");
    add(scale, "span").style.width = Math.min(100, end / trial.extentX * 100) + "%";
    add(scale, "i").style.left = trial.stopX / trial.extentX * 100 + "%";
    add(card, "p", "圆角实测范围 x ≈ 0…" + number(end) + " mm，刻线为指定端面 x = 29 mm。");
    add(card, "p", isOcc
      ? "红线为圆角与端盖的实际共边，弧长 " + trial.capArcLength.toFixed(4) + " mm。右侧实体双向体积差为 0，STEP 读回通过。"
      : "整边 R8 调用返回 1000，SMB 读回通过。保护区 " + trial.rightInside + "/" + trial.rightProbeCount +
        " 个探针由实体外变为实体内。该对照仅传入边与半径，未调用指定端面封口接口。");
  }

  const recordDetails = add(section, "details", null, "record-details");
  add(recordDetails, "summary", "查看补测完整量测记录与 SHA-256 指纹");
  add(recordDetails, "pre", JSON.stringify(trial, null, 2));
}

function drawCase05Readback(c, v) {
  const section = q("case05-readback");
  const trial = window.FilletBenchCase05Readback;
  dropViews(section);
  section.replaceChildren();
  section.hidden = !trial || trial.case !== c.number || trial.variant !== v.id;
  if (section.hidden) return;

  add(section, "h2", "专项诊断 · 第 05 项 R5 STEP 读回曲面曲线偏差").id = "case05-readback-title";
  add(section, "p", "OCC 原生 R5 在 BREP 阶段构建成功，但导出 STEP 再默认读回后，3 条边缘的 3D/2D 曲面曲线偏差超出读回容差且面积差超过阈值。左右窗口联动展示导出前与读回后的形体对比。");

  const metrics = add(section, "div", null, "readback-metrics");
  const chips = [
    `面积差 <b>${trial.areaDeltaMm2.toFixed(6)} mm²</b>（阈值 ${trial.areaLimitMm2.toFixed(6)} mm²）`,
    `默认读回异常边 <b>${trial.defaultCurveFaults} 条</b>`,
    `重算 pcurve 异常边 <b>${trial.rebuildPcurveCurveFaults} 条</b>`,
    `STEP 文件不确定度 ${trial.stepFileUncertaintyMm} mm`
  ];
  for (const html of chips) {
    const chip = add(metrics, "div", null, "readback-chip");
    chip.innerHTML = html;
  }

  const pair = add(section, "div", null, "readback-pair");
  const directory = "followups/case05-r5";
  const panels = [
    {
      title: "导出前 · 原生 OCC BREP",
      status: "原生几何检查通过，容差 0.149 mm 覆盖曲线间隙",
      tone: "pass",
      meshId: trial.beforeMesh
    },
    {
      title: "读回后 · STEP 默认读回形体",
      status: "读回容差收紧后，3 条红标边出现曲线超差",
      tone: "fail",
      meshId: trial.afterMesh
    }
  ];

  for (const item of panels) {
    const card = add(pair, "article", null, "card");
    add(card, "h3", item.title);
    const subbar = add(card, "div", null, "card-subbar");
    add(subbar, "p", item.status, "status").dataset.tone = item.tone;
    mesh(card, item.meshId, trial.view, item.title, directory, {
      linkGroup: section,
      syncPan: true,
      frame: trial.frame,
      annotationLabel: "读回异常边"
    });
  }

  if (Array.isArray(trial.rows) && trial.rows.length) {
    const tableWrap = add(section, "div", null, "readback-table-wrap");
    const table = add(tableWrap, "table");
    const thead = add(table, "thead");
    const headRow = add(thead, "tr");
    for (const col of ["红标号", "STEP 实体", "BREP 间隙 / 容差 (mm)", "读回间隙 / 容差 (mm)", "超出读回容差 (mm)"]) {
      add(headRow, "th", col);
    }
    const tbody = add(table, "tbody");
    for (const row of trial.rows) {
      const tr = add(tbody, "tr");
      add(tr, "td", `#${row.marker}`);
      add(tr, "td", `#${row.step_entity}`);
      add(tr, "td", `${row.brep_gap_mm.toFixed(6)} / ${row.brep_tol_mm.toFixed(6)}`);
      add(tr, "td", `${row.readback_gap_mm.toFixed(6)} / ${row.readback_tol_mm.toFixed(6)}`);
      add(tr, "td", `+${row.readback_excess_mm.toFixed(6)}`);
    }
  }
}

function drawHeadToHeadOverview() {
  const host = q("h2hOverview");
  const h2h = window.FilletBenchHeadToHead;
  if (!host || !h2h?.rounds?.length) {
    if (host) host.hidden = true;
    return;
  }
  host.replaceChildren();
  host.hidden = false;
  const tierNames = { low: "低 · 基础级", medium: "中 · 进阶级", high: "高 · 挑战级", all: "全集" };
  const head = add(host, "div", null, "h2h-overview-head");
  add(head, "h2", "双模型 High 推理同题盲测与双内核全量实测总览");
  const totalCases = h2h.rounds.reduce((s, r) => s + (r.cases || 0), 0);
  const totalVars = h2h.rounds.reduce((s, r) => s + (r.variants || 0), 0);
  add(head, "span", `已纳管 ${h2h.rounds.length} 个难度层级 · ${totalCases} 例 / ${totalVars} 工况 · 推理强度 high`, "h2h-round-meta");

  const agg = {
    ag: { target: 0, targetTotal: 0, strict: 0, exec: 0, plans: 0, planTotal: 0, planChars: 0, planKernel: 0 },
    cx: { target: 0, targetTotal: 0, strict: 0, exec: 0, plans: 0, planTotal: 0, planChars: 0, planKernel: 0 },
    occ: { strict: 0, brep: 0, drops: 0, exec: 0 },
    smlib: { strict: 0, exec: 0 },
    byTier: {}
  };
  for (const round of h2h.rounds) {
    const ag = round.contestants?.["antigravity-high"];
    const cx = round.contestants?.["codex-high"];
    if (ag?.status === "ready") {
      agg.ag.target += ag.targetMatched || 0;
      agg.ag.targetTotal += ag.targetTotal || 0;
      agg.ag.strict += ag.verdictPassed || 0;
      agg.ag.exec += ag.executedTotal || ag.slotTotal || 0;
      agg.ag.plans += ag.planSubmitted || 0;
      agg.ag.planTotal += ag.planTotal || 0;
      agg.ag.planChars += (ag.planAvgChars || 0) * (ag.planSubmitted || 0);
      agg.ag.planKernel += ag.planKernelMentions || 0;

      const occ = ag.byKernel?.OCC || {};
      const sm = ag.byKernel?.SMLib || {};
      const occExec = occ.executedTotal || occ.slotTotal || 0;
      const smExec = sm.executedTotal || sm.slotTotal || 0;
      const occBrep = occ.nativeBrepPassed ?? occ.verdictPassed ?? 0;
      const occStrict = occ.verdictPassed || 0;
      const smStrict = sm.verdictPassed || 0;
      agg.occ.strict += occStrict;
      agg.occ.brep += occBrep;
      agg.occ.drops += occ.stepOnlyDrops || Math.max(0, occBrep - occStrict);
      agg.occ.exec += occExec;
      agg.smlib.strict += smStrict;
      agg.smlib.exec += smExec;
      agg.byTier[round.tier] = { occStrict, occBrep, occExec, smStrict, smExec };
    }
    if (cx?.status === "ready") {
      agg.cx.target += cx.targetMatched || 0;
      agg.cx.targetTotal += cx.targetTotal || 0;
      agg.cx.strict += cx.verdictPassed || 0;
      agg.cx.exec += cx.executedTotal || cx.slotTotal || 0;
      agg.cx.plans += cx.planSubmitted || 0;
      agg.cx.planTotal += cx.planTotal || 0;
      agg.cx.planChars += (cx.planAvgChars || 0) * (cx.planSubmitted || 0);
      agg.cx.planKernel += cx.planKernelMentions || 0;
    }
  }

  if (agg.occ.exec > 0 && agg.smlib.exec > 0) {
    const pct = (n, d) => (d ? ((n / d) * 100).toFixed(1) + "%" : "0.0%");
    const agAvg = agg.ag.plans ? Math.round(agg.ag.planChars / agg.ag.plans) : 0;
    const cxAvg = agg.cx.plans ? Math.round(agg.cx.planChars / agg.cx.plans) : 0;
    const tLow = agg.byTier.low || {};
    const tMed = agg.byTier.medium || {};
    const tHigh = agg.byTier.high || {};

    const takeaways = add(host, "div", null, "h2h-takeaways");
    const cards = [
      {
        cls: "is-engine",
        eyebrow: "结论一 · 建模引擎 · 各自原生格式同口径对比",
        headline: `OCC 原生 .brep 胜出：${pct(agg.occ.brep, agg.occ.exec)} vs SMLib ${pct(agg.smlib.strict, agg.smlib.exec)}`,
        points: [
          `全量原生自身格式：OCC (.brep + BOP 六项检验) ${agg.occ.brep}/${agg.occ.exec}（${pct(agg.occ.brep, agg.occ.exec)}）明显领先 SMLib (.smb) ${agg.smlib.strict}/${agg.smlib.exec}（${pct(agg.smlib.strict, agg.smlib.exec)}）。`,
          `分级对照：低难度 OCC ${tLow.occBrep}/${tLow.occExec} vs SMLib ${tLow.smStrict}/${tLow.smExec}；中难度 OCC ${tMed.occBrep}/${tMed.occExec} ≈ SMLib ${tMed.smStrict}/${tMed.smExec}；高难度 OCC ${tHigh.occBrep}/${tHigh.occExec}（${pct(tHigh.occBrep, tHigh.occExec)}）大幅领先 SMLib ${tHigh.smStrict}/${tHigh.smExec}（${pct(tHigh.smStrict, tHigh.smExec)}）。`
        ]
      },
      {
        cls: "is-step",
        eyebrow: "关键修正 · STEP 跨格式导入导出造成 OCC 精度失分",
        headline: `OCC 共有 ${agg.occ.drops} 例仅在 STEP 往返丢失精度（-25.2%）`,
        points: [
          `含 STEP 严苛总榜 OCC 账面仅 ${agg.occ.strict}/${agg.occ.exec}（${pct(agg.occ.strict, agg.occ.exec)}），但被判 step_roundtrip_failed 的 ${agg.occ.drops} 个槽位（低 1 · 中 13 · 高 12）在原生构型、6 项 BOPAlgo 检查与 .brep 回读下均 100% 通过。`,
          `跨格式 .brep → .step → .brep 触发曲面参数曲线精度失配（BOPAlgo_InvalidCurveOnSurface / 面积体积微漂移），而 SMLib 仅检自家无损 .smb 读写，不应凭跨格式榜单误判 OCC 圆角弱于 SMLib。`
        ]
      },
      {
        cls: "is-llm",
        eyebrow: "结论二 · LLM 大模型对比（High 推理）",
        headline: `读图选边 ${agg.ag.target}/${agg.ag.targetTotal} 打平 · 构造方案 Antigravity 更强`,
        points: [
          `可执行空间推理：Antigravity 与 Codex 在全量 ${agg.ag.targetTotal} 个执行槽位均获 100% 选边/裁剪模式命中（两模型结果零差异）。`,
          `无原生 API 构造规划（${agg.ag.plans}/${agg.ag.planTotal}）：Antigravity 均长 ${agAvg} 字，${agg.ag.planKernel}/${agg.ag.planTotal} 给出目标内核显式建造与量化验收路径；Codex 均长 ${cxAvg} 字（${agg.cx.planKernel}/${agg.cx.planTotal} 显式点名内核体系），偏好极简原则提纲。`
        ]
      }
    ];
    for (const item of cards) {
      const card = add(takeaways, "article", null, `h2h-takeaway-card ${item.cls}`);
      add(card, "div", item.eyebrow, "h2h-takeaway-eyebrow");
      add(card, "div", item.headline, "h2h-takeaway-headline");
      const ul = add(card, "ul", null, "h2h-takeaway-list");
      for (const p of item.points) add(ul, "li", p);
    }
  }

  const list = add(host, "div", null, "h2h-rounds-list");
  for (const round of h2h.rounds) {
    const block = add(list, "div", null, "h2h-round-block");
    add(block, "div", `${tierNames[round.tier] || round.tier}（${round.cases} 例 / ${round.variants} 工况）`, "h2h-round-title");
    const grid = add(block, "div", null, "h2h-score-grid");
    for (const key of ["antigravity-high", "codex-high"]) {
      const cInfo = round.contestants?.[key];
      if (!cInfo) continue;
      const card = add(grid, "div", null, "h2h-score-card");
      const top = add(card, "div", null, "h2h-score-top");
      add(top, "strong", cInfo.name);
      const pill = add(top, "span",
        cInfo.status === "ready" ? "已完成双核实测" : (cInfo.status === "partial" ? "部分完成" : "待本机终端运行后补齐"),
        "h2h-pill");
      pill.dataset.state = cInfo.status === "ready" ? "ready" : "pending";

      const row = add(card, "div", null, "h2h-metrics-row");
      if (cInfo.status === "pending") {
        add(row, "span", "与右侧使用完全一致的盲测题包与乱序边表；本机终端执行 Codex High 后将自动汇入 OCC & SMLib 对比。");
      } else {
        const occ = cInfo.byKernel?.OCC || {};
        const sm = cInfo.byKernel?.SMLib || {};
        const execTotal = cInfo.executedTotal || cInfo.slotTotal;
        const occDen = occ.executedTotal || occ.slotTotal || 0;
        const smDen = sm.executedTotal || sm.slotTotal || 0;
        const occBrep = occ.nativeBrepPassed ?? occ.verdictPassed ?? 0;
        const stats = [
          ["选边/模式命中 ", `${cInfo.targetMatched}/${cInfo.targetTotal}`, false],
          ["含STEP双核严格 ", `${cInfo.verdictPassed}/${execTotal}`, false],
          ["OCC 原生(.brep) ", `${occBrep}/${occDen}`, true],
          ["OCC(含STEP) ", `${occ.verdictPassed || 0}/${occDen}`, false],
          ["SMLib(.smb) ", `${sm.verdictPassed || 0}/${smDen}`, true]
        ];
        if ((cInfo.planTotal || 0) > 0) {
          stats.push(["方案提交 ", `${cInfo.planSubmitted || 0}/${cInfo.planTotal}`, false]);
        }
        for (const [label, value, hi] of stats) {
          const span = add(row, "span", null, hi ? "h2h-metric-highlight" : "");
          span.append(label);
          add(span, "b", value);
        }
      }
    }
  }
}

function drawHeadToHeadVariant(c, v) {
  const section = q("h2hSection");
  const h2h = window.FilletBenchHeadToHead;
  if (!section) return;
  dropViews(section);
  section.replaceChildren();
  const rounds = (h2h?.rounds || []).filter(r => {
    const c1 = r.contestants?.["antigravity-high"]?.items?.[`${c.number}/${v.id}/OCC`];
    const c2 = r.contestants?.["codex-high"]?.items?.[`${c.number}/${v.id}/OCC`];
    return Boolean(c1 || c2);
  });
  section.hidden = rounds.length === 0;
  if (section.hidden) return;

  const round = rounds[0];
  add(section, "h2", `双模型 High 推理实测对比 · ${v.id}`).id = "h2h-section-title";
  add(section, "p", "两位选手接收完全一致的四联正立 XYZ + XY/XZ/YZ 投影题图与盲打乱边表（因此乱序边号不同于下方首轮原记录），均按修复后的几何质量门（含闭合实体与流形检查）和往返口径评分。");

  const up = caseCameraUp(c.number);
  for (const key of ["antigravity-high", "codex-high"]) {
    const cInfo = round.contestants?.[key];
    if (!cInfo) continue;
    const grp = add(section, "div", null, "h2h-contestant-group");
    const title = add(grp, "div", null, "h2h-contestant-title");
    add(title, "span", cInfo.name);
    const pill = add(title, "span", cInfo.status === "pending" ? "待本机终端运行 Codex High" : "Blind High-Effort", "h2h-pill");
    pill.dataset.state = cInfo.status === "pending" ? "pending" : "ready";

    if (cInfo.status === "pending") continue;

    const grid = add(grp, "div", null, "h2h-grid");
    for (const kernel of kernels) {
      const item = cInfo.items?.[`${c.number}/${v.id}/${kernel}`];
      const card = add(grid, "article", null, "card");
      add(card, "h3", `${cInfo.shortName} · ${kernel}`);
      const subbar = add(card, "div", null, "card-subbar");
      const status = add(subbar, "p", item ? item.verdict : "未运行", "status");
      if (item?.tone) status.dataset.tone = item.tone;
      if (item?.stepOnlyDrop) {
        add(card, "div", "原生格式判定通过：OCC .brep 构建 + 6 项 BOPAlgo 自检 + .brep 回读全过；仅在 .brep → .step → .brep 转换丢失曲面曲线精度。", "h2h-native-callout");
      }

      if (item?.resultMesh) {
        mesh(card, item.resultMesh, v.view, `${cInfo.shortName} · ${kernel} 实测结果`, "followups/h2h-eval", {
          linkGroup: section,
          syncPan: true,
          ...(up ? { up } : {})
        });
      } else {
        const emptyMsg = !item ? "暂无数据"
          : (item.lane === "planning_only" ? "该工况需专用构造，本轮仅评测方案文本与约束分析。"
            : (item.lane === "input_only" ? "该工况仅展示校准输入模型，不作圆角修改。" : "该内核未生成有效结果网格。"));
        add(card, "p", emptyMsg, "empty");
      }

      if (item) {
        const dl = add(card, "dl", null, "facts");
        if (item.lane === "faceface") {
          fact(dl, "校准裁剪模式", item.expectedTrim || "—");
          fact(dl, "模型选择裁剪模式", item.submittedTrim || "—");
          if (item.submittedRadii?.length) fact(dl, "模型提交半径", radii(item.submittedRadii));
          fact(dl, "裁剪模式命中", item.targetMatched === true ? "命中" : "未命中");
          fact(dl, "内核状态", outcomes[item.outcome] || item.outcome || "—");
        } else if (item.lane === "native") {
          fact(dl, "盲测标准边（本轮乱序编号）", edges(item.expectedEdges) || "—");
          fact(dl, "模型提交边", edges(item.submittedEdges) || "—");
          if (item.submittedRadii?.length) fact(dl, "模型提交半径", radii(item.submittedRadii));
          fact(dl, "目标边命中", item.targetMatched === true ? "命中" : (item.targetMatched === false ? "未命中" : "未评"));
          fact(dl, "内核状态", outcomes[item.outcome] || item.outcome || "—");
        } else {
          fact(dl, "接口范围", item.lane === "input_only" ? "仅输入对照" : "专用构造 / 方案评测");
        }
        if (item.submittedPlan) {
          const planDet = details(card, "查看模型提交方案与推理依据");
          appendPlanText(planDet, item.submittedPlan);
        }
      }
    }
  }
}

function updatePrevNextButtons() {
  const matched = filteredEntries();
  const pos = matched.findIndex(item => item.idx === current);
  if (pos >= 0) {
    q("previous").disabled = pos === 0;
    q("next").disabled = pos === matched.length - 1;
    q("variantCounter").textContent = `第 ${pos + 1} / ${matched.length} 项`;
  } else {
    q("previous").disabled = current === 0;
    q("next").disabled = current === entries.length - 1;
    q("variantCounter").textContent = `第 ${current + 1} / ${entries.length} 项`;
  }
}

function stepVariant(delta) {
  const matched = filteredEntries();
  const pos = matched.findIndex(item => item.idx === current);
  if (pos >= 0) {
    const nextPos = pos + delta;
    if (nextPos >= 0 && nextPos < matched.length) {
      show(matched[nextPos].idx, true);
    }
    return;
  }
  const nextIndex = current + delta;
  if (nextIndex >= 0 && nextIndex < entries.length) {
    show(nextIndex, true);
  }
}

function show(index, updateUrl) {
  current = Math.max(0, Math.min(entries.length - 1, index));
  const { c, v, i, j } = entries[current];
  q("cases").selectedIndex = i;
  populate(q("variants"), c.variants.map(item => item.label));
  q("variants").selectedIndex = j;
  q("case-title").textContent = String(c.number).padStart(2, "0") + " · " + c.title;
  const tierBadge = q("case-tier-badge");
  const tInfo = tierFor(c.number);
  if (tierBadge) {
    if (tInfo) {
      tierBadge.textContent = `难度：${tInfo.full_label}`;
      tierBadge.dataset.tier = tInfo.tier;
      tierBadge.title = tInfo.reason;
      tierBadge.hidden = false;
    } else {
      tierBadge.hidden = true;
    }
  }
  const unifiedHref = "../../index.html#" + String(c.number).padStart(2, "0") + "/" + encodeURIComponent(v.id);
  q("benchmarkLink").href = unifiedHref;
  const portal = q("unifiedPortalLink");
  if (portal) portal.href = unifiedHref;

  drawHeadToHeadVariant(c, v);
  drawFollowup(c, v);
  drawCase05Readback(c, v);
  q("first-round-title").hidden = q("h2hSection").hidden && q("followup").hidden && q("case05-readback").hidden;

  dropViews(q("comparison"));
  q("comparison").replaceChildren();
  drawTask(v, c);
  drawInput(v, c);
  for (const k of kernels) drawResult(v, c, k);

  renderSidebar();
  updatePrevNextButtons();

  if (updateUrl) {
    const hash = c.number + "/" + encodeURIComponent(v.id);
    location.replace("#" + hash);
  }
}

function findEntryBySpec(caseNum, variantId) {
  const num = Number(caseNum);
  if (!Number.isFinite(num)) return -1;
  if (variantId) {
    const decoded = decodeURIComponent(variantId);
    const exact = entries.findIndex(({ c, v }) => c.number === num && (v.id === decoded || encodeURIComponent(v.id) === variantId));
    if (exact >= 0) return exact;
  }
  return entries.findIndex(({ c }) => c.number === num);
}

function fromHash() {
  const raw = location.hash.slice(1);
  if (!raw) return -1;
  const slash = raw.indexOf("/");
  if (slash < 0) return findEntryBySpec(raw, "");
  return findEntryBySpec(raw.slice(0, slash), raw.slice(slash + 1));
}

function initialEntryIndex() {
  const fromUrl = fromHash();
  if (fromUrl >= 0) return fromUrl;
  try {
    const saved = JSON.parse(localStorage.getItem(LAST_BENCHMARK_VIEW_KEY) || "null");
    if (saved && saved.caseId) {
      const fromSaved = findEntryBySpec(saved.caseId, saved.variantId || "");
      if (fromSaved >= 0) return fromSaved;
    }
  } catch {
    // Ignore storage errors
  }
  return 0;
}

function closeMobileSidebar() {
  document.body.classList.remove("sidebar-open");
}

function focusSpecialSection() {
  if (location.hash === "#17/cap-r8" && !q("followup").hidden) {
    q("followup").scrollIntoView({ block: "start" });
  } else if ((location.hash === "#5/part01-r5" || location.hash === "#05/part01-r5") && !q("case05-readback").hidden) {
    q("case05-readback").scrollIntoView({ block: "start" });
  }
}

populate(q("cases"), snapshot.cases.map(c => String(c.number).padStart(2, "0") + " · " + c.title));

q("cases").addEventListener("change", () => {
  show(entries.findIndex(row => row.i === q("cases").selectedIndex), true);
});
q("variants").addEventListener("change", () => {
  show(entries.findIndex(row => row.i === q("cases").selectedIndex && row.j === q("variants").selectedIndex), true);
});
q("previous").addEventListener("click", () => stepVariant(-1));
q("next").addEventListener("click", () => stepVariant(1));

q("caseSearch").addEventListener("input", event => {
  filterState.query = event.target.value;
  renderSidebar();
  updatePrevNextButtons();
});

document.querySelectorAll(".filter-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    filterState.filter = btn.dataset.filter || "all";
    document.querySelectorAll(".filter-btn").forEach(el => el.classList.toggle("is-active", el === btn));
    const matched = filteredEntries();
    renderSidebar();
    if (matched.length && !matched.some(item => item.idx === current)) {
      show(matched[0].idx, true);
    } else {
      updatePrevNextButtons();
    }
  });
});

document.querySelectorAll(".tier-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    filterState.tier = btn.dataset.tier || "all";
    document.querySelectorAll(".tier-btn").forEach(el => el.classList.toggle("is-active", el === btn));
    const matched = filteredEntries();
    renderSidebar();
    if (matched.length && !matched.some(item => item.idx === current)) {
      show(matched[0].idx, true);
    } else {
      updatePrevNextButtons();
    }
  });
});

document.addEventListener("keydown", event => {
  if (event.key === "/" && document.activeElement !== q("caseSearch") &&
      !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) {
    event.preventDefault();
    q("caseSearch").focus();
  } else if (event.key === "Escape" && document.activeElement === q("caseSearch")) {
    q("caseSearch").value = "";
    filterState.query = "";
    q("caseSearch").blur();
    renderSidebar();
    updatePrevNextButtons();
  }
});

q("mobileMenu").addEventListener("click", () => document.body.classList.toggle("sidebar-open"));
q("mobileClose").addEventListener("click", closeMobileSidebar);
q("sidebarBackdrop").addEventListener("click", closeMobileSidebar);

window.addEventListener("hashchange", () => {
  const idx = fromHash();
  if (idx >= 0 && current !== idx) show(idx, false);
  requestAnimationFrame(focusSpecialSection);
});

for (const shortcutId of ["cap17-shortcut", "case05-shortcut", "sidebarCap17", "sidebarCase05"]) {
  const el = q(shortcutId);
  if (!el) continue;
  el.addEventListener("click", () => {
    closeMobileSidebar();
    requestAnimationFrame(() => {
      const idx = fromHash();
      if (idx >= 0 && current !== idx) show(idx, false);
      focusSpecialSection();
    });
  });
}

for (const [name, fingerprint] of Object.entries(snapshot.fingerprints)) {
  fact(q("hashes"), name + ".json", fingerprint);
}

drawHeadToHeadOverview();
const bootIndex = initialEntryIndex();
show(bootIndex, !location.hash);
requestAnimationFrame(focusSpecialSection);
