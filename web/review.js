import {
  badge, button, bytes, code, creditTable, details, el, empty, field,
  findings, group, heading, metric, option, section, table,
} from "./ui.js";

function pickKey(pick) {
  return pick.build + ":" + pick.entry;
}

function pickMap(selection) {
  return new Map(selection.map(item => [pickKey(item), item]));
}

function selectedRows(library, selection) {
  const selected = pickMap(selection);
  const rows = [];
  for (const build of library.builds) {
    for (const entry of build.entries) {
      const pick = {build: build.key, entry: entry.key};
      rows.push({
        pick,
        key: pickKey(pick),
        title: entry.title,
        build: build.title,
        release: build.release,
        checked: selected.has(pickKey(pick)),
      });
    }
  }
  return rows;
}

function editor(library, basket, actions) {
  const panel = section("选择构建入口");
  const selected = pickMap(basket.selection);
  const original = new Set(selected.keys());
  const save = button("保存选择并预检", () => actions.save([...selected.values()]), "primary");
  save.id = "save";
  const hint = el("span", null, "muted");
  const refresh = () => {
    const same = original.size === selected.size &&
      [...original].every(key => selected.has(key));
    save.disabled = same;
    hint.textContent = same ? "与已保存选择一致" : "已选 " + selected.size + " 个入口，等待预检";
    actions.dirty(!same);
  };
  const rows = selectedRows(library, basket.selection).map(record => {
    const box = el("input");
    box.type = "checkbox";
    box.checked = record.checked;
    box.dataset.pick = record.key;
    box.setAttribute("aria-label", record.build + " " + record.title);
    box.onchange = () => {
      if (box.checked) selected.set(record.key, record.pick);
      else selected.delete(record.key);
      refresh();
    };
    return [box, record.title, record.build, code(record.release)];
  });
  panel.append(table(["收录", "入口", "构建", "发布"], rows, "没有可选入口。"));
  panel.append(group("row", save, hint));
  refresh();
  return panel;
}

function memberTable(plan) {
  return table(
    ["包内路径", "提供方", "大小", "消费入口"],
    plan.members.map(member => [
      code(member.path),
      member.build + " / " + member.chunk,
      bytes(member.bytes),
      member.roots.map(pickKey).join("、"),
    ]),
    "该候选没有可达输出。",
  );
}

function memberEvidence(plan) {
  return plan.members.map(member => details(
    member.path + " · 来源凭据",
    code(member.sha256),
    creditTable(member.credits),
  ));
}

function memberPanel(plan) {
  const panel = section("预计收录");
  panel.append(memberTable(plan));
  panel.append(...memberEvidence(plan));
  return panel;
}

function verdict(plan, basket, actions) {
  const panel = section("发布预检");
  const label = plan.ready ? "可以合入" : "暂缓合入";
  const state = badge(label, plan.ready ? "good" : "warn");
  state.id = "verdict";
  panel.append(group(
    "row",
    state,
    el("span", "工作篮修订 " + basket.revision, "muted"),
  ));
  panel.append(group(
    "metrics",
    metric("去重后文件", plan.members.length),
    metric("实际占用", bytes(plan.bytes)),
    metric("合同容量", bytes(plan.capacity)),
  ));
  if (plan.findings.length) panel.append(findings(plan.findings));
  const seal = button("合入发布包", actions.seal, "primary");
  seal.id = "seal";
  seal.disabled = !plan.ready;
  panel.append(group("row", seal, button("重新读取证据", actions.refresh)));
  if (Object.keys(plan.builds).length) {
    const evidence = table(
      ["构建", "证据指纹"],
      Object.entries(plan.builds).map(([build, stamp]) => [code(build), code(stamp)]),
      "",
    );
    panel.append(details("本次预检绑定的构建", evidence));
  }
  return panel;
}

const DECISION_COPY = {
  "one-ready": {
    badge: "仅一份可独立通过",
    cls: "good",
    text: "只有一份候选证据齐全且能独立封包；封包须完全来自这一份，另一份不会进入包体。",
  },
  "choice-required": {
    badge: "须由发布人择定",
    cls: "warn",
    text: "两份候选都能独立通过，但内容或来源不一致。请在两张候选卡片中明确择定一份；封包只包含所选候选。",
  },
  "equivalent": {
    badge: "两份内容与来源一致",
    cls: "good",
    text: "两份候选均独立通过，且包体内容与来源一致；默认核准主候选，也可在卡片中改选备选。",
  },
  "none-ready": {
    badge: "两份均不能封包",
    cls: "warn",
    text: "两份候选各有阻断项（例如各自缺少不同的入口依赖）。系统不会把两份候选的片段拼成可发布的一份。",
  },
};

function roleLabel(role) {
  return role === "backup" ? "备选候选" : "主候选";
}

function mapCandidateRows(library, release) {
  const rows = [];
  for (const build of library.builds) {
    if (build.release !== release) continue;
    const maps = build.entries.filter(entry => entry.key === "map");
    for (const entry of maps.length ? maps : build.entries) {
      const pick = {build: build.key, entry: entry.key};
      rows.push({
        ...pick,
        key: pickKey(pick),
        label: build.title + " · " + entry.title + "（" + build.key + "）",
      });
    }
  }
  return rows;
}

function candidateForm(library, basket, actions) {
  const panel = section("一次提交两份候选");
  const rows = mapCandidateRows(library, basket.release);
  const primary = el("select");
  primary.id = "candidate-primary";
  const backup = el("select");
  backup.id = "candidate-backup";
  for (const row of rows) {
    primary.append(option(row.key, row.label));
    backup.append(option(row.key, row.label));
  }
  const initial = Array.isArray(basket.candidates) && basket.candidates.length === 2
    ? basket.candidates
    : basket.selection;
  if (initial && initial.length === 2) {
    const primaryKey = pickKey(initial[0]);
    const backupKey = pickKey(initial[1]);
    if ([...primary.options].some(item => item.value === primaryKey)) primary.value = primaryKey;
    if ([...backup.options].some(item => item.value === backupKey)) backup.value = backupKey;
  } else if (rows.length >= 2) {
    primary.value = rows[0].key;
    backup.value = rows[1].key;
  }
  const submit = button("提交两份候选并分别预检", () => {
    const first = rows.find(row => row.key === primary.value);
    const second = rows.find(row => row.key === backup.value);
    if (!first || !second) return;
    actions.submitCandidates(
      {build: first.build, entry: first.entry},
      {build: second.build, entry: second.entry},
    );
  }, "primary");
  submit.id = "submit-candidates";
  panel.append(group(
    "controls",
    field("主候选（第一份）", primary),
    field("备选候选（第二份）", backup),
    submit,
  ));
  panel.append(el(
    "p",
    "两份候选按提交顺序记为主候选与备选；系统对每份候选单独预检，绝不把两份候选的输出拼接成一个包。",
    "muted",
  ));
  return panel;
}

function candidateDecisionPanel(current, actions) {
  const {decision, basket} = current;
  const copy = DECISION_COPY[decision.status] || DECISION_COPY["none-ready"];
  const panel = section("候选核准");
  const state = badge(copy.badge, copy.cls);
  state.id = "candidate-verdict";
  panel.append(group(
    "row",
    state,
    el("span", "工作篮修订 " + basket.revision, "muted"),
  ));
  const reason = el("p", decision.reason || copy.text);
  reason.id = "candidate-decision-reason";
  panel.append(reason);
  if (decision.status === "one-ready" && decision.choice) {
    const chosen = current.candidates.find(row => row.id === decision.choice);
    const seal = button(
      "核准" + roleLabel(decision.choice) + "并封包",
      () => actions.sealCandidate(decision.choice),
      "primary",
    );
    seal.id = "seal-resolved";
    seal.disabled = !chosen || !chosen.ready;
    panel.append(group("row", seal));
  }
  return panel;
}

function candidateCard(row, actions) {
  const plan = row.plan;
  const card = el("section", null, "panel candidate-card");
  card.id = "candidate-card-" + row.id;
  card.append(el("h3", roleLabel(row.role) + " · " + row.key));
  card.append(group(
    "row",
    badge(row.ready ? "证据齐全 · 可独立封包" : "证据不齐 · 不可封包",
          row.ready ? "good" : "warn"),
    code(row.build),
    el("span", row.roleLabel || "", "muted"),
  ));
  card.append(group(
    "metrics",
    metric("去重后文件", plan.members.length),
    metric("实际占用", bytes(plan.bytes)),
    metric("合同容量", bytes(plan.capacity)),
  ));
  if (row.findings.length) {
    card.append(findings(row.findings));
  } else {
    card.append(el("p", "该候选的入口导出、依赖块与来源证据全部通过独立预检。", "muted"));
  }
  card.append(memberTable(plan));
  card.append(...memberEvidence(plan));
  const seal = button("核准此候选并独立封包", () => actions.sealCandidate(row.id), "primary");
  seal.id = "seal-candidate-" + row.id;
  seal.disabled = !row.ready;
  card.append(group("row", seal));
  return card;
}

function candidateGrid(current, actions) {
  const grid = el("div", null, "candidate-grid");
  for (const row of current.candidates) {
    grid.append(candidateCard(row, actions));
  }
  return grid;
}

export function renderReview(library, current, actions) {
  const root = el("div");
  const {basket, plan} = current;
  const isCandidate = Boolean(current.candidates && current.decision);
  root.append(heading("合入工作篮", basket.release));
  root.append(candidateForm(library, basket, actions));
  if (isCandidate) {
    root.append(candidateDecisionPanel(current, actions));
    root.append(candidateGrid(current, actions));
    // The checkbox editor remains available as the explicit multi-entry
    // union path; saving it converts the basket back to a flat selection.
    root.append(editor(library, basket, {...actions, dirty() {}}));
    return root;
  }
  const decision = verdict(plan, basket, actions);
  const seal = decision.querySelector("#seal");
  const selection = editor(library, basket, {
    ...actions,
    dirty(changed) {
      seal.disabled = !plan.ready || changed;
      seal.title = changed ? "请先保存修改的入口" : "";
    },
  });
  root.append(selection, decision, memberPanel(plan));
  return root;
}
